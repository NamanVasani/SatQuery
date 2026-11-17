"""One frozen development-only VQA candidate; never loads test annotations."""
import hashlib
import json
import re
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

import numpy as np
import torch
from rasterio.io import MemoryFile
from rasterio.enums import Resampling
from torch import nn
from torchvision.models import ResNet18_Weights, resnet18

from acquire_rsvqa import main as acquire

FILES = {
    "LR_split_train_answers.json":"a5ff787f9977b0050b9bbf4e32bbb533",
    "LR_split_train_questions.json":"935d59a05d126496fe61c541b4ab2d55",
    "LR_split_train_images.json":"7d1e7c099c65e39b3e773578cdabe79a",
    "LR_split_val_answers.json":"61ba49ece26c989f81a9a1e2fe0d475b",
    "LR_split_val_questions.json":"67b99979ebd468330355d656bf4d6d29",
    "LR_split_val_images.json":"7a9f267d2cd106025c45a2b68dce5351",
}
ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "backend/validation/public-rsvqa-lr"
OUTPUT = ROOT / "backend/validation/rsvqa-candidate-v2"
sys.path.insert(0, str(ROOT / "backend"))
from app.vqa_labels import answer_category


def words(text):
    return re.findall(r"[a-z]+|\d+", text.lower())[:32]


class Head(nn.Module):
    def __init__(self, vocabulary, answers):
        super().__init__()
        self.embedding = nn.Embedding(vocabulary, 128, padding_idx=0)
        self.image = nn.Sequential(nn.Linear(512,256),nn.ReLU())
        self.language = nn.Sequential(nn.Linear(128,256),nn.ReLU())
        self.answer = nn.Sequential(nn.Linear(256,256),nn.ReLU(),nn.Dropout(.2),nn.Linear(256,answers))

    def forward(self, image, tokens):
        mask = (tokens != 0).unsqueeze(-1)
        text = (self.embedding(tokens)*mask).sum(1)/mask.sum(1).clamp(min=1)
        return self.answer(self.image(image)*self.language(text))


def load(split):
    questions = json.loads((DATA/f"LR_split_{split}_questions.json").read_text())["questions"]
    answers = {a["id"]:a["answer"] for a in json.loads((DATA/f"LR_split_{split}_answers.json").read_text())["answers"] if a["active"]}
    return [(q, answer_category(answers[q["answers_ids"][0]])) for q in questions if q["active"]]


