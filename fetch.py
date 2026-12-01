import json, io, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
UA = {"User-Agent": "eczane-harita/1.0 (+https://github.com/Mozagil/eczane_harita; one-off static maps)"}
HOSTS = ["https://tile.openstreetmap.org/{z}/{x}/{y}.png", "https://tile.openstreetmap.de/{z}/{x}/{y}.png"]
def tile(z, x, y):
    for a in range(4):
        for h in HOSTS:
            try:
                r = urllib.request.urlopen(urllib.request.Request(h.format(z=z, x=x, y=y), headers=UA), timeout=30)
                return Image.open(io.BytesIO(r.read())).convert("RGB")
            except Exception as e:
                err = e
        time.sleep(2 + 2 * a)
    raise err
os.makedirs("maps", exist_ok=True)
for s in json.load(open("specs.json")):
    im = Image.new("RGB", (s["W"], s["H"]), "#eeeeee")
    jobs = [(tx, ty) for tx in range(s["x0"] // 256, (s["x0"] + s["W"] - 1) // 256 + 1)
            for ty in range(s["y0"] // 256, (s["y0"] + s["H"] - 1) // 256 + 1)]
    with ThreadPoolExecutor(2) as ex:
        for (tx, ty), t in zip(jobs, ex.map(lambda j: tile(s["z"], *j), jobs)):
            im.paste(t, (tx * 256 - s["x0"], ty * 256 - s["y0"]))
    im.save(f"maps/{s['id']}.jpg", quality=88)
    print(s["id"], len(jobs), flush=True)
