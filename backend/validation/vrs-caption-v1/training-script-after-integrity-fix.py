"""One image-conditioned caption candidate; official evaluation references stay closed."""
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from torch import nn
from caption_metrics import caption_metrics

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/"backend/validation/public-benchmarks/vrsbench"
OUTPUT=ROOT/"backend/validation/vrs-caption-v2-deduplicated"


def tokenize(text):
    return re.findall(r"[a-z]+(?:'[a-z]+)?|\d+|[.,;:!?()-]",text.lower())[:118]


def development_group(name):
    parent=Path(name).stem.split("_")[0]
    return hashlib.sha256(parent.encode()).digest()[0]<26


class CaptionModel(nn.Module):
    def __init__(self,vocabulary):
        super().__init__()
        self.visual=nn.Linear(512,256);self.embedding=nn.Embedding(vocabulary,128,padding_idx=0)
        self.decoder=nn.GRU(384,256,batch_first=True);self.dropout=nn.Dropout(.2);self.output=nn.Linear(256,vocabulary)

    def forward(self,features,tokens):
        visual=torch.relu(self.visual(features))
        inputs=torch.cat([self.embedding(tokens),visual[:,None].expand(-1,tokens.shape[1],-1)],dim=-1)
        decoded,_=self.decoder(inputs,visual[None])
        return self.output(self.dropout(decoded))

    def generate(self,features):
        visual=torch.relu(self.visual(features));hidden=visual[None];token=torch.full((len(features),1),2,device=features.device,dtype=torch.long)
        rows=[];finished=torch.zeros(len(features),dtype=torch.bool,device=features.device)
        for _ in range(96):
            decoded,hidden=self.decoder(torch.cat([self.embedding(token),visual[:,None]],dim=-1),hidden)
            token=self.output(decoded).argmax(-1);token=torch.where(finished[:,None],torch.zeros_like(token),token)
            rows.append(token[:,0]);finished|=token[:,0]==3
            if bool(finished.all()):break
        return torch.stack(rows,dim=1).cpu().tolist()


def decode(tokens,vocabulary):
    words=[]
    for token in tokens:
        if token==3:break
        if token>3:words.append(vocabulary[token])
    return re.sub(r"\s+([.,;:!?])",r"\1"," ".join(words)) or "No supported scene description."


