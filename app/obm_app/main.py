"""OPEN BRICKS MAP web app (Databricks App or local): map viewer API + static frontend.

Run locally, without Databricks, with the SES-SP files of the repository::

    cd app && npm install && npm run build
    OBM_LOCAL_DATA_DIR=../data/ref/sp_saude uvicorn obm_app.main:app --reload

On Databricks the bundle sets ``OBM_WAREHOUSE_ID`` and the catalogs; every query runs as the
signed-in user (on-behalf-of authorization), so Unity Catalog grants apply.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from obm_app.layers import LAYERS, LAYERS_BY_ID, MAX_FEATURES, Location, parse_bbox
from obm_app.sources import LocalSource, MissingToken, Source, WarehouseSource

log = logging.getLogger("obm_app")

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
DEFAULT_BASEMAP = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"


def _databricks_host() -> str:
    host = os.environ.get("DATABRICKS_HOST", "")
    if host:
        return host
    from databricks.sdk.core import Config

    return Config().host or ""


def source_from_env() -> Source:
    local = os.environ.get("OBM_LOCAL_DATA_DIR")
    if local:
        return LocalSource(local)
    warehouse = os.environ.get("OBM_WAREHOUSE_ID")
    if not warehouse:
        raise RuntimeError("set OBM_WAREHOUSE_ID (Databricks) or OBM_LOCAL_DATA_DIR (local)")
    return WarehouseSource(_databricks_host(), warehouse, Location.from_env())


def create_app(source: Source | None = None) -> FastAPI:
    app = FastAPI(title="OPEN BRICKS MAP", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.source = source

    def get_source() -> Source:
        if app.state.source is None:
            app.state.source = source_from_env()
        return app.state.source

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "mode": get_source().mode}

    @app.get("/api/config")
    def config(request: Request) -> dict[str, object]:
        return {
            "basemap_url": os.environ.get("OBM_BASEMAP_URL", DEFAULT_BASEMAP),
            "basemap_attribution": "© OpenStreetMap contributors",
            "user": request.headers.get("x-forwarded-email")
            or request.headers.get("x-forwarded-preferred-username"),
            "mode": get_source().mode,
        }

    @app.get("/api/layers")
    def layers() -> list[dict[str, object]]:
        return [layer.public() for layer in LAYERS]

    @app.get("/api/layers/{layer_id}/features")
    def features(
        request: Request,
        layer_id: str,
        bbox: str | None = None,
        limit: int = Query(MAX_FEATURES, ge=1, le=MAX_FEATURES),
        category: str | None = Query(None, max_length=64),
    ) -> JSONResponse:
        layer = LAYERS_BY_ID.get(layer_id)
        if layer is None:
            raise HTTPException(404, f"unknown layer {layer_id!r}")
        try:
            box = parse_bbox(bbox)
            if layer.kind == "point" and box is None:
                raise ValueError("point layers need a bbox")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        token = request.headers.get("x-forwarded-access-token")
        try:
            data = get_source().features(layer, box, limit, category, token)
        except MissingToken as exc:
            raise HTTPException(401, str(exc)) from exc
        except Exception as exc:  # warehouse or permission errors
            log.exception("query failed for layer %s", layer_id)
            raise HTTPException(502, f"query failed: {type(exc).__name__}: {exc}") from exc
        return JSONResponse(data, headers={"Cache-Control": "private, max-age=60"})

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


app = create_app()
