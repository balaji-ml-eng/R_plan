"""Aakar server: python app.py, then open http://localhost:8600"""
from __future__ import annotations

import atexit
import shutil
import tempfile
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from planner import assistant, files, project, sample, store

ROOT = Path(__file__).resolve().parent
app = FastAPI(title="Aakar")
SITES: dict[str, project.Site] = {}
PLANS: dict[str, dict] = {}
LEVELS: dict[str, object] = {}
SOURCES: dict[str, dict] = {}
# Uploaded files are held here while the server runs, so a project can still be saved after loading.
UPLOADS = Path(tempfile.mkdtemp(prefix="aakar-"))
atexit.register(shutil.rmtree, UPLOADS, ignore_errors=True)


def _register(site: project.Site, found: dict, epsg: int | None = None, sample_land: bool = False) -> dict:
    key = uuid.uuid4().hex[:12]
    SITES[key] = site
    SOURCES[key] = {"files": found, "epsg": epsg, "sample": sample_land}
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
    found = {"boundary": folder / "boundary.kml", "dtm": folder / "dtm.tif", "dsm": folder / "dsm.tif"}
    return _register(project.load_site("Sample land (generated)", **found), found, sample_land=True)


@app.post("/api/site")
def load_files(uploads: list[UploadFile] = File(...), epsg: int | None = Form(None)):
    tmp = tempfile.mkdtemp(dir=UPLOADS)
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
    return _register(site, found, epsg)


@app.post("/api/plan/{key}")
def make_plan(key: str, settings: dict):
    result = project.plan(_site(key), settings)
    PLANS[key] = result.pop("_raw")
    LEVELS[key] = result.pop("_levels")
    return result


@app.get("/api/projects")
def projects():
    return store.listing()


@app.post("/api/save/{key}")
def save_project(key: str, body: dict):
    site = _site(key)
    state = body.get("state") or {}
    pid = store.save(body.get("id"), str(body.get("name") or site.name), SOURCES[key], state,
                     project.frozen_layout(site, state.get("settings") or {}))
    return {"id": pid}


@app.post("/api/open/{pid}")
def open_project(pid: str):
    record, found = store.read(pid), store.files_of(pid)
    try:
        site = project.load_site(record["name"], **found, epsg=record["epsg"])
    except files.InputError:
        raise
    except Exception as exc:
        raise HTTPException(422, f"The saved files could not be read: {exc}") from exc
    project.restore_layout(site, record.get("layout"))
    loaded = _register(site, found, record["epsg"], record["sample"])
    return {**loaded, "project": pid, "saved": record["state"]}


@app.delete("/api/projects/{pid}")
def delete_project(pid: str):
    store.delete(pid)
    return {}


@app.post("/api/chat")
def chat(body: dict):
    return assistant.answer(str(body.get("message", ""))[:500], body.get("context") or {})


@app.get("/api/levels/{key}.csv")
def levels_sheet(key: str, spacing: float = 5.0, option: int = 0):
    site, levels = _site(key), LEVELS.get(key)
    if levels is None:
        raise HTTPException(404, "This land has no ground levels to set out.")
    # The sheet includes the road ramps of the chosen layout.
    options = PLANS.get(key) or []
    if 0 <= option < len(options) and options[option].get("surface") is not None:
        levels = (options[option]["surface"], levels[1])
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
