# TerraPlot

Give it the survey files of one piece of land. It levels the ground, then draws roads, plots, park and amenity.

## Run

Double-click `start.bat`. It sets the app up the first time, then opens http://localhost:8600.

Needs Python 3.10 or newer and Node.js. The design assistant answers common commands on its own; for free wording it also needs [Ollama](https://ollama.com) with the `qwen2.5:7b` model.

## Using it

1. **Load land data**: add the boundary and ground files, then **Create design**.
2. The land is levelled, then roads, plots, park and amenity are drawn. Pick one of the layout options.
3. Change it: click a plot, or type in the design assistant ("remove plot 5", "make roads 12 m", "undo").
4. Download DXF or GeoJSON.

## Files it reads

| File | Notes |
|---|---|
| Boundary | KML or GeoJSON in latitude/longitude. Required. |
| Ground | DTM GeoTIFF with "dtm" or "dem" in the name, or LAZ/LAS |
| Surface | DSM GeoTIFF with "dsm" in the name. Optional. |

Downloads: DXF (UTM metres, one layer per use) and GeoJSON.

## Not built yet

- Ortho image background
- Drawing or dragging roads and plots by hand, PDF report
- Ramps between levelled steps
- Planning authority rule presets: park, amenity and road values are editable settings, not verified rules
- Saving projects: loaded land is kept in memory until the server stops

## Tests

```
.venv\Scripts\python tests/test_planner.py
```
