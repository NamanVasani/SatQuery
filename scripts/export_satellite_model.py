"""Export frozen weights, verify numerical parity; never reads any label sets."""
import hashlib
import json
import sys
from pathlib import Path

import numpy as np
import onnxruntime as ort
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.satellite_model import load_model, SHA256


def main():
    model, mean, std = load_model()
    path = ROOT / "backend/models/satellite-unet.onnx"
    torch.onnx.export(model, torch.zeros(1, 10, 32, 32), str(path), input_names=["input"], output_names=["logits"],
                      dynamic_axes={"input":{2:"height",3:"width"},"logits":{2:"height",3:"width"}}, opset_version=17, dynamo=False)
    options = ort.SessionOptions(); options.intra_op_num_threads = 2; options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    rng = np.random.default_rng(20261116)
    checks = []
    for size in (32, 256, 512):
        x = rng.normal(size=(1,10,size,size)).astype("float32")
        with torch.inference_mode():
            expected = model(torch.from_numpy(x)).numpy()
        actual = session.run(None, {"input":x})[0]
        np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=1e-4)
        agreement = float((actual.argmax(1)==expected.argmax(1)).mean())
        assert agreement > .9999
        checks.append({"size":size, "max_absolute_logit_error":float(np.max(np.abs(actual-expected))), "argmax_agreement":agreement})
    manifest = {"checkpoint_sha256":SHA256, "onnx_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),
                "mean":mean.tolist(), "std":std.tolist(), "checks":checks, "scope":"Seeded numerical parity only; no labels or test-set tuning"}
    path.with_suffix(".json").write_text(json.dumps(manifest, indent=2))
    print(json.dumps(manifest))


if __name__ == "__main__":
    main()
