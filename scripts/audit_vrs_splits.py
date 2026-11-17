"""Audit image identity overlap; no evaluation reference captions are read."""
import json
from pathlib import Path


def main():
    root=Path(__file__).resolve().parents[1]/"backend/validation/public-benchmarks/vrsbench"
    train=json.loads((root/"features-train.json").read_text())["images"]
    evaluation=json.loads((root/"features-val.json").read_text())["images"]
    names={row["image"] for row in train}&{row["image"] for row in evaluation}
    hashes={row["source_sha256"] for row in train}&{row["source_sha256"] for row in evaluation}
    excluded=[row["image"] for row in train if row["source_sha256"] in hashes]
    (root/"training-exclusions.json").write_text(json.dumps({"reason":"Exact encoded-byte overlap with official evaluation inputs; no reference captions used","excluded_training_images":excluded,"evaluation_hashes":sorted(hashes)},indent=2))
    parents=lambda rows:{Path(row["image"]).stem.split("_")[0] for row in rows}
    report={"train_images":len(train),"evaluation_images":len(evaluation),"shared_basenames":sorted(names),"identical_encoded_image_hashes":sorted(hashes),
            "excluded_training_images":excluded,"shared_source_parent_ids":len(parents(train)&parents(evaluation)),"reference_captions_opened":False,
            "limitations":["Encoded-byte hashes do not establish perceptual uniqueness. Source-parent overlap is reported; this is the prescribed split, not a new geographic holdout."]}
    (root/"split-audit.json").write_text(json.dumps(report,indent=2));print(json.dumps({key:value for key,value in report.items() if key!="limitations"}))
    retained=[row for row in train if row["image"] not in excluded]
    assert not names and not ({row["source_sha256"] for row in retained}&{row["source_sha256"] for row in evaluation}),"Retained training inputs overlap evaluation"


if __name__=="__main__":main()
