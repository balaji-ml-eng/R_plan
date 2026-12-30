# Aakar

Give it the survey files of one piece of land. It levels the ground, then draws roads, plots, park and amenity, places the site services, and shows the result as a 2D layout sheet and a 3D view.

## Run

On Windows, install these once:

- [Python](https://www.python.org/downloads/) 3.10 or newer (tick "Add python.exe to PATH")
- [Node.js](https://nodejs.org) 18 or newer

Download the code (`git clone https://github.com/balaji-ml-eng/R_plan.git`, or **Code → Download ZIP** on GitHub), then:

Double-click `start.bat`. It sets the app up the first time, then opens http://localhost:8600.

The first run needs an internet connection and takes a few minutes. The design assistant answers common commands on its own; for free wording it also needs [Ollama](https://ollama.com) with the `qwen2.5:7b` model.

## Using it

1. On the opening page choose **Try with sample land**, or **Load land data** and add your boundary and ground files, then **Create design**.
2. The land is levelled, then roads, plots, park and amenity are drawn. Pick one of the layout options.
3. Change it: click a plot, or type in the design assistant ("remove plot 5", "make roads 12 m", "undo").
4. Download DXF or GeoJSON.

## What it places

Street light poles, footpaths, storm water drains, water and sewer lines, manholes, rainwater recharge pits, compound wall, entrance gate, security cabin, transformer yard, overhead water tank, sewage treatment plant, club house and children's play area. The **Services** tab lists the quantities.

These are planning positions for budgeting and discussion, not engineering design: pipe sizes, drain gradients, electrical load and plant capacity need the respective engineers. Houses, cars and trees are illustrations.

## Files it reads

| File | Notes |
|---|---|
| Boundary | KML or GeoJSON in latitude/longitude. Required. |
| Ground | DTM GeoTIFF with "dtm" or "dem" in the name, or LAZ/LAS |
| Coordinate system | A LAZ/LAS file without one needs its EPSG code, typed in the box that appears |
| Surface | DSM GeoTIFF with "dsm" in the name. Optional. |
| Aerial photo | RGB GeoTIFF with "ortho" in the name, laid over the ground in 3D. Optional. Save ECW as GeoTIFF first. |

Downloads: DXF (UTM metres, one layer per use and service) and GeoJSON.

## Not built yet

- Aerial photo under the 2D plan, and reading ECW directly
- Drawing or dragging roads and plots by hand, PDF report
- Ramps between levelled steps
- Planning authority rule presets: park, amenity and road values are editable settings, not verified rules
- Saving projects: loaded land is kept in memory until the server stops

## Tests

```
.venv\Scripts\python tests/test_planner.py
```
