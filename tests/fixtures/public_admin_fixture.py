"""Isolated public-admin qualification app using the original producer routes."""
from pathlib import Path
import os
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from server.backend import main

ADMIN = {"municipios", "tracts", "places", "barrios", "puma"}
ROOT = Path(os.environ["PUBLIC_FIXTURE_ROOT"]).resolve()
if ROOT == main.ROOT.resolve() or not (ROOT / ".public-admin-fixture").is_file():
    raise RuntimeError("Use a marked isolated public admin fixture directory, never the producer work root")
main.ROOT = ROOT
main.OUTPUT_DIR = ROOT / "outputs"
main.DB_PATH = ROOT / "never-open.db"
main._LAYER_PATH_OVERRIDES = {}
main._GIS_DB_LAYERS = {}
main._ALLOWED_LAYERS = ADMIN
# Reuse actual producer catalog construction, but exclude all other families
# and interaction metadata before the router can load a source.
main._LAYER_CATALOG = {**main._LAYER_CATALOG, "families": [
    {**family, "layers": [l for l in family["layers"] if l["layer_id"] in ADMIN]}
    for family in main._LAYER_CATALOG["families"] if family["id"] == "admin_geographies"
]}
main._GIS_INTERACTION = {**main._GIS_INTERACTION, "layers": {
    k: v for k, v in main._GIS_INTERACTION["layers"].items() if k in ADMIN
}}
app = FastAPI()
app.include_router(main.app.router)
allowed = {f"/geo/{x}.geojson" for x in ADMIN} | {"/gis/catalog","/gis/search","/gis/identify","/gis/query","/gis/export"}

@app.middleware("http")
async def public_only(request: Request, call_next):
    if request.method != "OPTIONS" and request.url.path not in allowed:
        return JSONResponse({"detail":"Not in the isolated public admin fixture"},status_code=404)
    return await call_next(request)

app.add_middleware(CORSMiddleware,allow_origins=["http://127.0.0.1:5173","http://localhost:5173"],allow_methods=["GET","POST","OPTIONS"],allow_headers=["*"])
