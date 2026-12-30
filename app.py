"""Aakar server: python app.py, then open http://localhost:8600"""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from planner import assistant, files, project, sample

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Aakar")
SITES: dict[str, project.Site] = {}
PLANS: dict[str, dict] = {}
LEVELS: dict[str, object] = {}


def _register(site: project.Site) -> dict:
    key = uuid.uuid4().hex[:12]
    SITES[key] = site
    return {"id": key, **project.describe(site)}


def _site(key: str) -> project.Site:
    if key not in SITES:
        raise HTTPException(404, "This project is no longer loaded. Load the files again.")
    return SITES[key]


@app.exception_handler(files.InputError)
def input_error(_request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=422)


@app.post("/api/sample")
def load_sample():
    folder = ROOT / "sample_land"
    made = folder / "points.laz"
    if not made.exists() or made.stat().st_mtime < Path(sample.__file__).stat().st_mtime:
        sample.write(folder)
    return _register(project.load_site("Sample land (generated)", folder / "boundary.kml",
                                       folder / "dtm.tif", folder / "dsm.tif"))


@app.post("/api/site")
def load_files(uploads: list[UploadFile] = File(...), epsg: int | None = Form(None)):
    with tempfile.TemporaryDirectory() as tmp:
        found: dict[str, Path] = {}
        for up in uploads:
            name = Path(up.filename or "file").name
            path = Path(tmp) / name
            with path.open("wb") as out:
                shutil.copyfileobj(up.file, out)
            ext, low = path.suffix.lower(), name.lower()
            if ext in (".kml", ".geojson", ".json"):
                kind = "boundary"
            elif ext in (".laz", ".las"):
                kind = "laz"
            elif ext in (".tif", ".tiff") and "dsm" in low:
                kind = "dsm"
            elif ext in (".tif", ".tiff") and ("dtm" in low or "dem" in low):
                kind = "dtm"
            elif ext in (".tif", ".tiff") and "ortho" in low:
                kind = "ortho"
            elif ext in (".tif", ".tiff"):
                raise HTTPException(422, f"{name}: put 'dtm', 'dsm' or 'ortho' in the file name.")
            else:
                raise HTTPException(422, f"{name}: this file type is not supported.")
            if kind in found:
                raise HTTPException(422, f"Two {kind} files were selected. Choose one.")
            found[kind] = path
        if "boundary" not in found:
            raise HTTPException(422, "Add the land boundary (KML or GeoJSON).")
        try:
            name = found["boundary"].stem
            name = "My land" if name.lower() in ("boundary", "site", "polygon") else name
            site = project.load_site(name, **found, epsg=epsg)
        except files.InputError:
            raise
        except Exception as exc:  # unreadable or damaged files
            raise HTTPException(422, f"The files could not be read: {exc}") from exc
    return _register(site)


@app.post("/api/plan/{key}")
def make_plan(key: str, settings: dict):
    result = project.plan(_site(key), settings)
    PLANS[key] = result.pop("_raw")
    LEVELS[key] = result.pop("_levels")
    return result


@app.post("/api/chat")
def chat(body: dict):
    return assistant.answer(str(body.get("message", ""))[:500], body.get("context") or {})


@app.get("/api/levels/{key}.csv")
def levels_sheet(key: str, spacing: float = 5.0):
    site, levels = _site(key), LEVELS.get(key)
    if levels is None:
        raise HTTPException(404, "This land has no ground levels to set out.")
    text = project.export_levels(site, levels, min(20.0, max(2.0, spacing)))
    return Response(text, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="cut-and-fill-sheet.csv"'})


@app.get("/api/export/{key}/{option}.{kind}")
def export(key: str, option: int, kind: str):
    site, options = _site(key), PLANS.get(key) or []
    if not 0 <= option < len(options) or kind not in ("dxf", "geojson"):
        raise HTTPException(404, "Nothing to download yet.")
    if kind == "geojson":
        return JSONResponse(project.export_geojson(site, options[option]),
                            headers={"Content-Disposition": 'attachment; filename="layout.geojson"'})
    path = Path(tempfile.gettempdir()) / f"layout-{key}-{option}.dxf"
    project.export_dxf(site, options[option], path)
    return FileResponse(path, filename="layout.dxf", media_type="application/dxf")


if (ROOT / "web" / "dist").is_dir():
    app.mount("/", StaticFiles(directory=ROOT / "web" / "dist", html=True), name="web")

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8600)
