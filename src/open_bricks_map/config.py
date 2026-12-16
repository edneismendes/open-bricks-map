"""Project configuration: where OPEN BRICKS MAP lives inside Unity Catalog.

The lakehouse follows the medallion layout:

* ``bronze``  raw files as ingested (OSM PBF extracts, GeoJSON, CSV)
* ``silver``  cleaned OSM elements (nodes, ways, relations) with GEOMETRY
* ``gold``    analytics-ready tables consumed by dashboards, Genie and alerts
* ``ref``     reference layers (administrative and health regions, etc.)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

# Letters, digits and underscore. Names may start with a digit (e.g. "3640918_ses_raw"),
# so every identifier is emitted between backticks.
_IDENTIFIER = re.compile(r"^[A-Za-z0-9_]{1,255}$")

LAYERS: tuple[str, ...] = ("bronze", "silver", "gold", "ref")


def validate_identifier(name: str, kind: str = "identifier") -> str:
    """Return ``name`` if it is a safe Unity Catalog identifier, else raise ``ValueError``.

    We only accept plain identifiers (letters, digits, underscore) so they can be
    interpolated into SQL (always quoted with backticks) without injection.
    """
    if not isinstance(name, str) or not _IDENTIFIER.match(name):
        raise ValueError(f"Invalid {kind}: {name!r}. Use letters, digits and underscore only.")
    return name


def quote(name: str) -> str:
    """Backtick-quote a validated identifier."""
    return f"`{validate_identifier(name)}`"


def parse_layer_catalogs(value: str) -> dict[str, str]:
    """Parse ``"bronze=cat_raw,silver=cat_staging"`` into a dict."""
    result: dict[str, str] = {}
    for item in value.split(","):
        item = item.strip()
        if not item:
            continue
        layer, sep, catalog = item.partition("=")
        if not sep:
            raise ValueError(f"Expected layer=catalog, got {item!r}")
        result[layer.strip()] = catalog.strip()
    return result


@dataclass(frozen=True)
class ObmConfig:
    """Names of the catalog and schemas used by OPEN BRICKS MAP."""

    catalog: str = "open_bricks_map"
    schema_prefix: str = ""
    #: Optional catalog per layer, e.g. {"bronze": "x_raw", "silver": "x_staging"}.
    #: Layers not listed use ``catalog``. Lets the project live inside an existing
    #: corporate lakehouse (raw / staging / curated catalogs).
    layer_catalogs: dict[str, str] = field(default_factory=dict)
    #: Groups that receive read access to gold/ref (e.g. analysts, Genie users).
    reader_groups: tuple[str, ...] = field(default_factory=tuple)
    #: Groups that can write to every layer (data engineers / pipelines).
    writer_groups: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        validate_identifier(self.catalog, "catalog name")
        if self.schema_prefix:
            validate_identifier(self.schema_prefix, "schema prefix")
        for layer, catalog in self.layer_catalogs.items():
            if layer not in LAYERS:
                raise ValueError(f"Unknown layer {layer!r} in layer_catalogs.")
            validate_identifier(catalog, "catalog name")
        for group in (*self.reader_groups, *self.writer_groups):
            # Groups are quoted with backticks in GRANT statements; block backticks.
            if not group or "`" in group:
                raise ValueError(f"Invalid group name: {group!r}")

    def schema(self, layer: str) -> str:
        """Schema name for a medallion layer, e.g. ``schema("silver") -> "silver"``."""
        if layer not in LAYERS:
            raise ValueError(f"Unknown layer {layer!r}. Expected one of {LAYERS}.")
        return f"{self.schema_prefix}{layer}"

    def catalog_for(self, layer: str) -> str:
        """Catalog that holds a layer (unquoted)."""
        self.schema(layer)  # validates the layer
        return self.layer_catalogs.get(layer, self.catalog)

    def catalogs(self) -> list[str]:
        """Distinct catalogs used by the project, in layer order."""
        return list(dict.fromkeys(self.catalog_for(layer) for layer in LAYERS))

    def full_schema(self, layer: str) -> str:
        """Quoted two-part schema name: ```catalog`.`schema```."""
        return f"{quote(self.catalog_for(layer))}.{quote(self.schema(layer))}"

    def table(self, layer: str, name: str) -> str:
        """Quoted three-part table name: ```catalog`.`schema`.`table```."""
        return f"{self.full_schema(layer)}.{quote(name)}"

    def volume_path(self, layer: str, volume: str, *parts: str) -> str:
        """POSIX path of a Unity Catalog Volume: ``/Volumes/catalog/schema/volume/...``."""
        validate_identifier(volume, "volume name")
        base = f"/Volumes/{self.catalog_for(layer)}/{self.schema(layer)}/{volume}"
        return "/".join([base, *parts])

    @classmethod
    def from_env(cls, prefix: str = "OBM_") -> ObmConfig:
        """Build a config from environment variables.

        ``OBM_CATALOG``, ``OBM_SCHEMA_PREFIX``, ``OBM_READER_GROUPS`` and
        ``OBM_WRITER_GROUPS`` (comma-separated) are read when present.
        """

        def groups(var: str) -> tuple[str, ...]:
            raw = os.environ.get(prefix + var, "")
            return tuple(g.strip() for g in raw.split(",") if g.strip())

        return cls(
            catalog=os.environ.get(prefix + "CATALOG", cls.catalog),
            schema_prefix=os.environ.get(prefix + "SCHEMA_PREFIX", ""),
            layer_catalogs=parse_layer_catalogs(os.environ.get(prefix + "LAYER_CATALOGS", "")),
            reader_groups=groups("READER_GROUPS"),
            writer_groups=groups("WRITER_GROUPS"),
        )
