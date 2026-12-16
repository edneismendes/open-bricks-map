from pathlib import Path

import pytest

from open_bricks_map.cli import load_ref_sp_saude_main
from open_bricks_map.config import ObmConfig
from open_bricks_map.ref import sp_saude

DATA = Path(__file__).resolve().parents[1] / "data" / "ref" / "sp_saude"


@pytest.fixture(scope="module")
def layers():
    return sp_saude.load_layers(DATA)


def test_counts(layers):
    assert {k: len(v) for k, v in layers.items()} == {
        "municipios": 645,
        "regioes_saude": 63,
        "rras": 19,
        "drs": 17,
    }


def test_every_municipio_has_rs_and_rras(layers):
    for m in layers["municipios"]:
        assert len(m["cd_mun"]) == 7 and m["cd_mun"].startswith(m["cd_mun6"])
        assert m["rs_id"] and 1 <= m["rras_id"] <= 19


def test_capital(layers):
    sp = next(m for m in layers["municipios"] if m["cd_mun6"] == "355030")
    assert sp["rs_nome"] == "São Paulo"
    assert sp["rras_nome"] == "RRAS 06"


def test_region_totals_match(layers):
    assert sum(r["qtd_municipios"] for r in layers["regioes_saude"]) == 645
    assert sum(r["qtd_municipios"] for r in layers["rras"]) == 645


def test_detects_inconsistent_files(tmp_path):
    for f in DATA.glob("geo_*"):
        (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / "geo_rs_mun_rs.json").write_text('{"350010": "adamantina"}')
    with pytest.raises(sp_saude.DataQualityError, match="sem RS/RRAS"):
        sp_saude.load_layers(tmp_path)


def test_sql_uses_portable_st_functions():
    cfg = ObmConfig(catalog="saude")
    sql = " ".join(sp_saude.ref_table_sql(cfg, "municipios", "v"))
    assert "CREATE OR REPLACE TABLE `saude`.`ref`.`municipios` USING DELTA" in sql
    assert "ST_SetSRID(ST_GeomFromGeoJSON(geometry_geojson), 4326)" in sql
    gold = " ".join(sp_saude.gold_municipios_saude_sql(cfg))
    assert "ST_Contains(d.geometry, ST_PointOnSurface(m.geometry))" in gold
    assert "ALTER COLUMN drs_nome COMMENT" in gold


def test_cli_check_only(capsys):
    assert load_ref_sp_saude_main(["--data-dir", str(DATA), "--check-only"]) == 0
    assert "municipios=645" in capsys.readouterr().out


def test_areas_are_plausible(layers):
    total = sum(m["area_km2"] for m in layers["municipios"])
    assert 247_000 < total < 251_000  # São Paulo state: ~248.2 thousand km²
    capital = next(m for m in layers["municipios"] if m["cd_mun6"] == "355030")
    assert 1_500 < capital["area_km2"] < 1_550  # official: ~1,521 km²
