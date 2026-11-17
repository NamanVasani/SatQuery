"""Freeze all image-conditioned predictions before opening official caption references."""
import hashlib
import json
from pathlib import Path
import numpy as np
import onnxruntime as ort
from caption_metrics import caption_metrics
from train_vrs_caption import decode

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"backend/validation/public-benchmarks/vrsbench"
OUTPUT=ROOT/"backend/validation/vrs-caption-final-v2-deduplicated"


def main():
    OUTPUT.mkdir(exist_ok=False)
    metadata=json.loads((ROOT/"backend/models/caption.json").read_text())
    development=json.loads((ROOT/"backend/validation/vrs-caption-v2-deduplicated/results.json").read_text())
    assert development["qualified"] and not development["official_evaluation_references_opened"]
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    sessions=[]
    for name in ("initial","step"):
        path=ROOT/f"backend/models/caption-{name}.onnx";assert hashlib.sha256(path.read_bytes()).hexdigest()==metadata[f"{name}_sha256"]
        sessions.append(ort.InferenceSession(str(path),sess_options=options,providers=["CPUExecutionProvider"]))
    protocol={"checkpoint_sha256":metadata["checkpoint_sha256"],"export_metadata_sha256":hashlib.sha256((ROOT/"backend/models/caption.json").read_bytes()).hexdigest(),
              "script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"gates":{"BLEU_4":.05,"CIDEr":.1,"unique_caption_fraction":.1},
              "metrics":"pycocoevalcap 1.2, published PTB tokenization, Java 11; raw metric units, no remote judging","test_based_tuning":False,
              "prior_exposure":"V1 evaluated before four exact input overlaps were discovered. V2 excludes those training copies by hash only, keeps the recipe unchanged, and does not use final captions for fitting or selection."}
    (OUTPUT/"protocol.json").write_text(json.dumps(protocol,indent=2))
    manifest=json.loads((DATA/"features-val.json").read_text());rows=manifest["images"];predictions={}
    for start in range(0,len(rows),64):
        batch=rows[start:start+64];arrays=[]
        for row in batch:
            path=DATA/"features-val"/(row["image"]+".npz");assert hashlib.sha256(path.read_bytes()).hexdigest()==row["features_sha256"]
            with np.load(path,allow_pickle=False) as saved:arrays.append(saved["features"])
        visual=sessions[0].run(None,{"features":np.stack(arrays)})[0];hidden=visual[None].copy();tokens=np.full((len(batch),1),2,dtype="int64");finished=np.zeros(len(batch),dtype=bool);sequences=[]
        for _ in range(metadata["maximum_tokens"]):
            logits,hidden=sessions[1].run(None,{"visual":visual,"tokens":tokens,"hidden":hidden});tokens=logits.argmax(-1).astype("int64");tokens[finished]=0
            sequences.append(tokens[:,0]);finished|=tokens[:,0]==3
            if finished.all():break
        sequences=np.stack(sequences,axis=1)
        for row,tokens in zip(batch,sequences,strict=True):predictions[row["image"]]=decode(tokens,metadata["vocabulary"])
        if start%1024==0:print(f"Frozen caption predictions: {min(start+64,len(rows))}/{len(rows)}",flush=True)
    prediction_path=OUTPUT/"predictions.json";prediction_path.write_text(json.dumps(predictions))
    # First access to official reference text occurs after all predictions are saved.
    references={}
    for row in json.loads((DATA/"VRSBench_EVAL_Cap.json").read_text()):
        key=Path(str(row["image_id"])).name;value=row["ground_truth"]
        references.setdefault(key,[]).extend(value if isinstance(value,list) else [value])
    scores=caption_metrics(references,predictions);unique=len(set(predictions.values()))/len(predictions)
    report={"images":len(predictions),"metrics":scores,"unique_caption_fraction":unique,"qualified":scores["BLEU_4"]>=.05 and scores["CIDEr"]>=.1 and unique>=.1,
            "prediction_sha256":hashlib.sha256(prediction_path.read_bytes()).hexdigest(),"remote_judge_metrics":"Not run; no cloud credentials/authorization configured",
            "limitations":["Automatic lexical metrics do not guarantee factual object counts, spatial relationships or correctness on private/sensor-shifted data.","CIDEr is reported in raw pycocoevalcap units; BLEU/ROUGE/METEOR are fractions, not percentages."]}
    (OUTPUT/"results.json").write_text(json.dumps(report,indent=2));print(json.dumps(report))


if __name__=="__main__":main()
