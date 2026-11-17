"""Export only a development-qualified VRSBench question head."""
import hashlib
import json

import numpy as np
import onnxruntime as ort
import torch

from train_rsvqa_candidate import Head
from train_vrs_vqa import OUTPUT, ROOT


def main():
    report=json.loads((OUTPUT/"results.json").read_text())
    assert report["qualified"] and not report["final_vqa_answers_read"]
    checkpoint=OUTPUT/"selected.pt"
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest()==report["checkpoint_sha256"]
    saved=torch.load(checkpoint,map_location="cpu",weights_only=True)
    model=Head(len(saved["vocabulary"])+2,len(saved["answers"]));model.load_state_dict(saved["state_dict"]);model.eval();torch.set_num_threads(2)
    path=ROOT/"backend/models/vrs-vqa.onnx"
    torch.onnx.export(model,(torch.zeros(1,512),torch.ones(1,32,dtype=torch.long)),str(path),input_names=["features","tokens"],output_names=["logits"],
        dynamic_axes={"features":{0:"batch"},"tokens":{0:"batch"},"logits":{0:"batch"}},opset_version=17,dynamo=False)
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    session=ort.InferenceSession(str(path),sess_options=options,providers=["CPUExecutionProvider"])
    rng=np.random.default_rng(20261117);features=rng.normal(size=(3,512)).astype("float32");tokens=rng.integers(0,len(saved["vocabulary"])+2,size=(3,32),dtype="int64")
    with torch.inference_mode():expected=model(torch.from_numpy(features),torch.from_numpy(tokens)).numpy()
    actual=session.run(None,{"features":features,"tokens":tokens})[0];np.testing.assert_allclose(actual,expected,rtol=1e-4,atol=1e-4)
    metadata={"checkpoint_sha256":report["checkpoint_sha256"],"head_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
        "vocabulary":saved["vocabulary"],"answers":saved["answers"],"validation_accuracy":report["validation_accuracy"],
        "source":"VRSBench official train VQA records; internal source-parent development holdout; four evaluation-input copies removed from training",
        "preprocessing":"Shared frozen ResNet18 ImageNet-normalized RGB 224x224 features; 32 regex word/number tokens; training vocabulary and answers only",
        "encoder_metadata_sha256":"4affcbf772d5721a7068d4049ac570a3a6e3118f9f442843f2df142dd48b881d"}
    metadata_path=path.with_suffix(".json");metadata_path.write_text(json.dumps(metadata,indent=2))
    print(json.dumps({"metadata_sha256":hashlib.sha256(metadata_path.read_bytes()).hexdigest(),"checkpoint_sha256":report["checkpoint_sha256"],"maximum_logit_error":float(np.max(np.abs(actual-expected)))}))


if __name__=="__main__":main()
