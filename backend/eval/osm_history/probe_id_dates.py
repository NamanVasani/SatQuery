import httpx, time, json, sys

c = httpx.Client(timeout=30, headers={"User-Agent": "SatQuery-AI/0.1 (local research tool)"})


def created(kind, i):
    for j in range(i, i + 40):
        r = c.get(f"https://api.openstreetmap.org/api/0.6/{kind}/{j}/history.json")
        if r.status_code == 200:
            return j, r.json()["elements"][0]["timestamp"]
        time.sleep(0.2)
    return None


kind, top, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
out = []
for k in range(1, n + 1):
    i = int(top * k / n)
    res = created(kind, i)
    print(kind, i, res, flush=True)
    if res:
        out.append(res)
    time.sleep(0.5)
json.dump(out, open(f"{kind}.json", "w"))
