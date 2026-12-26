"""Where features come from: a SQL warehouse (as the signed-in user) or local GeoJSON files."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Protocol

from obm_app.layers import BBox, Layer, Location, features_sql


class Source(Protocol):
    mode: str

    def features(
        self, layer: Layer, bbox: BBox | None, limit: int, category: str | None, token: str | None
    ) -> dict[str, Any]: ...


def feature_collection(rows: list[dict[str, Any]], layer: Layer) -> dict[str, Any]:
    features = []
    for row in rows:
        text = row.pop("geojson", None)
        if not text:
            continue
        features.append(
            {
                "type": "Feature",
                "id": f"{layer.id}:{row.get(layer.columns[0])}:{len(features)}",
                "geometry": json.loads(text),
                "properties": row,
            }
        )
    return {"type": "FeatureCollection", "features": features}


class MissingToken(Exception):
    """The request has no user token: fail closed instead of using the app's own identity."""


class WarehouseSource:
    """Runs queries on a Databricks SQL warehouse with the user's forwarded token (OBO)."""

    mode = "warehouse"

    def __init__(self, host: str, warehouse_id: str, location: Location) -> None:
        self.host = host.removeprefix("https://").removeprefix("http://").rstrip("/")
        self.http_path = f"/sql/1.0/warehouses/{warehouse_id}"
        self.location = location

    def features(
        self, layer: Layer, bbox: BBox | None, limit: int, category: str | None, token: str | None
    ) -> dict[str, Any]:
        if not token:
            raise MissingToken("no user token (x-forwarded-access-token)")
        from databricks import sql

        query, params = features_sql(self.location, layer, bbox, limit, category)
        with (
            sql.connect(
                server_hostname=self.host, http_path=self.http_path, access_token=token
            ) as conn,
            conn.cursor() as cur,
        ):
            cur.execute(query, params)
            names = [d[0] for d in cur.description]
            rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
        return feature_collection(rows, layer)


class LocalSource:
    """Serves the SES-SP GeoJSON files from the repository (development without Databricks)."""

    mode = "local"

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir)

    @lru_cache(maxsize=16)  # noqa: B019 - one instance per process
    def _load(self, name: str) -> list[dict[str, Any]]:
        data = json.loads((self.data_dir / name).read_text(encoding="utf-8"))
        return data["features"]

    def features(
        self, layer: Layer, bbox: BBox | None, limit: int, category: str | None, token: str | None
    ) -> dict[str, Any]:
        if layer.local_file is None:
            return {"type": "FeatureCollection", "features": []}
        out = []
        for i, f in enumerate(self._load(layer.local_file)[:limit]):
            props = {k.lower(): v for k, v in f["properties"].items()}
            out.append(
                {
                    "type": "Feature",
                    "id": f"{layer.id}:{i}",
                    "geometry": f["geometry"],
                    "properties": props,
                }
            )
        return {"type": "FeatureCollection", "features": out}
