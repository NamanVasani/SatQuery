"""Export the validation-qualified paired-image head and verify numerical parity."""
import hashlib
import json
from pathlib import Path
import numpy as np
import onnxruntime as ort
import torch
from torch import nn
from train_rsvqa_candidate import Head

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/"backend/validation/cdvqa-candidate-v1"


def main():
    report=json.loads((SOURCE/"results.json").read_text())
    assert report["qualified"] and not report["final_labels_opened"]
    checkpoint=SOURCE/"selected.pt"
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest()==report["checkpoint_sha256"]
    saved=torch.load(checkpoint,map_location="cpu",weights_only=True)
    model=Head(len(saved["vocabulary"])+2,len(saved["answers"]));model.image[0]=nn.Linear(1536,256)
    model.load_state_dict(saved["state_dict"]);model.eval();torch.set_num_threads(2)
    path=ROOT/"backend/models/change-vqa.onnx"
    torch.onnx.export(model,(torch.zeros(1,1536),torch.ones(1,32,dtype=torch.long)),str(path),input_names=["features","tokens"],output_names=["logits"],
                      dynamic_axes={"features":{0:"batch"},"tokens":{0:"batch"},"logits":{0:"batch"}},opset_version=17,dynamo=False)
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    session=ort.InferenceSession(str(path),sess_options=options,providers=["CPUExecutionProvider"])
    rng=np.random.default_rng(20261117);features=rng.normal(size=(3,1536)).astype("float32");tokens=rng.integers(0,len(saved["vocabulary"])+2,size=(3,32),dtype="int64")
    with torch.inference_mode():expected=model(torch.from_numpy(features),torch.from_numpy(tokens)).numpy()
    actual=session.run(None,{"features":features,"tokens":tokens})[0];np.testing.assert_allclose(actual,expected,rtol=1e-4,atol=1e-4)
    metadata={"checkpoint_sha256":report["checkpoint_sha256"],"onnx_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"vocabulary":saved["vocabulary"],"answers":saved["answers"],
              "source":"CDVQA official training/validation splits; SECOND im1 before, im2 after verified on training semantic masks",
              "validation_accuracy":report["validation_accuracy"],"validation_per_type":report["per_type"],
              "preprocessing":"ResNet18 ImageNet-normalized RGB 224x224 features [before,after,after-before]; 32 regex word/number tokens; train vocabulary only"}
    meta=path.with_suffix(".json");meta.write_text(json.dumps(metadata,indent=2))
    print(json.dumps({"metadata_sha256":hashlib.sha256(meta.read_bytes()).hexdigest(),"head_sha256":metadata["onnx_sha256"],"logit_max_error":float(np.max(np.abs(actual-expected)))}))


if __name__=="__main__":main()
