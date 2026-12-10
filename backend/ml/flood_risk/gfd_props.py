"""Read the small properties.json inside a Global Flood Database event zip with HTTP range requests."""

import json
import struct
import urllib.request

UA = {"User-Agent": "flood-risk-research-script"}


def _get(url, start, end):
    rng = f"bytes={start}-{end}"
    req = urllib.request.Request(url, headers={**UA, "Range": rng})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def event_properties(url: str) -> dict:
    req = urllib.request.Request(url, headers={**UA, "Range": "bytes=-65536"})
    with urllib.request.urlopen(req, timeout=120) as r:
        tail = r.read()
    i = tail.find(b"PK\x01\x02")
    while i != -1:
        size = struct.unpack("<I", tail[i + 20 : i + 24])[0]
        nlen = struct.unpack("<H", tail[i + 28 : i + 30])[0]
        offset = struct.unpack("<I", tail[i + 42 : i + 46])[0]
        name = tail[i + 46 : i + 46 + nlen]
        if name.endswith(b"_properties.json"):
            head = _get(url, offset, offset + 30 + nlen + 512 + size)
            ln, le = struct.unpack("<HH", head[26:30])
            return json.loads(head[30 + ln + le : 30 + ln + le + size])
        i = tail.find(b"PK\x01\x02", i + 4)
    return {}
