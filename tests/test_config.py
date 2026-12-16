import pytest

from open_bricks_map.config import ObmConfig, parse_layer_catalogs, quote, validate_identifier


def test_defaults():
    cfg = ObmConfig()
    assert cfg.table("silver", "osm_nodes") == "`open_bricks_map`.`silver`.`osm_nodes`"


def test_schema_prefix():
    cfg = ObmConfig(catalog="dev_cat", schema_prefix="obm_")
    assert cfg.schema("gold") == "obm_gold"
    assert cfg.table("ref", "regioes_saude") == "`dev_cat`.`obm_ref`.`regioes_saude`"


@pytest.mark.parametrize("bad", ["", "a-b", "a;DROP", "a b", "x.y", "a`b"])
def test_rejects_unsafe_identifiers(bad):
    with pytest.raises(ValueError):
        validate_identifier(bad)


def test_unknown_layer():
    with pytest.raises(ValueError):
        ObmConfig().schema("platinum")


def test_rejects_backtick_group():
    with pytest.raises(ValueError):
        ObmConfig(reader_groups=("evil`",))


def test_from_env(monkeypatch):
    monkeypatch.setenv("OBM_CATALOG", "saude")
    monkeypatch.setenv("OBM_READER_GROUPS", "analistas, genie_users ,")
    cfg = ObmConfig.from_env()
    assert cfg.catalog == "saude"
    assert cfg.reader_groups == ("analistas", "genie_users")


def test_layer_catalogs_for_existing_lakehouse():
    cfg = ObmConfig(
        schema_prefix="obm_",
        layer_catalogs=parse_layer_catalogs(
            "bronze=3640918_ses_raw, silver=3640918_ses_staging,"
            "gold=3640918_ses_curated,ref=3640918_ses_curated"
        ),
    )
    assert cfg.table("bronze", "osm_elements") == "`3640918_ses_raw`.`obm_bronze`.`osm_elements`"
    assert cfg.full_schema("gold") == "`3640918_ses_curated`.`obm_gold`"
    assert cfg.catalogs() == ["3640918_ses_raw", "3640918_ses_staging", "3640918_ses_curated"]
    assert cfg.volume_path("bronze", "raw", "osm") == "/Volumes/3640918_ses_raw/obm_bronze/raw/osm"


def test_layer_catalogs_validation():
    with pytest.raises(ValueError):
        ObmConfig(layer_catalogs={"platinum": "x"})
    with pytest.raises(ValueError):
        ObmConfig(layer_catalogs={"bronze": "x;DROP"})
    with pytest.raises(ValueError):
        parse_layer_catalogs("bronze")


def test_digit_leading_identifier_is_quoted():
    assert quote("3640918_ses_raw") == "`3640918_ses_raw`"
