"""Tune a post-processing of the live land-cover model on the model's OWN held-out test places
(eval/landcover places.json split=test), never on the 9 fresh places of eval/accuracy.

Run from backend/:  python -m eval.landcover.build_dataset <test place ids>  then
                    python eval/landcover/tune_postprocess.py
Result 15 Dec 2026 (docs/MODEL_ACCURACY.md): no setting beat the live model on macro F1, so nothing was shipped.
"""

# ruff: noqa
import glob, itertools, os, sys

import numpy as np

sys.path.insert(0, ".")
from app import landcover_s2 as L
from app.satellite_model import sand_is_not_built
from eval.landcover.common import labels_from_wc
from scipy.ndimage import uniform_filter

P = os.path.join(os.path.dirname(__file__), "cache", "probs/")
os.makedirs(P, exist_ok=True)
rows = []
for f in sorted(glob.glob("eval/landcover/cache/*.npz")):
    d = np.load(f)
    refl = d["refl"].astype("float32")
    clear = d["clear"]
    truth = labels_from_wc(d["wc"])
    bbox = tuple(d["bbox"])
    cp = P + os.path.basename(f)
    if os.path.exists(cp):
        raw = np.load(cp)["raw"]
    else:
        b, _ = L.load()
        F = L.feature_stack(refl, clear)
        n, h, w = F.shape
        raw = b.predict(F.reshape(n, -1).T, num_threads=4).T.reshape(4, h, w).astype("float32")
        np.savez_compressed(cp, raw=raw)
    rows.append((os.path.basename(f), refl, clear, truth, bbox, raw))
print(len(rows), "boxes", flush=True)


def run(weights, smooth):
    cm = np.zeros((4, 4), int)
    for name, refl, clear, truth, bbox, raw in rows:
        pr = np.stack([uniform_filter(p, size=smooth, mode="nearest") for p in raw]) if smooth > 1 else raw
        lab = (pr * np.array(weights, dtype="float32")[:, None, None]).argmax(0).astype("uint8")
        lab = sand_is_not_built(lab, refl, bbox)
        ok = clear & (truth != 255)
        cm += np.bincount(truth[ok].astype(int) * 4 + lab[ok], minlength=16).reshape(4, 4)
    tp = np.diag(cm)
    prec = tp / cm.sum(0)
    rec = tp / cm.sum(1)
    f1 = 2 * prec * rec / (prec + rec)
    return tp.sum() / cm.sum(), f1.mean(), f1


base = run((1, 1, 1, 1), 3)
print("current", round(base[0], 4), round(base[1], 4), base[2].round(3), flush=True)
best = []
for wo, wt, wb, sm in itertools.product(
    [0.8, 1, 1.2, 1.4, 1.6, 1.8, 2.2], [0.8, 1, 1.2], [0.8, 1, 1.2], [3, 5, 7]
):
    r = run((wo, wb, wt, 1), sm)
    best.append((r[1], r[0], wo, wb, wt, sm, r[2].round(3)))
best.sort(reverse=True)
for b in best[:8]:
    print(b)
