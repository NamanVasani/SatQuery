"""Record real answers for the ready places of the light server (app/light_server.py). Nothing is invented:
each answer is what the full version returned for the same request the page sends.

1. Start the full version on this computer (no keys and no DATABASE_URL needed):
     AUTH_REQUIRED=0 SATQUERY_DB_PATH=/tmp/ready.sqlite3 .venv/bin/python -m uvicorn app.main:app --port 8400
2. Record (raw answers are kept in --raw, so a run can be repeated or continued):
     .venv/bin/python scripts/record_ready.py --raw /somewhere/outside/the/repo
3. Look at the pictures (they are written next to the raw answers), then pack them into app/ready_data:
     .venv/bin/python scripts/record_ready.py --raw /somewhere/outside/the/repo --pack

Packing only makes the pictures smaller: photos become JPEG, maps with few colours become palette PNG, all at
their full size (1920 pixels). The hashes in the answers are those of the original pictures.
"""

import argparse
import base64
import gzip
import hashlib
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.light_server import READY_DIR, request_key  # noqa: E402
from ready_places import PLACES  # noqa: E402

KEEP_HEADERS = {
    "x-satquery-provenance": "X-SatQuery-Provenance",
    "x-satquery-scene-id": "X-SatQuery-Scene-Id",
    "x-satquery-cloud-cover": "X-SatQuery-Cloud-Cover",
    "content-disposition": "Content-Disposition",
}
HD = {"width": 1920, "height": 1920}
MONTHS = ("January February March April May June July August September October November December").split()


def sides(box: list[float]) -> dict:
    return dict(zip(("west", "south", "east", "north"), box))


# ---------------------------------------------------------------- the requests each page sends


