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

Street light poles, footpaths, storm water drains, water and sewer lines, manholes, rainwater recharge pits, compound wall, entrance gate, security cabin, transformer yard, overhead water tank, sewage treatment plant, club house and children's play area. **Services** lists the quantities.

These are planning positions for budgeting and discussion, not engineering design: pipe sizes, drain gradients, electrical load and plant capacity need the respective engineers. Houses, cars and trees are illustrations.

## Levelling

Topsoil is removed first and is not used as fill. The finished ground falls towards the side the rain water leaves by. Three choices are compared by soil, retaining wall and money:

- **Drain to the road**: land is kept above the road level (and above the flood level, if given). Soil may have to be bought.
- **Balance, slope to road**: cut and fill are matched. It is marked unsafe when the land ends up too low to drain.
- **Drain to the lowest side**: needs a drain or stream there, and permission to use it.

When the DTM reaches beyond the boundary, the neighbouring land is checked too: its height on every side, how much rain runs into yours, the drain needed to stop it, and whether water can get away on the outlet side.

The road level is read from the DTM unless you type a surveyed one. You also get the outlet drain size (rational method and Manning's formula) and a cut and fill sheet on a 5 m or 10 m grid (CSV). Results are for planning and budget; an engineer must confirm them on site.

## Site check and surroundings

**Levelling** lists the questions a site engineer asks, each marked done, needs action, or needs more information: slope, hollows, water channels, outside rain, sewer fall to the road, fill under houses, retaining walls, neighbours, trees on the land, flood level, soil, ground water and legal setbacks.

With a DTM, DSM and aerial photo that reach beyond the boundary, the 3D view also shows the real neighbourhood: photo ground, trees, and buildings as plain blocks. Building shapes and tree positions are estimated from the survey, so treat them as context, not as measurements.

## Road side and plots

The app asks which side the public road is on. Land the regular grid leaves over is sold as smaller or odd-shaped plots; you can switch this off under Design. Pick one plot size or mix up to four. On small or shallow land, where a road inside would waste ground, plots can open straight onto the public road; check that your local authority allows it.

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

## Sales and saved projects

Press **Save** to keep a piece of land with its design. Saved projects are listed on the opening page. The **Sales** view marks each plot available, booked or sold, with the buyer and rate, shows the income and downloads the list as CSV. While any plot is booked or sold the design is locked, so plot numbers do not change under a buyer. Projects are stored in the `projects` folder on your computer (set `AAKAR_PROJECTS` to use another folder) and are never committed. There is no login, so run it only on a computer you trust, and keep a copy of that folder as a backup.

## Client report

Press **Report** to see one document with the layout drawing, land use, plot schedule, levelling, site check, services and money estimate. **Print / Save as PDF** turns it into a PDF. Buyer names are left out.

## Road ramps

Where a road crosses a step in the levelled ground, or meets the public road at another level, it is ramped at 1 in 12. The ramps show in 3D and in the drawing, their length and rise are listed under **Levelling**, and the level sheet includes them.

## Under the ground

Open **Services** and tick **See sewer, water and drains in 3D**. The ground turns to glass and shows the sewer with each manhole's depth, the water line and the rain drains. The sewer falls 1 in 150 to the treatment plant, at least 1.05 m deep, with a manhole every 30 m or less. Depths are drawn 3 times deeper than real so they can be seen; the figures are real. Manhole depths also go into the DXF. Pipe sizes and loads need an engineer.

## Vastu

Tick **Plan by Vastu** under Design, or type "vastu on" in the chat. Plots turn towards east and north, the park is gathered in the north-east, and the water sump, overhead tank and transformer are placed by direction. A score out of 100 lists what passes and what does not. Vastu is a traditional preference and consultants differ; levelling, rain drains and sewage still follow the ground.
