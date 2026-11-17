"""Freeze VQA predictions before scoring; no final-answer tuning or cloud calls."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import onnxruntime as ort

from train_vrs_vqa import DATA, ROOT, OUTPUT as DEVELOPMENT

OUTPUT=ROOT/"backend/validation/vrs-vqa-final-v1"


def main():
    OUTPUT.mkdir(exist_ok=False)
    development=json.loads((DEVELOPMENT/"results.json").read_text())
    assert development["qualified"] and not development["final_vqa_answers_read"]
    raw=(ROOT/"backend/models/vrs-vqa.json").read_bytes();metadata=json.loads(raw)
    path=ROOT/"backend/models/vrs-vqa.onnx"
    assert hashlib.sha256(path.read_bytes()).hexdigest()==metadata["head_sha256"]
    protocol={"checkpoint_sha256":metadata["checkpoint_sha256"],"export_metadata_sha256":hashlib.sha256(raw).hexdigest(),
        "metric":"Lowercase trimmed exact match, separate from author semantic/cloud judging", "test_based_tuning":False,
        "gates":json.loads((DEVELOPMENT/"protocol.json").read_text())["gates"],
        "reference_handling":"Official input JSON embeds references. Extract only input fields first; inference sees only question-only artifact. Reference values are accessed for scoring after all predictions are frozen. Prior schema inspection disclosed.",
        "script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (OUTPUT/"protocol.json").write_text(json.dumps(protocol,indent=2))
    annotation=DATA/"VRSBench_EVAL_vqa.json"
    inputs=[{key:row[key] for key in ("image_id","question","question_id","type")} for row in json.loads(annotation.read_text())]
    (OUTPUT/"question-inputs.json").write_text(json.dumps(inputs))
    manifest={row["image"]:row for row in json.loads((DATA/"features-val.json").read_text())["images"]}
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    session=ort.InferenceSession(str(path),sess_options=options,providers=["CPUExecutionProvider"])
    features={};predictions=[]
    for start in range(0,len(inputs),256):
        batch=inputs[start:start+256];arrays=[];tokens=np.zeros((len(batch),32),dtype="int64")
        for i,row in enumerate(batch):
            name=Path(str(row["image_id"])).name
            if name not in features:
                feature_path=DATA/"features-val"/(name+".npz")
                assert hashlib.sha256(feature_path.read_bytes()).hexdigest()==manifest[name]["features_sha256"]
                with np.load(feature_path,allow_pickle=False) as saved:features[name]=saved["features"].copy()
            arrays.append(features[name]);words=re.findall(r"[a-z]+|\d+",row["question"].lower())[:32]
            tokens[i,:len(words)]=[metadata["vocabulary"].get(word,1) for word in words]
        logits=session.run(None,{"features":np.stack(arrays),"tokens":tokens})[0];assert np.isfinite(logits).all()
        predictions.extend({"question_id":row["question_id"],"answer":metadata["answers"][int(index)]} for row,index in zip(batch,logits.argmax(1),strict=True))
    prediction_path=OUTPUT/"predictions.json";prediction_path.write_text(json.dumps(predictions))
    # Final answer values are used only after the whole prediction file is frozen.
    references=json.loads(annotation.read_text());count=Counter();correct=Counter()
    for row,prediction in zip(references,predictions,strict=True):
        assert row["question_id"]==prediction["question_id"]
        count[row["type"]]+=1;correct[row["type"]]+=str(row["ground_truth"]).strip().lower()==prediction["answer"]
    report={"questions":len(predictions),"exact_match_accuracy":sum(correct.values())/len(predictions),
        "per_type":{kind:{"questions":n,"correct":correct[kind],"accuracy":correct[kind]/n} for kind,n in count.items()},
        "prediction_sha256":hashlib.sha256(prediction_path.read_bytes()).hexdigest(),
        "semantic_judge":"Unrun; no authorized cloud judge configured. Exact match is not an equivalent score.",
        "limitations":"Engineering development gates and public exact-match results do not establish official SIH qualification or sensor-transfer accuracy."}
    (OUTPUT/"results.json").write_text(json.dumps(report,indent=2));print(json.dumps(report))


if __name__=="__main__":main()