class Recorder:
    def __init__(self, api: str, raw: Path):
        self.api, self.raw = api, raw

    def ask(self, spot: dict, method: str, path: str, body: dict | None = None, key: str | None = None):
        """One request, answered from the raw folder when it was already recorded."""
        url, _, query = path.partition("?")
        key = key or request_key(method, url, query, body)
        name = hashlib.sha256(key.encode()).hexdigest()[:16]
        folder = self.raw / spot["id"]
        meta, data = folder / f"{name}.json", folder / f"{name}.bin"
        if not meta.exists():
            began = time.time()
            status, headers, content = self.send(method, path, body)
            if status != 200:
                raise SystemExit(f"{spot['id']}: {method} {url}: HTTP {status} {content[:400]!r}")
            folder.mkdir(parents=True, exist_ok=True)
            data.write_bytes(content)
            kept = {new: headers[old] for old, new in KEEP_HEADERS.items() if old in headers}
            meta.write_text(json.dumps({
                "key": key, "place": spot["id"], "on": date.today().isoformat(), "headers": kept,
                "type": headers.get("content-type", "").split(";")[0],
            }))  # fmt: skip
            print(
                f"{spot['id']:22} {url:36} {time.time() - began:5.0f} s {len(content) // 1024:6} KB",
                flush=True,
            )
        content = data.read_bytes()
        return json.loads(content) if json.loads(meta.read_text())["type"] == "application/json" else None

    def send(self, method, path, body):
        data = json.dumps(body).encode() if body is not None else None
        while True:
            request = urllib.request.Request(
                self.api + path, data, {"Content-Type": "application/json"}, method=method
            )
            try:
                with urllib.request.urlopen(request, timeout=900) as reply:
                    return reply.status, {k.lower(): v for k, v in reply.headers.items()}, reply.read()
            except urllib.error.HTTPError as problem:
                if problem.code != 429:
                    return problem.code, {}, problem.read()
                time.sleep(15)

    # ---- one method per page

    def flood(self, p):
        self.ask(p, "POST", "/api/analysis/flood-check", sides(p["box"]))

    def monsoon(self, p):
        w, s, e, n = p["box"]
        self.ask(p, "GET", f"/api/flood-risk/season?lon={(w + e) / 2:.4f}&lat={(s + n) / 2:.4f}")
        self.ask(p, "POST", "/api/analysis/flood-check", {**sides(p["box"]), "date_to": p["date_to"]})

    def flood_risk(self, p):
        self.ask(p, "POST", "/api/flood-risk/area", {"bbox": p["box"]})

    def farm(self, p):
        self.ask(p, "POST", "/api/analysis/farm-health", {**sides(p["box"]), "months": p["months"]})

    def crop_type(self, p):
        self.ask(p, "GET", "/api/crop-map/model")
        self.ask(p, "POST", "/api/crop-map/area", {**sides(p["box"]), "year": p.get("year")})

    def crop_atlas(self, p):
        self.ask(p, "GET", "/api/crop-atlas/options")
        found = self.ask(p, "POST", "/api/crop-atlas/analyse", {"crop": p["crop"], "country": p["iso3"]})
        for level in ("adm1", "adm2") if found["country"]["has_districts"] else ("adm1",):
            self.ask(p, "GET", f"/api/crop-atlas/geo/{p['iso3']}/{level}")

    def analysis(self, p):
        area = {
            **sides(p["box"]),
            "date_from": p["date_from"],
            "date_to": p["date_to"],
            "max_cloud_cover": 18,
        }
        scene = self.ask(p, "POST", "/api/satellite/search", area)[0]
        full = {**area, **HD, "scene_id": scene["id"]}
        found = self.ask(p, "POST", "/api/analysis/question", {
            **full, "question": p["question"], "question_id": p["question"]})  # fmt: skip
        self.ask(p, "POST", "/api/satellite/image", full)
        self.ask(p, "POST", "/api/satellite/image", {**full, "render": found["statistics"]["index"]})

    def change(self, p):
        years = {"before": p["before_year"], "after": p["after_year"]}
        found = self.ask(p, "POST", "/api/analysis/change", {
            **sides(p["box"]), **HD, "max_cloud_cover": 18, "index": p["index"], "threshold": 0.12,
            **{f"{period}_from": f"{year}-01-01" for period, year in years.items()},
            **{f"{period}_to": f"{year}-12-31" for period, year in years.items()}})  # fmt: skip
        for period, year in years.items():
            body = {**sides(p["box"]), **HD, "date_from": f"{year}-01-01", "date_to": f"{year}-12-31",
                    "max_cloud_cover": 18, "scene_id": found[f"{period}_scene"]["id"]}  # fmt: skip
            self.ask(p, "POST", "/api/satellite/image", body)
            self.ask(p, "POST", "/api/satellite/image", {**body, "render": p["index"]})
        self.ask(p, "POST", "/api/infrastructure/history", {
            **sides(p["box"]), "year_from": years["before"], "year_to": years["after"]})  # fmt: skip

    def radar(self, p):
        area = {
            **sides(p["box"]),
            **HD,
            "date_from": p["date_from"],
            "date_to": p["date_to"],
            "max_cloud_cover": 18,
        }
        found = self.ask(p, "POST", "/api/analysis/sar", {
            **area, "question": p["question"], "question_id": p["question"]})  # fmt: skip
        self.ask(p, "POST", "/api/satellite/sar-image", {**area, "scene_id": found["scene"]["id"]})
        if p.get("both"):
            self.ask(p, "POST", "/api/analysis/optical-sar", {
                k: v for k, v in area.items() if k not in HD})  # fmt: skip

    def landcover(self, p):
        area = {
            **sides(p["box"]),
            "date_from": p["date_from"],
            "date_to": p["date_to"],
            "max_cloud_cover": 18,
        }
        self.ask(p, "POST", "/api/analysis/landcover", {**area, **HD})
        for question in p["scene_questions"]:
            self.ask(p, "POST", "/api/analysis/scene-question", {**area, "question": question})

    def night_lights(self, p):
        years = {"start_year": p["start_year"], "end_year": p["end_year"], "monthly_year": None}
        if "box" in p:
            self.ask(p, "POST", "/api/nightlights/analyze", {
                "bbox": p["box"], "place": f"{p['name']}, {p['country']}", **years})  # fmt: skip
        else:
            shapes = json.loads((ROOT.parent / "public/data/countries.geojson").read_text())["features"]
            shape = next(f["geometry"] for f in shapes if f["properties"]["ADM0_A3"] == p["iso3"])
            self.ask(p, "POST", "/api/nightlights/country", {
                "country": p["iso3"], "name": p["country"], "geometry": shape, **years})  # fmt: skip

    def city_report(self, p):
        body = {"bbox": p["box"], "city": p["name"], "year_a": p["before_year"], "year_b": p["after_year"]}
        job_key = request_key("POST", "/api/cityreport/start", "", body)
        state = {"status": "running"}
        job = self.ask(p, "POST", "/api/cityreport/start", body)["job"]
        done = f"GET /api/cityreport/job/ready-{p['id']}"
        name = hashlib.sha256(done.encode()).hexdigest()[:16]
        if not (self.raw / p["id"] / f"{name}.json").exists():
            while state["status"] == "running":
                time.sleep(3)
                state = json.loads(self.send("GET", f"/api/cityreport/job/{job}", None)[2])
            if state["status"] != "done":
                raise SystemExit(f"{p['id']}: {state}")
            self.ask(p, "GET", f"/api/cityreport/job/{job}", key=done)
            # The page asks for the recorded job by a name that never changes.
            start = self.raw / p["id"] / f"{hashlib.sha256(job_key.encode()).hexdigest()[:16]}.bin"
            start.write_text(json.dumps({**json.loads(start.read_text()), "job": f"ready-{p['id']}"}))
        self.ask(p, "POST", "/api/cityreport/pdf", body)


