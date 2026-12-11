"""Read rabi-season Sentinel-2 observations for labelled fields (Earth Search COGs, resumable).
usage: fetch_series.py fields.csv season_year out_dir [n_blocks]
Be gentle on a shared home connection: SATQ_FETCH_WORKERS (default 1) processes and
SATQ_FETCH_PAUSE seconds (default 1.0) of rest after each scene, so the live app still gets bandwidth."""

import sys, os, json, csv, time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, as_completed
import pandas as pd, httpx
from rasterio.warp import transform

sys.path.insert(0, os.environ["SATQ_BACKEND"])
from app import crop_type as ct

fields_csv, year, out = sys.argv[1], int(sys.argv[2]), sys.argv[3]
nblk = int(sys.argv[4]) if len(sys.argv) > 4 else 120
os.makedirs(out, exist_ok=True)
d = pd.read_csv(fields_csv)
ks = []
for e, g in d.groupby("utm_epsg"):
    x, y = transform("EPSG:4326", f"EPSG:{e}", g.lon.tolist(), g.lat.tolist())
    ks += list(zip(g.index, [f"{e}_{int(a//20480)}_{int(c//20480)}" for a, c in zip(x, y)]))
d.loc[[i for i, _ in ks], "blk"] = [k for _, k in ks]
top = d.groupby("blk").size().sort_values(ascending=False).index[:nblk]
d = d[d.blk.isin(top)]
d.to_csv(os.path.join(out, "fields_used.csv"), index=False)
print(len(d), "fields in", len(top), "blocks", flush=True)

plan_path = os.path.join(out, "plan.json")
if os.path.exists(plan_path):
    plan = json.load(open(plan_path))
else:
    by_scene = defaultdict(list)
    items_by_id = {}
    with httpx.Client() as cl:
        for b, g in d.groupby("blk"):
            bbox = [g.lon.min() - 0.001, g.lat.min() - 0.001, g.lon.max() + 0.001, g.lat.max() + 0.001]
            items = ct.search_items(cl, bbox, year)
            for _, r in g.iterrows():
                for it in ct.select_scenes(items, r.lon, r.lat, year):
                    items_by_id[it["id"]] = it
                    by_scene[it["id"]].append([int(r.field_id), float(r.lon), float(r.lat)])
    plan = {"items": items_by_id, "points": by_scene}
    json.dump(plan, open(plan_path, "w"))
print(len(plan["items"]), "scenes", sum(len(v) for v in plan["points"].values()), "reads", flush=True)


def work(sid):
    path = os.path.join(out, f"obs_{sid}.csv")
    if os.path.exists(path):
        return sid, 0
    it = plan["items"][sid]
    pts = plan["points"][sid]
    vals = ct.read_points(it, [(p[1], p[2]) for p in pts])
    day = ct.item_day(it, year)
    tmp = path + ".tmp"
    with open(tmp, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["field_id", "day", "red", "nir", "swir16"])
        for p, v in zip(pts, vals):
            w.writerow([p[0], day, *v])
    os.replace(tmp, path)
    time.sleep(float(os.environ.get("SATQ_FETCH_PAUSE", "1.0")))
    return sid, len(pts)


if __name__ == "__main__":
    done = 0
    with ProcessPoolExecutor(max_workers=int(os.environ.get("SATQ_FETCH_WORKERS", "1"))) as ex:
        for f in as_completed([ex.submit(work, s) for s in plan["points"]]):
            try:
                f.result()
            except Exception as e:
                print("ERR", repr(e)[:200], flush=True)
            done += 1
            if done % 25 == 0:
                print("done", done, flush=True)
    print("FINISHED", flush=True)