def main():
    acquire(FILES)
    OUTPUT.mkdir(exist_ok=False)
    torch.manual_seed(20261116); np.random.seed(20261116); torch.set_num_threads(2)
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    protocol = {"seed":20261116,"epochs":60,"learning_rate":.001,"batch_size":512,"device":device,
                "encoder":"torchvision ResNet18 IMAGENET1K_V1 frozen; 224 bilinear; standard ImageNet normalization",
                "selection":"Highest validation exact-match; no test labels accessed",
                "answer_encoding":"Authors' RSVQA-LR range_numbers=True count bins; v1 used raw counts and is preserved separately",
                "qualification":{"validation_accuracy":.7,"minimum_type_accuracy":.5,"shuffled_image_accuracy_drop":.01},
                "train_val_md5":FILES,"script_sha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "prior_test_exposure":"Old class-fraction baseline was evaluated; this candidate cannot treat that test as never previously opened. No test records are read by training."}
    (OUTPUT/"protocol.json").write_text(json.dumps(protocol, indent=2))
    train, val = load("train"), load("val")
    train_ids = {q["img_id"] for q,_ in train}; val_ids = {q["img_id"] for q,_ in val}
    assert not train_ids & val_ids
    vocabulary = {word:i+2 for i,word in enumerate(sorted({w for q,_ in train for w in words(q["question"])}))}
    labels = sorted({answer for _,answer in train}); label_map = {answer:i for i,answer in enumerate(labels)}
    encoder = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1); encoder.fc = nn.Identity(); encoder.eval().to(device)
    image_features = {}; mean = torch.tensor([.485,.456,.406],device=device)[None,:,None,None]; std = torch.tensor([.229,.224,.225],device=device)[None,:,None,None]
    image_hashes = {"train":set(),"val":set()}
    with zipfile.ZipFile(DATA/"Images_LR.zip") as archive, torch.inference_mode():
        ids = sorted(train_ids | val_ids)
        for start in range(0,len(ids),16):
            batch = []
            for image_id in ids[start:start+16]:
                data = archive.read(f"Images_LR/{image_id}.tif")
                image_hashes["train" if image_id in train_ids else "val"].add(hashlib.sha256(data).hexdigest())
                with MemoryFile(data) as memory, memory.open() as raster:
                    assert raster.count == 3 and raster.dtypes == ("uint8",)*3
                    batch.append(raster.read(out_shape=(3,224,224),resampling=Resampling.bilinear))
            features = encoder((torch.tensor(np.stack(batch),device=device,dtype=torch.float32)/255-mean)/std).cpu()
            image_features.update(zip(ids[start:start+16],features,strict=True))
    assert not image_hashes["train"] & image_hashes["val"]
    del encoder
    def tensors(rows):
        tokens = np.zeros((len(rows),32),dtype="int64")
        for i,(q,_) in enumerate(rows):
            sequence = [vocabulary.get(word,1) for word in words(q["question"])]
            tokens[i,:len(sequence)] = sequence
        return torch.stack([image_features[q["img_id"]] for q,_ in rows]).to(device), torch.from_numpy(tokens).to(device), torch.tensor([label_map.get(a,-1) for _,a in rows],device=device)
    tx,tq,ty = tensors(train); vx,vq,vy = tensors(val)
    model = Head(len(vocabulary)+2,len(labels)).to(device); optimizer = torch.optim.AdamW(model.parameters(),lr=.001)
    best = -1; history = []; started = time.monotonic()
    def predictions(images):
        with torch.inference_mode():
            return torch.cat([model(images[i:i+512],vq[i:i+512]).argmax(1) for i in range(0,len(val),512)])
    for epoch in range(60):
        model.train(); order = torch.randperm(len(train),device=device)
        for start in range(0,len(train),512):
            batch = order[start:start+512]; optimizer.zero_grad()
            loss = nn.functional.cross_entropy(model(tx[batch],tq[batch]),ty[batch]); loss.backward(); optimizer.step()
        model.eval(); pred = predictions(vx); accuracy = float((pred==vy).float().mean())
        history.append({"epoch":epoch+1,"validation_accuracy":accuracy})
        if accuracy > best:
            best = accuracy
            torch.save({"state_dict":{k:v.cpu() for k,v in model.state_dict().items()},"vocabulary":vocabulary,"answers":labels,"epoch":epoch+1},OUTPUT/"selected.pt")
        if (epoch+1)%10 == 0:
            print(f"epoch {epoch+1}: validation {accuracy:.4f}",flush=True)
    saved = torch.load(OUTPUT/"selected.pt",map_location="cpu",weights_only=True)
    model.load_state_dict(saved["state_dict"]); model.eval(); pred = predictions(vx)
    metrics = {}
    for category in sorted({q["type"] for q,_ in val}):
        mask = torch.tensor([q["type"]==category for q,_ in val],device=device)
        metrics[category] = float((pred[mask]==vy[mask]).float().mean())
    permutation = torch.randperm(len(val),device=device)
    shuffled_accuracy = float((predictions(vx[permutation])==vy).float().mean())
    qualified = best>=.7 and min(metrics.values())>=.5 and best-shuffled_accuracy>=.01
    report = {"qualified":qualified,"validation_accuracy":best,"per_type":metrics,"shuffled_image_accuracy":shuffled_accuracy,
              "image_dependence_drop":best-shuffled_accuracy,"epochs":history,"seconds":time.monotonic()-started,
              "checkpoint_sha256":hashlib.sha256((OUTPUT/"selected.pt").read_bytes()).hexdigest(),"final_test_opened_by_training":False}
    (OUTPUT/"results.json").write_text(json.dumps(report,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!="epochs"}),flush=True)


if __name__ == "__main__":
    main()
