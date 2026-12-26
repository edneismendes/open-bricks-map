from open_bricks_map.cli import edit_migrate_main
from open_bricks_map.edit.migrate import migration_files


def test_migrations_ship_with_the_package():
    files = migration_files()
    assert [v for v, _ in files][0] == "0001_init"
    sql = dict(files)["0001_init"]
    for table in ("changesets", "nodes", "ways", "way_nodes", "relations", "relation_members"):
        assert f"obm_edit.{table}" in sql
    assert "START WITH 1000000000000000" in sql


def test_cli_dry_run_prints_sql(capsys):
    assert edit_migrate_main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("-- 0001_init") and "CREATE EXTENSION IF NOT EXISTS postgis" in out
