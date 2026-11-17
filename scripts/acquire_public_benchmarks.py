"""Acquire immutable author releases; stream/resume large files and verify Git/LFS hashes."""
import argparse
import hashlib
import json
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]/"backend/validation/public-benchmarks"


def digest(path, algorithm, git_blob=False):
    result = hashlib.new(algorithm)
    if git_blob:
        result.update(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        while chunk := stream.read(8*1024*1024):
            result.update(chunk)
    return result.hexdigest()


def download(client, directory, url, item):
    name = item["path"]
    if Path(name).name != name:
        raise ValueError("Only flat publisher filenames are supported")
    path = directory/name
    lfs = item.get("lfs")
    algorithm, expected = ("sha256",lfs["oid"]) if lfs else ("sha1",item["sha"] if "sha" in item else item["oid"])
    if not path.exists():
        partial = path.with_name(path.name+".part")
        offset = partial.stat().st_size if partial.exists() else 0
        if offset == item["size"] and digest(partial,algorithm,not lfs) == expected:
            partial.rename(path)
            return {"file":name,"size":path.stat().st_size,"publisher_hash":expected,"hash_kind":"LFS SHA256" if lfs else "Git blob SHA1","sha256":digest(path,"sha256")}
        with client.stream("GET",url,headers={"Range":f"bytes={offset}-"} if offset else {}) as response:
            response.raise_for_status()
            if offset and response.status_code == 206:
                if not response.headers.get("content-range", "").startswith(f"bytes {offset}-"):
                    raise ValueError("Unexpected resume offset")
                mode = "ab"
            else:
                mode, offset = "wb", 0
            with partial.open(mode) as stream:
                for chunk in response.iter_bytes(1024*1024):
                    offset += len(chunk)
                    if offset > item["size"]:
                        raise ValueError("Download exceeds publisher size")
                    stream.write(chunk)
        if partial.stat().st_size != item["size"]:
            raise ValueError("Incomplete download; partial preserved for resume")
        if digest(partial,algorithm,not lfs) != expected:
            raise ValueError("Publisher checksum mismatch; partial preserved")
        partial.rename(path)
    if path.stat().st_size != item["size"] or digest(path,algorithm,not lfs) != expected:
        raise ValueError("Existing cached file differs from publisher")
    return {"file":name,"size":path.stat().st_size,"publisher_hash":expected,"hash_kind":"LFS SHA256" if lfs else "Git blob SHA1","sha256":digest(path,"sha256")}


def main(dataset, training_images=False):
    directory = ROOT/dataset; directory.mkdir(parents=True,exist_ok=True)
    manifest_path = directory/"manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"dataset":dataset,"files":[],"status":"acquiring"}
    with httpx.Client(timeout=httpx.Timeout(120,read=180),follow_redirects=True) as client:
        if dataset == "vrsbench":
            if "revision" not in manifest:
                response=client.get("https://huggingface.co/api/datasets/xiang709/VRSBench"); response.raise_for_status()
                manifest["revision"]=response.json()["sha"]
            revision=manifest["revision"]
            response=client.get(f"https://huggingface.co/api/datasets/xiang709/VRSBench/tree/{revision}");response.raise_for_status()
            names={"Images_val.zip","VRSBench_EVAL_Cap.json","VRSBench_EVAL_referring.json","VRSBench_EVAL_vqa.json","VRSBench_train.json"}
            if training_images:
                names.add("Images_train.zip")
            items=sorted((item for item in response.json() if item["path"] in names),key=lambda item:item["size"])
            if {item["path"] for item in items}!=names:
                raise ValueError("Publisher benchmark inventory changed")
            base=f"https://huggingface.co/datasets/xiang709/VRSBench/resolve/{revision}/"
        else:
            if "revision" not in manifest:
                response=client.get("https://api.github.com/repos/YZHJessica/CDVQA/commits/main"); response.raise_for_status()
                manifest["revision"]=response.json()["sha"]
            revision=manifest["revision"]
            response=client.get(f"https://api.github.com/repos/YZHJessica/CDVQA/git/trees/{revision}");response.raise_for_status()
            items=[{**item,"path":item["path"]} for item in response.json()["tree"] if item["path"].endswith(".json")]
            if not items:
                raise ValueError("No publisher annotations")
            base=f"https://raw.githubusercontent.com/YZHJessica/CDVQA/{revision}/"
        manifest_path.write_text(json.dumps(manifest,indent=2))
        for item in items:
            record=download(client,directory,base+item["path"]+("?download=true" if dataset=="vrsbench" else ""),item)
            manifest["files"]=[row for row in manifest["files"] if row["file"]!=item["path"]]+[record]
            manifest_path.write_text(json.dumps(manifest,indent=2))
            print(f"{item['path']}: verified ({record['size']} bytes)",flush=True)
        manifest["status"]="verified";manifest_path.write_text(json.dumps(manifest,indent=2))


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("dataset",choices=("vrsbench","cdvqa"));parser.add_argument("--training-images",action="store_true");args=parser.parse_args()
    try:
        main(args.dataset,args.training_images)
    except httpx.HTTPError as exc:
        print(f"Acquisition failed: {type(exc).__name__}; cached files and partial download preserved.")
        raise SystemExit(1)
