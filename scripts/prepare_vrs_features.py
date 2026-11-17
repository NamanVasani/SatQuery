"""Cache frozen image embeddings; evaluation captions are never loaded here."""
import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from app.vqa import image_features, METADATA_SHA256
from acquire_public_benchmarks import digest


def captions(records):
    result={}
    for row in records:
        turns=row["conversations"]
        for first,second in zip(turns,turns[1:]):
            if first["from"]=="human" and "[caption]" in first["value"] and second["from"]=="gpt":
                name=Path(row["image"]).name
                result.setdefault(name,[])
                if second["value"] not in result[name]:
                    result[name].append(second["value"])
    if not result:
        raise ValueError("No training captions found")
    return result


def image_members(archive):
    result={}
    for name in archive.namelist():
        path=Path(name)
        if "__MACOSX" in path.parts or path.name.startswith("._") or path.suffix.lower() not in (".png",".jpg",".jpeg"):
            continue
        if path.name in result:
            raise ValueError("Ambiguous image basename")
        result[path.name]=name
    return result


def main(split):
    directory=ROOT/"backend/validation/public-benchmarks/vrsbench"
    archive_path=directory/f"Images_{split}.zip"
    manifest=json.loads((directory/"manifest.json").read_text())
    record=next(row for row in manifest["files"] if row["file"]==archive_path.name)
    if digest(archive_path,"sha256")!=record["sha256"]:
        raise ValueError("Image archive hash mismatch")
    output=directory/f"features-{split}";output.mkdir(exist_ok=True)
    reports=[]
    with zipfile.ZipFile(archive_path) as archive:
        members=image_members(archive)
        if split=="train":
            training=captions(json.loads((directory/"VRSBench_train.json").read_text()))
            if not set(training).issubset(members):
                raise ValueError("Training caption/image identity mismatch")
            names=sorted(training)
            (directory/"training-captions.json").write_text(json.dumps(training))
        else:
            names=sorted(members)
        for number,name in enumerate(names,1):
            path=output/(name+".npz")
            data=archive.read(members[name]);sha=hashlib.sha256(data).hexdigest()
            if path.exists():
                with np.load(path,allow_pickle=False) as cached:
                    if str(cached["source_sha256"])!=sha or str(cached["encoder_metadata_sha256"])!=METADATA_SHA256:
                        raise ValueError("Feature cache provenance mismatch")
            else:
                np.savez_compressed(path,features=image_features(data)[0],source_sha256=sha,encoder_metadata_sha256=METADATA_SHA256)
            reports.append({"image":name,"source_sha256":sha,"features_sha256":digest(path,"sha256")})
            if number%500==0:
                print(f"{split} image features: {number}/{len(names)}",flush=True)
    report={"split":split,"archive_sha256":record["sha256"],"encoder_metadata_sha256":METADATA_SHA256,"images":reports,"evaluation_captions_opened":False}
    (directory/f"features-{split}.json").write_text(json.dumps(report,indent=2))
    print(f"Prepared {len(reports)} {split} images")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("split",choices=("train","val"));main(parser.parse_args().split)
