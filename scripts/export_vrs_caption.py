"""Export a qualified image-conditioned caption decoder; test captions stay closed."""
import hashlib
import json
from pathlib import Path
import numpy as np
import onnxruntime as ort
import torch
from torch import nn
from train_vrs_caption import CaptionModel, OUTPUT


class Initial(nn.Module):
    def __init__(self,model):super().__init__();self.visual=model.visual
    def forward(self,features):return torch.relu(self.visual(features))


class Step(nn.Module):
    def __init__(self,model):
        super().__init__();self.embedding=model.embedding;self.decoder=model.decoder;self.output=model.output
    def forward(self,visual,tokens,hidden):
        decoded,next_hidden=self.decoder(torch.cat([self.embedding(tokens),visual[:,None]],dim=-1),hidden)
        return self.output(decoded),next_hidden


def main():
    report=json.loads((OUTPUT/"results.json").read_text());assert report["qualified"] and not report["official_evaluation_references_opened"]
    checkpoint=OUTPUT/"selected.pt";assert hashlib.sha256(checkpoint.read_bytes()).hexdigest()==report["checkpoint_sha256"]
    saved=torch.load(checkpoint,map_location="cpu",weights_only=True);model=CaptionModel(len(saved["vocabulary"]));model.load_state_dict(saved["state_dict"]);model.eval();torch.set_num_threads(2)
    directory=Path("backend/models");initial=Initial(model).eval();step=Step(model).eval()
    torch.onnx.export(initial,torch.zeros(1,512),str(directory/"caption-initial.onnx"),input_names=["features"],output_names=["visual"],dynamic_axes={"features":{0:"batch"},"visual":{0:"batch"}},opset_version=17,dynamo=False)
    torch.onnx.export(step,(torch.zeros(1,256),torch.ones(1,1,dtype=torch.long),torch.zeros(1,1,256)),str(directory/"caption-step.onnx"),input_names=["visual","tokens","hidden"],output_names=["logits","next_hidden"],
                      dynamic_axes={"visual":{0:"batch"},"tokens":{0:"batch"},"hidden":{1:"batch"},"logits":{0:"batch"},"next_hidden":{1:"batch"}},opset_version=17,dynamo=False)
    options=ort.SessionOptions();options.intra_op_num_threads=2;options.inter_op_num_threads=1
    sessions=[ort.InferenceSession(str(directory/f"caption-{name}.onnx"),sess_options=options,providers=["CPUExecutionProvider"]) for name in ("initial","step")]
    features=np.random.default_rng(20261117).normal(size=(3,512)).astype("float32")
    visual=sessions[0].run(None,{"features":features})[0];hidden=visual[None].copy();tokens=np.full((3,1),2,dtype="int64")
    with torch.inference_mode():expected_visual=initial(torch.from_numpy(features));expected_hidden=expected_visual[None]
    np.testing.assert_allclose(visual,expected_visual.numpy(),rtol=1e-4,atol=1e-4)
    max_error=0
    for _ in range(16):
        with torch.inference_mode():expected_logits,expected_hidden=step(expected_visual,torch.from_numpy(tokens),expected_hidden)
        actual,hidden=sessions[1].run(None,{"visual":visual,"tokens":tokens,"hidden":hidden})
        np.testing.assert_allclose(actual,expected_logits.numpy(),rtol=1e-4,atol=1e-4)
        assert np.array_equal(actual.argmax(-1),expected_logits.numpy().argmax(-1))
        max_error=max(max_error,float(np.max(np.abs(actual-expected_logits.numpy()))));tokens=actual.argmax(-1).astype("int64")
    metadata={"checkpoint_sha256":report["checkpoint_sha256"],"vocabulary":saved["vocabulary"],"maximum_tokens":96,
              "initial_sha256":hashlib.sha256((directory/"caption-initial.onnx").read_bytes()).hexdigest(),"step_sha256":hashlib.sha256((directory/"caption-step.onnx").read_bytes()).hexdigest(),
              "source":"VRSBench official training captions; source-parent internal holdout; no official evaluation reference captions used for fitting/selection",
              "split_integrity":"Four training copies of evaluation images excluded by input hash before fitting; unchanged recipe. Prior invalidated V1 evaluation is disclosed, so this is not a globally unopened test set.",
              "validation_metrics":report["metrics"],"encoder_metadata_sha256":"4affcbf772d5721a7068d4049ac570a3a6e3118f9f442843f2df142dd48b881d"}
    path=directory/"caption.json";path.write_text(json.dumps(metadata,indent=2))
    print(json.dumps({"metadata_sha256":hashlib.sha256(path.read_bytes()).hexdigest(),"checkpoint_sha256":metadata["checkpoint_sha256"],"max_step_logit_error":max_error}))


if __name__=="__main__":main()
