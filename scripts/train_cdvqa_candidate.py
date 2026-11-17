"""Frozen paired-image question classifier; train/validation annotations only."""
import hashlib
import json
from pathlib import Path
import numpy as np
import torch
from torch import nn
from train_rsvqa_candidate import Head, words

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"backend/validation/public-benchmarks/cdvqa"
OUTPUT=ROOT/"backend/validation/cdvqa-candidate-v1"


def load(split):
    images={row["id"]:row["file_name"] for row in json.loads((DATA/f"{split}_images.json").read_text())["images"] if row["active"]}
    answers={row["id"]:str(row["answer"]).strip().lower() for row in json.loads((DATA/f"{split}_answers.json").read_text())["answers"] if row["active"]}
    questions=[row for row in json.loads((DATA/f"{split}_questions.json").read_text())["questions"] if row["active"]]
    return [(q,images[q["img_id"]],answers[q["answers_ids"][0]]) for q in questions]


def main():
    order=json.loads((DATA/"temporal-order.json").read_text())
    assert order["verified"] and not order["final_labels_opened"]
    feature_manifest=json.loads((DATA/"feature-manifest.json").read_text())
    assert not feature_manifest["labels_used_as_features"]
    OUTPUT.mkdir(exist_ok=False)
    torch.manual_seed(20261117);np.random.seed(20261117);torch.set_num_threads(2)
    device="mps" if torch.backends.mps.is_available() else "cpu"
    protocol={"seed":20261117,"epochs":60,"batch_size":512,"learning_rate":.001,"device":device,
              "architecture":"Frozen ResNet18 features [before,after,after-before] + learned question embedding/fusion classifier",
              "gates":{"validation_accuracy":.6,"macro_type_accuracy":.45,"minimum_type_accuracy":.2,"image_shuffle_drop":.02},
              "selection":"Highest validation accuracy; no final test annotations loaded",
              "temporal_order_sha256":hashlib.sha256((DATA/"temporal-order.json").read_bytes()).hexdigest(),
              "feature_manifest_sha256":hashlib.sha256((DATA/"feature-manifest.json").read_bytes()).hexdigest(),
              "script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    (OUTPUT/"protocol.json").write_text(json.dumps(protocol,indent=2))
    train,val=load("Train"),load("Val")
    assert not {name for _,name,_ in train}&{name for _,name,_ in val}
    vocabulary={word:i+2 for i,word in enumerate(sorted({word for q,_,_ in train for word in words(q["question"])}))}
    labels=sorted({answer for _,_,answer in train});label_map={label:i for i,label in enumerate(labels)}
    records={row["file"]:row for row in feature_manifest["pairs"]}
    def tensors(rows):
        names=sorted({name for _,name,_ in rows});indices={name:i for i,name in enumerate(names)};arrays=[]
        for name in names:
            path=DATA/"features"/(name+".npz")
            assert hashlib.sha256(path.read_bytes()).hexdigest()==records[name]["feature_sha256"]
            with np.load(path,allow_pickle=False) as saved:
                feature=saved["features"]
                assert feature.shape==(1536,) and np.isfinite(feature).all()
                arrays.append(feature)
        tokens=np.zeros((len(rows),32),dtype="int64")
        for i,(q,_,_) in enumerate(rows):
            sequence=[vocabulary.get(word,1) for word in words(q["question"])];tokens[i,:len(sequence)]=sequence
        return (torch.from_numpy(np.stack(arrays)).to(device),torch.tensor([indices[name] for _,name,_ in rows],device=device),
                torch.from_numpy(tokens).to(device),torch.tensor([label_map.get(answer,-1) for _,_,answer in rows],device=device))
    tx,ti,tq,ty=tensors(train);vx,vi,vq,vy=tensors(val)
    model=Head(len(vocabulary)+2,len(labels));model.image[0]=nn.Linear(1536,256);model.to(device)
    optimizer=torch.optim.AdamW(model.parameters(),lr=.001)
    def predict(features):
        with torch.inference_mode():
            return torch.cat([model(features[vi[i:i+512]],vq[i:i+512]).argmax(1) for i in range(0,len(val),512)])
    best=-1;history=[]
    for epoch in range(60):
        model.train();order=torch.randperm(len(train),device=device)
        for start in range(0,len(train),512):
            batch=order[start:start+512];optimizer.zero_grad()
            loss=nn.functional.cross_entropy(model(tx[ti[batch]],tq[batch]),ty[batch]);loss.backward();optimizer.step()
        model.eval();accuracy=float((predict(vx)==vy).float().mean());history.append({"epoch":epoch+1,"validation_accuracy":accuracy})
        if accuracy>best:
            best=accuracy
            torch.save({"state_dict":{k:v.cpu() for k,v in model.state_dict().items()},"vocabulary":vocabulary,"answers":labels,"epoch":epoch+1},OUTPUT/"selected.pt")
        if (epoch+1)%10==0:print(f"CDVQA epoch {epoch+1}: validation {accuracy:.4f}",flush=True)
    saved=torch.load(OUTPUT/"selected.pt",map_location="cpu",weights_only=True);model.load_state_dict(saved["state_dict"]);model.eval()
    predictions=predict(vx);metrics={}
    for category in sorted({q["type"] for q,_,_ in val}):
        mask=torch.tensor([q["type"]==category for q,_,_ in val],device=device)
        metrics[category]=float((predictions[mask]==vy[mask]).float().mean())
    shuffled=float((predict(vx[torch.randperm(len(vx),device=device)])==vy).float().mean())
    qualified=best>=.6 and np.mean(list(metrics.values()))>=.45 and min(metrics.values())>=.2 and best-shuffled>=.02
    report={"qualified":bool(qualified),"validation_accuracy":best,"per_type":metrics,"shuffled_image_accuracy":shuffled,"image_dependence_drop":best-shuffled,
            "epochs":history,"checkpoint_sha256":hashlib.sha256((OUTPUT/"selected.pt").read_bytes()).hexdigest(),"final_labels_opened":False}
    (OUTPUT/"results.json").write_text(json.dumps(report,indent=2));print(json.dumps({k:v for k,v in report.items() if k!="epochs"}))


if __name__=="__main__":main()