def main():
    OUTPUT.mkdir(exist_ok=False)
    torch.manual_seed(20261117);np.random.seed(20261117);torch.set_num_threads(2)
    device="mps" if torch.backends.mps.is_available() else "cpu"
    manifest=json.loads((DATA/"features-train.json").read_text())
    captions=json.loads((DATA/"training-captions.json").read_text())
    records={row["image"]:row for row in manifest["images"]}
    exclusions=json.loads((DATA/"training-exclusions.json").read_text())
    names=sorted(set(captions)-set(exclusions["excluded_training_images"]));train=[name for name in names if not development_group(name)];val=[name for name in names if development_group(name)]
    assert len(train)>10000 and len(val)>500 and not set(train)&set(val)
    protocol={"seed":20261117,"epochs":25,"batch_size":64,"learning_rate":.001,"device":device,
              "split":"Official training images only; deterministic 10% source-parent-group holdout",
              "selection":"Lowest internal validation token loss; official evaluation captions never opened",
              "integrity_correction":"Exclude training copies byte-identical to evaluation inputs; v1 result invalidated; model, epochs and gates unchanged",
              "excluded_training_images":exclusions["excluded_training_images"],
              "gates":{"BLEU_4":.05,"CIDEr":.1,"shuffled_image_CIDEr_drop":.02,"unique_caption_fraction":.1},
              "feature_manifest_sha256":hashlib.sha256((DATA/"features-train.json").read_bytes()).hexdigest(),
              "script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"train_images":len(train),"validation_images":len(val)}
    (OUTPUT/"protocol.json").write_text(json.dumps(protocol,indent=2))
    counts=Counter(word for name in train for word in tokenize(captions[name][0]))
    vocabulary=["<pad>","<unk>","<bos>","<eos>"]+sorted(word for word,n in counts.items() if n>=2)
    ids={word:i for i,word in enumerate(vocabulary)}
    def tensors(selected):
        features=[];tokens=np.zeros((len(selected),120),dtype="int64")
        for i,name in enumerate(selected):
            path=DATA/"features-train"/(name+".npz")
            assert hashlib.sha256(path.read_bytes()).hexdigest()==records[name]["features_sha256"]
            with np.load(path,allow_pickle=False) as item:features.append(item["features"])
            sequence=[2]+[ids.get(word,1) for word in tokenize(captions[name][0])]+[3]
            tokens[i,:len(sequence)]=sequence
        return torch.from_numpy(np.stack(features)).to(device),torch.from_numpy(tokens).to(device)
    tx,ty=tensors(train);vx,vy=tensors(val)
    model=CaptionModel(len(vocabulary)).to(device);optimizer=torch.optim.AdamW(model.parameters(),lr=.001)
    history=[];best=float("inf")
    for epoch in range(25):
        model.train();order=torch.randperm(len(train),device=device)
        for start in range(0,len(train),64):
            batch=order[start:start+64];optimizer.zero_grad()
            logits=model(tx[batch],ty[batch,:-1]);loss=nn.functional.cross_entropy(logits.flatten(0,1),ty[batch,1:].flatten(),ignore_index=0)
            loss.backward();nn.utils.clip_grad_norm_(model.parameters(),5);optimizer.step()
        model.eval();total=0;support=0
        with torch.inference_mode():
            for start in range(0,len(val),64):
                target=vy[start:start+64,1:];logits=model(vx[start:start+64],vy[start:start+64,:-1])
                total+=float(nn.functional.cross_entropy(logits.flatten(0,1),target.flatten(),ignore_index=0,reduction="sum"));support+=int((target!=0).sum())
        loss=total/support;history.append({"epoch":epoch+1,"validation_token_loss":loss})
        if loss<best:
            best=loss;torch.save({"state_dict":{k:v.cpu() for k,v in model.state_dict().items()},"vocabulary":vocabulary,"epoch":epoch+1},OUTPUT/"selected.pt")
        print(f"Caption epoch {epoch+1}: validation token loss {loss:.4f}",flush=True)
    saved=torch.load(OUTPUT/"selected.pt",map_location="cpu",weights_only=True);model.load_state_dict(saved["state_dict"]);model.eval()
    def generate(features):
        predictions={}
        with torch.inference_mode():
            for start in range(0,len(val),64):
                rows=model.generate(features[start:start+64])
                predictions.update({name:decode(tokens,vocabulary) for name,tokens in zip(val[start:start+64],rows,strict=True)})
        return predictions
    predictions=generate(vx);shuffled=generate(vx[torch.randperm(len(val),device=device)])
    references={name:captions[name] for name in val}
    scores=caption_metrics(references,predictions);shuffled_scores=caption_metrics(references,shuffled)
    unique=len(set(predictions.values()))/len(predictions)
    qualified=scores["BLEU_4"]>=.05 and scores["CIDEr"]>=.1 and scores["CIDEr"]-shuffled_scores["CIDEr"]>=.02 and unique>=.1
    report={"qualified":qualified,"metrics":scores,"shuffled_image_metrics":shuffled_scores,"unique_caption_fraction":unique,
            "epochs":history,"checkpoint_sha256":hashlib.sha256((OUTPUT/"selected.pt").read_bytes()).hexdigest(),"official_evaluation_references_opened":False}
    (OUTPUT/"validation-predictions.json").write_text(json.dumps(predictions))
    (OUTPUT/"results.json").write_text(json.dumps(report,indent=2));print(json.dumps({key:value for key,value in report.items() if key!="epochs"}))


if __name__=="__main__":main()
