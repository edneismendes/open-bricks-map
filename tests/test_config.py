import pytest

from open_bricks_map.config import ObmConfig, validate_identifier


def test_defaults():
    cfg = ObmConfig()
    assert cfg.table("silver", "osm_nodes") == "open_bricks_map.silver.osm_nodes"


def test_schema_prefix():
    cfg = ObmConfig(catalog="dev_cat", schema_prefix="obm_")
    assert cfg.schema("gold") == "obm_gold"
    assert cfg.table("ref", "regioes_saude") == "dev_cat.obm_ref.regioes_saude"


@pytest.mark.parametrize("bad", ["", "1abc", "a-b", "a;DROP", "a b", "x.y"])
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