# ---------------------------------------------------------------- packing


def small_picture(data: bytes) -> bytes:
    """The same picture in fewer bytes: a palette PNG for a map, a JPEG for a photo."""
    image = Image.open(io.BytesIO(data))
    image.load()
    has_alpha = image.mode in ("RGBA", "LA") or "transparency" in image.info
    image = image.convert("RGBA" if has_alpha else "RGB")
    if has_alpha and image.getchannel("A").getextrema() == (255, 255):
        image, has_alpha = image.convert("RGB"), False
    if has_alpha and image.getcolors(20_000) is None:
        # A photo with holes (clouds left out): the holes get the light grey of the app's "no data".
        image, has_alpha = (
            Image.alpha_composite(Image.new("RGBA", image.size, (235, 235, 235, 255)), image),
            False,
        )
        image = image.convert("RGB")
    out = io.BytesIO()
    few = image.getcolors(256) is not None
    if few or has_alpha:
        method = Image.Quantize.FASTOCTREE if has_alpha else Image.Quantize.MEDIANCUT
        image.quantize(256, method=method, dither=Image.Dither.NONE).save(out, "PNG", optimize=True)
    else:
        image.save(out, "JPEG", quality=72, optimize=True, progressive=True)
    return min((out.getvalue(), data), key=len)


def mime(data: bytes) -> str:
    return "image/jpeg" if data[:3] == b"\xff\xd8\xff" else "image/png"


def small_answer(value):
    if isinstance(value, dict):
        return {k: small_answer(v) for k, v in value.items()}
    if isinstance(value, list):
        return [small_answer(v) for v in value]
    if isinstance(value, str) and (match := re.match(r"(data:image/\w+;base64,)?(iVBORw0K.*)", value, re.S)):
        data = small_picture(base64.b64decode(match.group(2)))
        return (f"data:{mime(data)};base64," if match.group(1) else "") + base64.b64encode(data).decode()
    return value


def small_pdf(data: bytes) -> bytes:
    """The same PDF with its photos as JPEG."""
    from pypdf import PdfWriter

    book = PdfWriter(clone_from=io.BytesIO(data))
    for page in book.pages:
        for picture in page.images:
            if picture.image.mode == "RGB" and len(picture.data) > 100_000:
                picture.replace(picture.image, quality=75)
    out = io.BytesIO()
    book.write(out)
    return min((out.getvalue(), data), key=len)


