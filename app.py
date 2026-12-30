"""TerraPlot server: python app.py, then open http://localhost:8600"""
from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from planner import assistant, files, project, project_intelligence, sample

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="TerraPlot")
SITES: dict[str, project.Site] = {}
PLANS: dict[str, dict] = {}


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
    if not (folder / "points.laz").exists():
        sample.write(folder)
    return _register(project.load_site("Sample land (generated)", folder / "boundary.kml",
                                       folder / "dtm.tif", folder / "dsm.tif"))


@app.post("/api/site")
def load_files(uploads: list[UploadFile] = File(...)):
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
            elif ext in (".tif", ".tiff"):
                raise HTTPException(422, f"{name}: put 'dtm' or 'dsm' in the file name. Ortho images are not supported yet.")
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
            site = project.load_site(name, **found)
        except files.InputError:
            raise
        except Exception as exc:  # unreadable or damaged files
            raise HTTPException(422, f"The files could not be read: {exc}") from exc
    return _register(site)


@app.post("/api/plan/{key}")
def make_plan(key: str, settings: dict):
    result = project.plan(_site(key), settings)
    PLANS[key] = result.pop("_raw")
    return result


@app.post("/api/chat")
def chat(body: dict):
    message = body.get("message", "")
    context = body.get("context", {})

    if not isinstance(message, str):
        raise HTTPException(
            status_code=400,
            detail="Message must be a string."
        )

    if not isinstance(context, dict):
        raise HTTPException(
            status_code=400,
            detail="Context must be an object."
        )

    if len(message) > 4000:
        raise HTTPException(
            status_code=400,
            detail="Message exceeds 4000 characters."
        )

    server = project_intelligence.resolve(context, SITES, PLANS)
    return assistant.answer(message, context, server)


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
