"""Freeze both official test-cohort predictions before reading either answer file."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
import numpy as np
import onnxruntime as ort

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"backend/validation/public-benchmarks/cdvqa"
OUTPUT=ROOT/"backend/validation/cdvqa-final-v1"


def main():
    OUTPUT.mkdir(exist_ok=False)
    metadata=json.loads((ROOT/"backend/models/change-vqa.json").read_text())
    head=ROOT/"backend/models/change-vqa.onnx"
    assert hashlib.sha256(head.read_bytes()).hexdigest()==metadata["onnx_sha256"]
    development=json.loads((ROOT/"backend/validation/cdvqa-candidate-v1/results.json").read_text())
    assert development["qualified"] and not development["final_labels_opened"]
    protocol={"checkpoint_sha256":metadata["checkpoint_sha256"],"export_metadata_sha256":hashlib.sha256((ROOT/"backend/models/change-vqa.json").read_bytes()).hexdigest(),
              "script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"gates":{"accuracy":.6,"macro_type_accuracy":.45,"minimum_type_accuracy":.2},
              "cohorts":"Test and Test2 share 968 image pairs; report separately, never as independent images","test_based_tuning":False}
    (OUTPUT/"protocol.json").write_text(json.dumps(protocol,indent=2))
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    session=ort.InferenceSession(str(head),sess_options=options,providers=["CPUExecutionProvider"])
    manifest=json.loads((DATA/"feature-manifest.json").read_text());records={row["file"]:row for row in manifest["pairs"]}
    features={};cohorts={}
    for split in ("Test","Test2"):
        images={row["id"]:row["file_name"] for row in json.loads((DATA/f"{split}_images.json").read_text())["images"] if row["active"]}
        questions=[row for row in json.loads((DATA/f"{split}_questions.json").read_text())["questions"] if row["active"]]
        predictions=[]
        for start in range(0,len(questions),512):
            batch=questions[start:start+512];tokens=np.zeros((len(batch),32),dtype="int64");arrays=[]
            for i,q in enumerate(batch):
                name=images[q["img_id"]]
                if name not in features:
                    path=DATA/"features"/(name+".npz");assert hashlib.sha256(path.read_bytes()).hexdigest()==records[name]["feature_sha256"]
                    with np.load(path,allow_pickle=False) as saved:features[name]=saved["features"]
                arrays.append(features[name]);words=re.findall(r"[a-z]+|\d+",q["question"].lower())[:32]
                tokens[i,:len(words)]=[metadata["vocabulary"].get(word,1) for word in words]
            logits=session.run(None,{"features":np.stack(arrays),"tokens":tokens})[0];assert np.isfinite(logits).all()
            for q,index in zip(batch,logits.argmax(1),strict=True):
                predictions.append({"id":q["id"],"image":images[q["img_id"]],"type":q["type"],"answer":metadata["answers"][int(index)]})
        (OUTPUT/f"{split}-predictions.json").write_text(json.dumps(predictions))
        cohorts[split]=(questions,predictions)
    results={}
    # Both prediction files are immutable inputs now; only here open final answers.
    for split,(questions,predictions) in cohorts.items():
        answers={row["id"]:str(row["answer"]).strip().lower() for row in json.loads((DATA/f"{split}_answers.json").read_text())["answers"] if row["active"]}
        count=Counter();correct=Counter()
        for q,p in zip(questions,predictions,strict=True):
            count[q["type"]]+=1;correct[q["type"]]+=p["answer"] in [answers[i] for i in q["answers_ids"]]
        metrics={key:{"total":n,"correct":correct[key],"accuracy":correct[key]/n} for key,n in count.items()};accuracy=sum(correct.values())/len(predictions)
        macro=float(np.mean([row["accuracy"] for row in metrics.values()]))
        results[split]={"accuracy":accuracy,"macro_type_accuracy":macro,"per_type":metrics,"questions":len(predictions),"qualified":accuracy>=.6 and macro>=.45 and min(row["accuracy"] for row in metrics.values())>=.2,
                        "prediction_sha256":hashlib.sha256((OUTPUT/f"{split}-predictions.json").read_bytes()).hexdigest()}
    (OUTPUT/"results.json").write_text(json.dumps(results,indent=2));print(json.dumps(results))


if __name__=="__main__":main()
