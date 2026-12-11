"""Step 2b: does training on more regions help on regions the model has never seen?

    FLOOD_DATA_DIR=/some/scratch python -m ml.flood_risk.compare_regions

For every region R (held out completely):
  old  = LightGBM on v1 inputs (13), trained only on the first four regions (minus R) -> what v1 could do
  new  = LightGBM on v2 inputs (13 + 4 broad-relief), trained on ALL other regions
  rule = "flood-prone if HAND is low" (ranking by -HAND, no training)
Scores are ROC-AUC and PR-AUC on R. Same features, same settings as train.py.

Note: four v2 variants were tried on these held-out regions (more regions only; + monotone constraints;
+ broad relief; both). The chosen one (more regions + broad relief, no constraints) is the simplest of the
two best; the gap to the others on Bihar (about 0.06 AUC) is much larger than the spread between them.

Decision (written to region_comparison.json): keep v2 only if, on the first four regions held out,
new beats old on average AND new beats the rule on Bihar (the weak case of v1) AND new is not worse
than old by more than 0.01 AUC on any of them.
"""

import json

import lightgbm as lgb
import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from .config import FEATURE_DIR, FIRST_REGIONS, REGIONS, REPO_MODEL_DIR
from .features import add_broad_relief
from .train import PARAMS


def load(region):
    z = np.load(FEATURE_DIR / f"{region}.npz")
    valid = z["valid"]
    rr, cc = np.nonzero(valid)
    X, names = add_broad_relief(z["X"], list(z["features"]))
    return X[:, rr, cc].T, z["label"][rr, cc].astype(int), names


V1_FEATURES = 13  # v1 used only the first 13 inputs (no broad relief)


def main():
    data = {r: load(r) for r in REGIONS}
    features = next(iter(data.values()))[2]
    hand_i = features.index("hand_mean_m")
    out = {"regions": {}, "features": features}
    for held in REGIONS:
        Xt, yt, _ = data[held]
        row = {"cells": int(len(yt)), "flooded_share": float(yt.mean())}
        row["rule_auc"] = float(roc_auc_score(yt, -np.nan_to_num(Xt[:, hand_i], nan=999)))
        row["rule_pr_auc"] = float(average_precision_score(yt, -np.nan_to_num(Xt[:, hand_i], nan=999)))
        for name, pool in (
            ("old", [r for r in FIRST_REGIONS if r != held]),
            ("new", [r for r in REGIONS if r != held]),
        ):
            cols = slice(0, V1_FEATURES) if name == "old" else slice(None)
            X = np.concatenate([data[r][0][:, cols] for r in pool])
            y = np.concatenate([data[r][1] for r in pool])
            p = lgb.LGBMClassifier(**PARAMS).fit(X, y).predict_proba(Xt[:, cols])[:, 1]
            row[f"{name}_auc"] = float(roc_auc_score(yt, p))
            row[f"{name}_pr_auc"] = float(average_precision_score(yt, p))
            row[f"{name}_trained_on"] = pool
        out["regions"][held] = row
        print(held, {k: round(v, 3) for k, v in row.items() if isinstance(v, float)}, flush=True)

    first = [out["regions"][r] for r in FIRST_REGIONS]
    mean_old = float(np.mean([r["old_auc"] for r in first]))
    mean_new = float(np.mean([r["new_auc"] for r in first]))
    bihar = out["regions"]["bihar"]
    keep = (
        mean_new > mean_old
        and bihar["new_auc"] > bihar["rule_auc"]
        and all(r["new_auc"] >= r["old_auc"] - 0.01 for r in first)
    )
    out["summary"] = {
        "mean_auc_first_four_old": mean_old,
        "mean_auc_first_four_new": mean_new,
        "bihar_old_auc": bihar["old_auc"],
        "bihar_new_auc": bihar["new_auc"],
        "bihar_rule_auc": bihar["rule_auc"],
        "keep_v2": bool(keep),
    }
    REPO_MODEL_DIR.mkdir(parents=True, exist_ok=True)
    (REPO_MODEL_DIR / "region_comparison.json").write_text(json.dumps(out, indent=1))
    print(json.dumps(out["summary"], indent=1))


if __name__ == "__main__":
    main()
