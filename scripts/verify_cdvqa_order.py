"""Check im1/im2 orientation against training-only semantic masks and direction answers."""
import itertools
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import rasterio

ROOT=Path(__file__).resolve().parents[1]/"backend/validation/public-benchmarks"
PATTERNS={"nvg":r"non.vegetated|nvg", "trees":r"\btrees?\b", "low_vegetation":r"low vegetation", "water":r"\bwater\b", "buildings":r"\bbuildings?\b", "playgrounds":r"\bplaygrounds?\b"}


def counts(path):
    with rasterio.open(path) as raster:
        values=raster.read()
    if values.shape[0]==1:
        codes=values[0].astype("uint32");background=0
    else:
        values=values[:3].astype("uint32")
        codes=(values[0]<<16)|(values[1]<<8)|values[2];background=0xffffff
    unique,number=np.unique(codes,return_counts=True)
    return {int(key):int(n) for key,n in zip(unique,number,strict=True) if key!=background}


def main():
    data=ROOT/"cdvqa";images=ROOT/"second/images"
    image_records={row["id"]:row["file_name"] for row in json.loads((data/"Train_images.json").read_text())["images"] if row["active"]}
    names=set(sorted(set(image_records.values()))[:100])
    masks={name:(counts(images/"label1"/name),counts(images/"label2"/name)) for name in names}
    colors=sorted({key for pair in masks.values() for count in pair for key in count})
    if len(colors)!=6:
        raise ValueError(f"Expected six non-background semantic codes; found {len(colors)}")
    answers={row["id"]:str(row["answer"]).lower() for row in json.loads((data/"Train_answers.json").read_text())["answers"] if row["active"]}
    rows=[];support=Counter()
    for q in json.loads((data/"Train_questions.json").read_text())["questions"]:
        if not q["active"] or q["img_id"] not in image_records or image_records[q["img_id"]] not in names or q["type"] not in ("increase_or_not","decrease_or_not"):
            continue
        text=q["question"].lower();classes=[name for name,pattern in PATTERNS.items() if re.search(pattern,text)]
        if len(classes)!=1:
            continue
        expected=answers[q["answers_ids"][0]]
        if expected not in ("yes","no"):
            raise ValueError("Unexpected direction answer")
        rows.append((classes[0],image_records[q["img_id"]],q["type"]=="increase_or_not",expected=="yes"));support[classes[0]]+=1
    classes=list(PATTERNS)
    scores=[]
    for direction in (1,-1):
        matrix=np.zeros((6,6),dtype="int64")
        for cls,name,increasing,expected in rows:
            first,second=masks[name]
            for j,color in enumerate(colors):
                delta=direction*(second.get(color,0)-first.get(color,0))
                matrix[classes.index(cls),j]+=((delta>0) if increasing else (delta<0))==expected
        best=max(itertools.permutations(range(6)),key=lambda assignment:sum(matrix[i,j] for i,j in enumerate(assignment)))
        scores.append({"direction":direction,"agreement":sum(int(matrix[i,j]) for i,j in enumerate(best))/len(rows),"mapping":{cls:colors[best[i]] for i,cls in enumerate(classes)}})
    normal,reverse=scores
    verified=len(rows)>=200 and min(support.values())>=10 and len(support)==6 and normal["agreement"]>=.99 and normal["agreement"]-reverse["agreement"]>=.05
    report={"verified":verified,"training_pairs_checked":len(names),"questions_checked":len(rows),"support":dict(support),"orientation_scores":scores,
            "before":"im1" if verified else None,"after":"im2" if verified else None,"final_labels_opened":False,
            "method":"Infer one-to-one semantic code mapping on training masks and compare global increase/decrease answers in both orientations; no mask features enter model training."}
    (data/"temporal-order.json").write_text(json.dumps(report,indent=2));print(json.dumps(report))
    assert verified,"Temporal order/semantic code agreement needs investigation before qualification"


if __name__=="__main__":
    main()
