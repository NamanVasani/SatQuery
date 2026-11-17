"""Download the one pinned pretrained checkpoint; never download during a user query."""
import hashlib
import sys
from pathlib import Path
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.landcover import MODEL_PATH, MODEL_SHA256, MODEL_URL


def install():
    if MODEL_PATH.is_file() and hashlib.sha256(MODEL_PATH.read_bytes()).hexdigest() == MODEL_SHA256:
        print("Verified land-cover model is already installed.")
        return
    with urlopen(MODEL_URL, timeout=60) as response:
        data = response.read(20 * 1024 * 1024 + 1)
    if len(data) > 20 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise SystemExit("Model download failed its size or SHA-256 check; no checkpoint was installed.")
    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = MODEL_PATH.with_suffix(".download")
    temporary.write_bytes(data)
    temporary.replace(MODEL_PATH)
    print("Installed and SHA-256 verified the 12 MB local land-cover model.")


if __name__ == "__main__":
    install()
