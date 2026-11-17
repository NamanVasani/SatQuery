"""Prepare image-only paired features; never expose test answers to development."""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"backend"))
from app.vqa import image_features, METADATA_SHA256


def archive_pairs(archive, filenames):
    names=[name for name in archive.namelist() if not name.endswith("/")]
    pairs={}
    for filename in filenames:
        first=[name for name in names if Path(name).name==filename and "im1" in Path(name).parts]
        second=[name for name in names if Path(name).name==filename and "im2" in Path(name).parts]
        if len(first)!=1 or len(second)!=1:
            raise ValueError(f"Ambiguous/missing SECOND pair: {filename}")
        pairs[filename]=(first[0],second[0])
    return pairs


def directory_pairs(root, filenames):
    pairs={}
    for name in filenames:
        if Path(name).name!=name:
            raise ValueError("Invalid source basename")
        first,second=root/"im1"/name,root/"im2"/name
        if not first.is_file() or not second.is_file():
            raise ValueError(f"Missing extracted source pair: {name}")
        pairs[name]=(first,second)
    return pairs


def main():
    data=ROOT/"backend/validation/public-benchmarks/cdvqa"
    second=ROOT/"backend/validation/public-benchmarks/second"
    manifest=json.loads((second/"manifest.json").read_text())
    if not manifest["zip_crc_verified"]:
        raise ValueError("SECOND integrity not verified")
    inventory=json.loads((data/"inventory.json").read_text())
    output=data/"features";output.mkdir(exist_ok=True)
    filenames=set()
    for split in ("Train","Val","Test","Test2"):
        filenames.update(row["file_name"] for row in json.loads((data/f"{split}_images.json").read_text())["images"] if row["active"])
    records=[]
    pairs=directory_pairs(second/"images",sorted(filenames))
    for number,(filename,(first,second_name)) in enumerate(pairs.items(),1):
        path=output/(filename+".npz")
        before,after=first.read_bytes(),second_name.read_bytes()
        before_hash=hashlib.sha256(before).hexdigest();after_hash=hashlib.sha256(after).hexdigest()
        if path.exists():
            with np.load(path,allow_pickle=False) as saved:
                if str(saved["before_sha256"])!=before_hash or str(saved["after_sha256"])!=after_hash or str(saved["encoder_metadata_sha256"])!=METADATA_SHA256:
                    raise ValueError("Cached feature/source mismatch")
        else:
            b=image_features(before)[0];a=image_features(after)[0]
            np.savez_compressed(path,features=np.concatenate([b,a,a-b]).astype("float32"),before_sha256=before_hash,after_sha256=after_hash,encoder_metadata_sha256=METADATA_SHA256)
        records.append({"file":filename,"before_archive_path":str(first.relative_to(second)),"after_archive_path":str(second_name.relative_to(second)),"before_sha256":before_hash,"after_sha256":after_hash,"feature_sha256":hashlib.sha256(path.read_bytes()).hexdigest()})
        if number%200==0:
            print(f"Paired features: {number}/{len(pairs)}",flush=True)
    report={"encoder_metadata_sha256":METADATA_SHA256,"second_archive_sha256":manifest["observed_sha256"],"pairs":records,
            "split_inventory":inventory["splits"],"labels_used_as_features":False,
            "temporal_order_status":"im1/im2 archive roles recorded; must verify against training-only semantic reference checks before qualification"}
    (data/"feature-manifest.json").write_text(json.dumps(report,indent=2))
    print(f"Prepared {len(records)} distinct pairs; no question/answer labels used as image features")


if __name__=="__main__":
    main()
