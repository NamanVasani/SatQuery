"""Fetch publisher-pinned RSVQA LR test inputs; preserve original archives."""
import hashlib
from pathlib import Path
import httpx

FILES = {
    "Images_LR.zip":"2329258d74d54600628b8652a0e42672",
    "LR_split_test_questions.json":"9bddc53d7399a43378f743ec0ff1f95f",
    "LR_split_test_answers.json":"f925d70eb74bb4094966670cb4c2f840",
    "LR_split_test_images.json":"4a5ae90a5686bbcffd1d7ec06ddbb692",
}


def main(files=FILES):
    output = Path("backend/validation/public-rsvqa-lr")
    output.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=180, follow_redirects=True) as client:
        for name, md5 in files.items():
            path = output / name
            if not path.exists():
                with client.stream("GET", f"https://zenodo.org/records/6344334/files/{name}?download=1") as response:
                    response.raise_for_status()
                    with path.open("xb") as stream:
                        for chunk in response.iter_bytes():
                            stream.write(chunk)
            if hashlib.md5(path.read_bytes()).hexdigest() != md5:
                raise ValueError(f"Publisher hash mismatch: {name}; preserve the failed download for diagnosis")
            print(f"{name}: publisher checksum verified", flush=True)


if __name__ == "__main__":
    main()
