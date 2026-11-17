"""Task-local, publisher-checksummed Java 11 for standard caption metrics."""
import hashlib
import json
import tarfile
from pathlib import Path
import httpx
from acquire_public_benchmarks import digest

DIRECTORY=Path(__file__).resolve().parents[1]/"backend/validation/public-benchmarks/tools"


def main():
    DIRECTORY.mkdir(parents=True,exist_ok=True)
    metadata_path=DIRECTORY/"java-source.json"
    with httpx.Client(timeout=120,follow_redirects=True) as client:
        if metadata_path.exists():
            source=json.loads(metadata_path.read_text())
        else:
            response=client.get("https://api.adoptium.net/v3/assets/latest/11/hotspot",params={"architecture":"aarch64","image_type":"jre","os":"mac"});response.raise_for_status()
            row=response.json()[0];package=row["binary"]["package"]
            source={"release":row["release_name"],"url":package["link"],"sha256":package["checksum"],"size":package["size"]}
            assert source["size"]<300*1024**2
            metadata_path.write_text(json.dumps(source,indent=2))
        archive=DIRECTORY/"java11.tar.gz"
        if not archive.exists():
            partial=archive.with_suffix(".gz.part")
            with client.stream("GET",source["url"]) as response:
                response.raise_for_status();size=0
                with partial.open("wb") as stream:
                    for chunk in response.iter_bytes(1024*1024):
                        size+=len(chunk)
                        if size>source["size"]:raise ValueError("Runtime archive exceeds publisher size")
                        stream.write(chunk)
            assert size==source["size"] and digest(partial,"sha256")==source["sha256"]
            partial.rename(archive)
    assert digest(archive,"sha256")==source["sha256"]
    destination=DIRECTORY/"java11"
    if not destination.exists():
        with tarfile.open(archive) as bundle:bundle.extractall(destination,filter="data")
    binaries=[path for path in destination.rglob("java") if path.parent.name=="bin" and path.is_file()]
    assert len(binaries)==1
    (DIRECTORY/"java.json").write_text(json.dumps({**source,"home":str(binaries[0].parent.parent.relative_to(DIRECTORY))},indent=2))
    print(f"Verified task-local Java: {source['release']}")


if __name__=="__main__":main()
