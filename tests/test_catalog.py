from open_bricks_map.catalog import apply, setup_statements
from open_bricks_map.cli import setup_catalog_main
from open_bricks_map.config import ObmConfig


def test_setup_creates_all_layers():
    sql = "\n".join(setup_statements(ObmConfig()))
    assert "CREATE CATALOG IF NOT EXISTS `open_bricks_map`" in sql
    for layer in ("bronze", "silver", "gold", "ref"):
        assert f"CREATE SCHEMA IF NOT EXISTS `open_bricks_map`.`{layer}`" in sql
        assert f"'medallion_layer' = '{layer}'" in sql


def test_skip_create_catalog():
    stmts = setup_statements(ObmConfig(), create_catalog=False)
    assert not any(s.startswith("CREATE CATALOG") for s in stmts)


def test_readers_only_get_gold_and_ref():
    cfg = ObmConfig(reader_groups=("analistas",))
    grants = [s for s in setup_statements(cfg) if s.startswith("GRANT")]
    schemas = " ".join(grants)
    assert "`open_bricks_map`.`gold`" in schemas and "`open_bricks_map`.`ref`" in schemas
    assert "`bronze`" not in schemas
    assert "MODIFY" not in schemas


def test_writers_get_all_layers():
    cfg = ObmConfig(writer_groups=("engenharia",))
    grants = [s for s in setup_statements(cfg) if "MODIFY" in s]
    assert len(grants) == 4


def test_apply_runs_every_statement():
    class Fake:
        def __init__(self):
            self.calls = []

        def sql(self, q):
            self.calls.append(q)

    fake = Fake()
    stmts = setup_statements(ObmConfig())
    assert apply(fake, stmts) == len(stmts) == len(fake.calls)


def test_cli_dry_run(capsys):
    assert setup_catalog_main(["--catalog", "demo", "--dry-run"]) == 0
    assert "CREATE SCHEMA IF NOT EXISTS `demo`.`silver`" in capsys.readouterr().out


def test_setup_creates_raw_volume():
    sql = "\n".join(setup_statements(ObmConfig()))
    assert "CREATE VOLUME IF NOT EXISTS `open_bricks_map`.`bronze`.`raw`" in sql


def test_download_rejects_non_https(tmp_path):
    import pytest

    from open_bricks_map.cli import download

    with pytest.raises(ValueError):
        download("http://example.com/x.osm.pbf", str(tmp_path))


def test_existing_catalogs_are_not_created_or_tagged(capsys):
    argv = [
        "--schema-prefix",
        "obm_",
        "--layer-catalogs",
        "bronze=3640918_ses_raw,silver=3640918_ses_staging,gold=3640918_ses_curated,"
        "ref=3640918_ses_curated",
        "--create-catalog",
        "false",
        "--dry-run",
    ]
    assert setup_catalog_main(argv) == 0
    out = capsys.readouterr().out
    assert "CATALOG" not in out.replace("USE CATALOG", "")
    assert "CREATE SCHEMA IF NOT EXISTS `3640918_ses_raw`.`obm_bronze`" in out
    assert "CREATE SCHEMA IF NOT EXISTS `3640918_ses_curated`.`obm_ref`" in out
    assert "CREATE VOLUME IF NOT EXISTS `3640918_ses_raw`.`obm_bronze`.`raw`" in out


def test_per_layer_catalog_flags(capsys):
    argv = ["--bronze-catalog", "x_raw", "--silver-catalog", "", "--create-catalog", "false"]
    assert setup_catalog_main([*argv, "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "`x_raw`.`bronze`" in out
    assert "`open_bricks_map`.`silver`" in out


def test_dashboard_widgets_reference_dataset_fields():
    import json
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    dash = json.loads((root / "dashboards" / "saude_sp.lvdash.json").read_text(encoding="utf-8"))
    datasets = {d["name"] for d in dash["datasets"]}
    for item in dash["pages"][0]["layout"]:
        widget = item["widget"]
        for q in widget.get("queries", []):
            assert q["query"]["datasetName"] in datasets
            fields = {f["name"] for f in q["query"]["fields"]}
            enc = widget["spec"]["encodings"]
            names = [c["fieldName"] for c in enc.get("columns", [])]
            names += [
                v["fieldName"] for v in enc.values() if isinstance(v, dict) and "fieldName" in v
            ]
            names += [v["fieldName"] for v in enc.get("coordinates", {}).values()]
            assert set(names) <= fields, widget["name"]
