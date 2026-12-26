"""Command line entry points (also used as Databricks wheel tasks)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from open_bricks_map.catalog import apply, setup_statements
from open_bricks_map.config import LAYERS, ObmConfig, parse_layer_catalogs


def _split(value: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in value.split(",") if v.strip())


def _add_location_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--catalog", default=ObmConfig.catalog)
    parser.add_argument("--schema-prefix", default="")
    parser.add_argument(
        "--layer-catalogs",
        default="",
        help="Catalog per layer, e.g. bronze=x_raw,silver=x_staging,gold=x_curated,ref=x_curated",
    )
    for layer in LAYERS:
        parser.add_argument(
            f"--{layer}-catalog",
            default="",
            help=f"Catalog for the {layer} layer (overrides --layer-catalogs; empty = --catalog)",
        )


def _location(args: argparse.Namespace, **extra) -> ObmConfig:
    layer_catalogs = parse_layer_catalogs(args.layer_catalogs)
    for layer in LAYERS:
        value = getattr(args, f"{layer}_catalog").strip()
        if value:
            layer_catalogs[layer] = value
    return ObmConfig(
        catalog=args.catalog,
        schema_prefix=args.schema_prefix,
        layer_catalogs=layer_catalogs,
        **extra,
    )


def setup_catalog_main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="obm-setup-catalog",
        description="Create the OPEN BRICKS MAP catalog, schemas, tags and grants.",
    )
    _add_location_args(parser)
    parser.add_argument("--reader-groups", default="", help="Comma-separated groups")
    parser.add_argument("--writer-groups", default="", help="Comma-separated groups")
    parser.add_argument(
        "--skip-create-catalog",
        action="store_true",
        help="Use existing catalogs (when you lack CREATE CATALOG privilege).",
    )
    parser.add_argument(
        "--create-catalog",
        choices=["true", "false"],
        default="true",
        help="Same as --skip-create-catalog when false (handy in bundle variables).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Only print the SQL.")
    args = parser.parse_args(argv)

    cfg = _location(
        args,
        reader_groups=_split(args.reader_groups),
        writer_groups=_split(args.writer_groups),
    )
    create = not args.skip_create_catalog and args.create_catalog == "true"
    stmts = setup_statements(cfg, create_catalog=create)
    if args.dry_run:
        print(";\n".join(stmts) + ";")
        return 0

    from open_bricks_map.spark import get_spark

    n = apply(get_spark(with_sedona=False), stmts)
    print(f"OPEN BRICKS MAP: {n} statements applied to {', '.join(cfg.catalogs())}.")
    return 0


def load_ref_sp_saude_main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="obm-load-ref-sp-saude",
        description="Load SES-SP health regions (municípios, RS, RRAS, DRS) into the ref layer.",
    )
    parser.add_argument("--data-dir", required=True, help="Folder with the SES-SP GeoJSON files")
    _add_location_args(parser)
    parser.add_argument(
        "--check-only", action="store_true", help="Validate the files without Spark."
    )
    args = parser.parse_args(argv)

    from open_bricks_map.ref import sp_saude

    layers = sp_saude.load_layers(args.data_dir)
    summary = ", ".join(f"{name}={len(rows)}" for name, rows in layers.items())
    print(f"OPEN BRICKS MAP: arquivos válidos ({summary}).")
    if args.check_only:
        return 0

    from open_bricks_map.spark import get_spark

    cfg = _location(args)
    for table in sp_saude.write_tables(get_spark(), cfg, layers):
        print(f"  criada: {table}")
    return 0


def download(url: str, dest_dir: str) -> str:
    """Stream ``url`` into ``dest_dir`` (e.g. a Unity Catalog Volume). Returns the path."""
    import shutil
    import urllib.request
    from pathlib import Path
    from urllib.parse import urlparse

    if urlparse(url).scheme != "https":
        raise ValueError(f"Only https URLs are accepted: {url!r}")
    dest = Path(dest_dir)
    dest.mkdir(parents=True, exist_ok=True)
    target = dest / Path(urlparse(url).path).name
    tmp = target.with_suffix(target.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "open-bricks-map"})
    with urllib.request.urlopen(req, timeout=60) as resp, tmp.open("wb") as fh:
        shutil.copyfileobj(resp, fh, length=8 * 1024 * 1024)
    tmp.replace(target)
    return str(target)


def ingest_osm_main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="obm-ingest-osm",
        description="Ingest an OpenStreetMap .osm.pbf extract: bronze -> silver -> gold.",
    )
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--pbf", help="Path to an .osm.pbf file (local, DBFS or /Volumes/...)")
    src.add_argument("--url", help="https URL of an .osm.pbf extract (e.g. Geofabrik)")
    parser.add_argument(
        "--download-dir", help="Where to save --url (default: the bronze 'raw' Volume)/osm"
    )
    _add_location_args(parser)
    parser.add_argument("--source", help="Label stored in bronze.source (default: file name)")
    parser.add_argument(
        "--start-at",
        choices=["bronze", "silver", "gold"],
        default="bronze",
        help="Reuse tables from an earlier run and start at this stage (no download).",
    )
    args = parser.parse_args(argv)
    if args.start_at == "bronze" and not (args.pbf or args.url):
        parser.error("--pbf or --url is required when --start-at is bronze")

    cfg = _location(args)
    pbf = args.pbf
    if args.url and args.start_at == "bronze":
        dest = args.download_dir or cfg.volume_path("bronze", "raw", "osm")
        print(f"OPEN BRICKS MAP: baixando {args.url} -> {dest}")
        pbf = download(args.url, dest)

    from open_bricks_map.osm import pipeline
    from open_bricks_map.spark import get_spark

    spark = get_spark()
    for table in pipeline.run(spark, cfg, pbf, source=args.source, start_at=args.start_at):
        print(f"  criada: {table}")
    poi = spark.table(cfg.table("gold", "osm_poi")).groupBy("category").count().collect()
    print("  pontos de interesse: " + ", ".join(f"{r['category']}={r['count']}" for r in poi))
    return 0


def edit_migrate_main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="obm-edit-migrate",
        description=(
            "Create or update the editing database (PostGIS / Lakebase). Without --dsn, the"
            " standard PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD and PGSSLMODE are used."
        ),
    )
    parser.add_argument("--dsn", default="", help="libpq connection string (default: PG* vars)")
    parser.add_argument("--dry-run", action="store_true", help="Only print the SQL of each file.")
    args = parser.parse_args(argv)

    from open_bricks_map.edit import migrate

    if args.dry_run:
        for version, sql in migrate.migration_files():
            print(f"-- {version}\n{sql}")
        return 0
    try:
        import psycopg
    except ImportError:
        parser.error('psycopg is missing: pip install "open-bricks-map[edit]"')

    with psycopg.connect(args.dsn, autocommit=True) as conn:
        applied = migrate.migrate(conn)
    if applied:
        print(f"OPEN BRICKS MAP: migrações aplicadas: {', '.join(applied)}")
    else:
        print("OPEN BRICKS MAP: banco de edição já está atualizado.")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(setup_catalog_main())
