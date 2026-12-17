"""Turn sampled OSM element creation dates into first-id-of-each-year boundaries.

OpenStreetMap gives every new node, way and relation the next free id, so ids grow with time.
probe_id_dates.py asks the OSM API for the version-1 date of ~60-80 evenly spaced ids per type
(free, no key, a few hundred light requests). This script interpolates the id that was current on
1 January of each year and writes app/osm_id_years.json, used by the keyless building history.

usage (from backend/): python -m eval.osm_history.build_id_table way.json relation.json node.json
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[2] / "app" / "osm_id_years.json"


def boundaries(samples, first=2008, last=None):
    last = last or datetime.now(timezone.utc).year + 1
    ids = np.array([s[0] for s in samples], float)
    ts = np.array([datetime.fromisoformat(s[1].replace("Z", "+00:00")).timestamp() for s in samples])
    order = np.argsort(ids)
    # Creation time never goes back as ids grow; a few old ids carry odd dates (re-created objects),
    # so fit a monotone (isotonic) curve instead of trusting every sample.
    from sklearn.isotonic import IsotonicRegression

    ids, ts = ids[order], IsotonicRegression().fit_transform(ids[order], ts[order])
    out = {}
    for year in range(first, last + 1):
        t = datetime(year, 1, 1, tzinfo=timezone.utc).timestamp()
        if t < ts[0] or t > ts[-1]:
            continue
        out[str(year)] = int(np.interp(t, ts, ids))
    return out


if __name__ == "__main__":
    kinds = {}
    for path in sys.argv[1:]:
        kinds[Path(path).stem] = boundaries(json.loads(Path(path).read_text()))
    OUT.write_text(
        json.dumps(
            {
                "source": "OSM API version-1 timestamps of sampled ids",
                "built": datetime.now(timezone.utc).date().isoformat(),
                **kinds,
            },
            indent=1,
        )
    )
    print(OUT, {k: len(v) for k, v in kinds.items()})
