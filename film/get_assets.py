"""Downloads the textures, skies and trees the opening film uses. All are CC0, from polyhaven.com.

python get_assets.py [folder]      (default: film/assets)
"""
import json
import pathlib
import sys
import urllib.request

OUT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).parent / "assets"
TEXTURES = ["asphalt_02", "leafy_grass", "rocks_ground_02", "white_plaster_02", "concrete_floor_02", "roof_09",
            "brick_wall_006", "forrest_ground_01"]
SKIES = {"sky_day.hdr": "kloofendal_48d_partly_cloudy_puresky", "sky_eve.hdr": "qwantani_dusk_2_puresky"}
MODELS = ["tree_small_02", "jacaranda_tree", "island_tree_02", "shrub_01", "shrub_02"]


def get(url):
    request = urllib.request.Request(url, headers={"User-Agent": "aakar-film"})
    return urllib.request.urlopen(request, timeout=300).read()


def save(url, name):
    path = OUT / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(get(url))
        print("got", name)


def files(asset):
    return json.loads(get("https://api.polyhaven.com/files/" + asset))


for t in TEXTURES:
    found = files(t)
    for key, name in (("Diffuse", "diff"), ("nor_gl", "nor"), ("Rough", "rough")):
        if key in found:
            save(found[key]["1k"]["jpg"]["url"], f"tex/{t}_{name}.jpg")
for name, sky in SKIES.items():
    save(files(sky)["hdri"]["4k"]["hdr"]["url"], name)
for m in MODELS:
    blend = files(m)["blend"]["1k"]["blend"]
    save(blend["url"], f"models/{m}/{m}.blend")
    for rel, part in blend["include"].items():
        save(part["url"], f"models/{m}/{rel}")
print("done:", OUT)
