"""Acquire SECOND through the dataset authors' public link; no publisher hash is supplied."""
import json
import zipfile
from pathlib import Path
import httpx
from acquire_public_benchmarks import digest

URL="https://drive.usercontent.google.com/download?id=1mN8jzCKKK27p3ODGoDgepjiRYGQpB34u&export=download&confirm=t"
SIZE=3785055247


def main():
    directory=Path("backend/validation/public-benchmarks/second");directory.mkdir(parents=True,exist_ok=True)
    path=directory/"second_dataset.zip";partial=path.with_suffix(".zip.part")
    with httpx.Client(timeout=httpx.Timeout(120,read=180),follow_redirects=True) as client:
        if not path.exists():
            offset=partial.stat().st_size if partial.exists() else 0
            with client.stream("GET",URL,headers={"Range":f"bytes={offset}-"} if offset else {}) as response:
                response.raise_for_status()
                if offset and response.status_code==206:
                    if not response.headers.get("content-range","").startswith(f"bytes {offset}-"):
                        raise ValueError("Incorrect archive resume offset")
                    mode="ab"
                else:
                    offset=0;mode="wb"
                with partial.open(mode) as stream:
                    for chunk in response.iter_bytes(1024*1024):
                        offset+=len(chunk)
                        if offset>SIZE:
                            raise ValueError("Author archive size changed; partial preserved")
                        stream.write(chunk)
            assert partial.stat().st_size==SIZE,"Incomplete archive; rerun to resume"
            partial.rename(path)
    assert path.stat().st_size==SIZE
    with zipfile.ZipFile(path) as archive:
        files=archive.infolist()
        assert len(files)<100000 and sum(item.file_size for item in files)<20*1024**3
        assert archive.testzip() is None,"Archive CRC failure"
        groups=sorted({str(Path(item.filename).parent) for item in files if not item.is_dir()})
    report={"source":"https://captain-whu.github.io/SCD/","file_id":"1mN8jzCKKK27p3ODGoDgepjiRYGQpB34u","size":SIZE,
            "observed_sha256":digest(path,"sha256"),"publisher_checksum_available":False,"zip_crc_verified":True,"directories":groups,
            "limitations":["Observed SHA256 is not an independently published checksum. Verify CDVQA filename mappings and temporal ordering before using the pairs."]}
    (directory/"manifest.json").write_text(json.dumps(report,indent=2));print(json.dumps(report))


if __name__=="__main__":
    try:
        main()
    except httpx.HTTPError as exc:
        print(f"Acquisition failed: {type(exc).__name__}; partial archive preserved.")
        raise SystemExit(1)
