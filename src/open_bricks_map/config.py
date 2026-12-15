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

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,254}$")

LAYERS: tuple[str, ...] = ("bronze", "silver", "gold", "ref")


def validate_identifier(name: str, kind: str = "identifier") -> str:
    """Return ``name`` if it is a safe Unity Catalog identifier, else raise ``ValueError``.

    We only accept plain identifiers (letters, digits, underscore) so they can be
    interpolated into SQL without quoting surprises or injection.
    """
    if not isinstance(name, str) or not _IDENTIFIER.match(name):
        raise ValueError(f"Invalid {kind}: {name!r}. Use letters, digits and underscore only.")
    return name


@dataclass(frozen=True)
class ObmConfig:
    """Names of the catalog and schemas used by OPEN BRICKS MAP."""

    catalog: str = "open_bricks_map"
    schema_prefix: str = ""
    #: Groups that receive read access to gold/ref (e.g. analysts, Genie users).
    reader_groups: tuple[str, ...] = field(default_factory=tuple)
    #: Groups that can write to every layer (data engineers / pipelines).
    writer_groups: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        validate_identifier(self.catalog, "catalog name")
        if self.schema_prefix:
            validate_identifier(self.schema_prefix, "schema prefix")
        for group in (*self.reader_groups, *self.writer_groups):
            # Groups are quoted with backticks in GRANT statements; block backticks.
            if not group or "`" in group:
                raise ValueError(f"Invalid group name: {group!r}")

    def schema(self, layer: str) -> str:
        """Schema name for a medallion layer, e.g. ``schema("silver") -> "silver"``."""
        if layer not in LAYERS:
            raise ValueError(f"Unknown layer {layer!r}. Expected one of {LAYERS}.")
        return f"{self.schema_prefix}{layer}"

    def table(self, layer: str, name: str) -> str:
        """Fully qualified three-part table name: ``catalog.schema.table``."""
        validate_identifier(name, "table name")
        return f"{self.catalog}.{self.schema(layer)}.{name}"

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
            reader_groups=groups("READER_GROUPS"),
            writer_groups=groups("WRITER_GROUPS"),
        )
