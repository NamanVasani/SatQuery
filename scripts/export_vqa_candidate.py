"""Export the validation-qualified VQA candidate; no final labels are loaded."""
import hashlib
import json
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch
from torch import nn
from torchvision.models import ResNet18_Weights, resnet18
from train_rsvqa_candidate import Head, OUTPUT


def main():
    report = json.loads((OUTPUT/"results.json").read_text())
    assert report["qualified"] and not report["final_test_opened_by_training"]
    checkpoint = OUTPUT/"selected.pt"
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest() == report["checkpoint_sha256"]
    saved = torch.load(checkpoint,map_location="cpu",weights_only=True)
    encoder = resnet18(weights=ResNet18_Weights.IMAGENET1K_V1); encoder.fc = nn.Identity(); encoder.eval()
    head = Head(len(saved["vocabulary"])+2,len(saved["answers"])); head.load_state_dict(saved["state_dict"]); head.eval()
    directory = Path("backend/models")
    torch.set_num_threads(2)
    for name, model, inputs, input_names in [
        ("vqa-encoder",encoder,(torch.zeros(1,3,224,224),),["image"]),
        ("vqa-head",head,(torch.zeros(1,512),torch.ones(1,32,dtype=torch.long)),["features","tokens"])]:
        torch.onnx.export(model,inputs,str(directory/f"{name}.onnx"),input_names=input_names,output_names=["output"],opset_version=17,dynamo=False)
    options = ort.SessionOptions(); options.intra_op_num_threads=2; options.inter_op_num_threads=1
    sessions = [ort.InferenceSession(str(directory/f"{name}.onnx"),sess_options=options,providers=["CPUExecutionProvider"]) for name in ("vqa-encoder","vqa-head")]
    rng = np.random.default_rng(20261116)
    x = rng.normal(size=(1,3,224,224)).astype("float32")
    tokens = rng.integers(0,len(saved["vocabulary"])+2,size=(1,32),dtype="int64")
    with torch.inference_mode():
        expected_features = encoder(torch.from_numpy(x)).numpy()
        expected_logits = head(torch.from_numpy(expected_features),torch.from_numpy(tokens)).numpy()
    features = sessions[0].run(None,{"image":x})[0]
    actual = sessions[1].run(None,{"features":features,"tokens":tokens})[0]
    np.testing.assert_allclose(features,expected_features,rtol=1e-4,atol=1e-4)
    np.testing.assert_allclose(actual,expected_logits,rtol=1e-4,atol=1e-4)
    metadata = {"checkpoint_sha256":report["checkpoint_sha256"],"vocabulary":saved["vocabulary"],"answers":saved["answers"],
                "encoder_sha256":hashlib.sha256((directory/"vqa-encoder.onnx").read_bytes()).hexdigest(),
                "head_sha256":hashlib.sha256((directory/"vqa-head.onnx").read_bytes()).hexdigest(),
                "validation_accuracy":report["validation_accuracy"],"per_type":report["per_type"],
                "preprocessing":"native RGB uint8 bilinear 224x224; /255; ImageNet mean/std; 32 lowercase regex word/number tokens; train vocabulary only",
                "source":"RSVQA-LR train/validation + torchvision ResNet18 IMAGENET1K_V1; final test not read by development/export"}
    path = directory/"vqa.json"; path.write_text(json.dumps(metadata,indent=2))
    print(json.dumps({"metadata_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"encoder_sha256":metadata["encoder_sha256"],"head_sha256":metadata["head_sha256"],"answers":metadata["answers"],"logit_error":float(np.max(np.abs(actual-expected_logits)))}))


if __name__ == "__main__":
    main()