def plain_date(day: str) -> str:
    year, month, number = day.split("-")
    return f"{int(number)} {MONTHS[int(month) - 1]} {year}"


def pack(raw: Path) -> None:
    files = READY_DIR / "files"
    files.mkdir(parents=True, exist_ok=True)
    for old in files.iterdir():
        old.unlink()
    answers, places, sizes = {}, [], {}
    for spot in PLACES:
        metas = sorted((raw / spot["id"]).glob("*.json"))
        if not metas:
            raise SystemExit(f"{spot['id']} is not recorded yet")
        for path in metas:
            meta, content = json.loads(path.read_text()), path.with_suffix(".bin").read_bytes()
            if meta["key"] in answers:  # the same list for every place of a page (crop names, model card)
                continue
            entry = {"type": meta["type"], "on": meta["on"], "headers": meta["headers"]}
            if meta["type"] == "application/json":
                text = json.dumps(
                    small_answer(json.loads(content)), separators=(",", ":"), ensure_ascii=False
                )
                content, end = gzip.compress(text.encode(), 9, mtime=0), ".json.gz"
                entry["gzip"] = True
            elif meta["type"].startswith("image/"):
                content = small_picture(content)
                entry["type"] = mime(content)
                end = ".jpg" if entry["type"] == "image/jpeg" else ".png"
            else:
                content, end = small_pdf(content), ".pdf"
            name = f"{spot['id']}-{path.stem[:8]}{end}"
            (files / name).write_bytes(content)
            answers[meta["key"]] = {"file": f"files/{name}", **entry}
            sizes[spot["id"]] = sizes.get(spot["id"], 0) + len(content)
        day = max(json.loads(path.read_text())["on"] for path in metas)
        places.append({**spot, "recorded_on": plain_date(day)})
    (READY_DIR / "index.json").write_text(
        json.dumps({"places": places, "answers": answers}, indent=1, ensure_ascii=False)
    )
    for name, size in sizes.items():
        print(f"{name:22} {size / 1024 / 1024:5.2f} MB")
    print(f"{len(places)} places, {len(answers)} answers, {sum(sizes.values()) / 1024 / 1024:.1f} MB")


def show(raw: Path, spot: dict) -> None:
    """Write every picture of a place as a file, to look at before packing."""

    def walk(value, trail):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{trail}-{k}")
        elif isinstance(value, str) and (
            match := re.match(r"(?:data:image/\w+;base64,)?(iVBORw0K.*)", value, re.S)
        ):
            (raw / spot["id"] / f"{trail}.png").write_bytes(base64.b64decode(match.group(1)))

    for path in (raw / spot["id"]).glob("*.json"):
        meta, data = json.loads(path.read_text()), path.with_suffix(".bin")
        if meta["type"] == "application/json":
            walk(json.loads(data.read_text()), f"picture-{path.stem[:6]}")
        elif meta["type"].startswith("image/"):
            (raw / spot["id"] / f"picture-{path.stem[:6]}.png").write_bytes(data.read_bytes())


if __name__ == "__main__":
    options = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    options.add_argument("--api", default="http://127.0.0.1:8400")
    options.add_argument("--raw", type=Path, required=True)
    options.add_argument("--only", nargs="*", help="ids of the places to record")
    options.add_argument("--pack", action="store_true")
    chosen = options.parse_args()
    if chosen.pack:
        pack(chosen.raw)
    else:
        recorder = Recorder(chosen.api, chosen.raw)
        for spot in PLACES:
            if chosen.only and spot["id"] not in chosen.only:
                continue
            try:
                getattr(recorder, spot["page"].strip("/").replace("-", "_"))(spot)
                show(chosen.raw, spot)
            except SystemExit as problem:
                print("NOT RECORDED", problem, flush=True)
