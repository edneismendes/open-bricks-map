"""Command line entry points (also used as Databricks wheel tasks)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from open_bricks_map.catalog import apply, setup_statements
from open_bricks_map.config import ObmConfig


def _split(value: str) -> tuple[str, ...]:
    return tuple(v.strip() for v in value.split(",") if v.strip())


def setup_catalog_main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="obm-setup-catalog",
        description="Create the OPEN BRICKS MAP catalog, schemas, tags and grants.",
    )
    parser.add_argument("--catalog", default=ObmConfig.catalog)
    parser.add_argument("--schema-prefix", default="")
    parser.add_argument("--reader-groups", default="", help="Comma-separated groups")
    parser.add_argument("--writer-groups", default="", help="Comma-separated groups")
    parser.add_argument(
        "--skip-create-catalog",
        action="store_true",
        help="Use an existing catalog (when you lack CREATE CATALOG privilege).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Only print the SQL.")
    args = parser.parse_args(argv)

    cfg = ObmConfig(
        catalog=args.catalog,
        schema_prefix=args.schema_prefix,
        reader_groups=_split(args.reader_groups),
        writer_groups=_split(args.writer_groups),
    )
    stmts = setup_statements(cfg, create_catalog=not args.skip_create_catalog)
    if args.dry_run:
        print(";\n".join(stmts) + ";")
        return 0

    from open_bricks_map.spark import get_spark

    n = apply(get_spark(with_sedona=False), stmts)
    print(f"OPEN BRICKS MAP: {n} statements applied to catalog {cfg.catalog}.")
    return 0


def load_ref_sp_saude_main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="obm-load-ref-sp-saude",
        description="Load SES-SP health regions (municípios, RS, RRAS, DRS) into the ref layer.",
    )
    parser.add_argument("--data-dir", required=True, help="Folder with the SES-SP GeoJSON files")
    parser.add_argument("--catalog", default=ObmConfig.catalog)
    parser.add_argument("--schema-prefix", default="")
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

    cfg = ObmConfig(catalog=args.catalog, schema_prefix=args.schema_prefix)
    for table in sp_saude.write_tables(get_spark(), cfg, layers):
        print(f"  criada: {table}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(setup_catalog_main())
