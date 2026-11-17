import importlib.util
import sys
from pathlib import Path
import torch

SCRIPTS=Path(__file__).resolve().parents[2]/"scripts"
sys.path.insert(0,str(SCRIPTS))
spec=importlib.util.spec_from_file_location("caption_candidate",SCRIPTS/"train_vrs_caption.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_caption_model_conditions_on_image_and_ends_at_eos():
    torch.manual_seed(2)
    model=module.CaptionModel(8)
    features=torch.randn(2,512,requires_grad=True)
    tokens=torch.tensor([[2,4,5],[2,6,3]])
    logits=model(features,tokens)
    assert logits.shape==(2,3,8)
    logits.sum().backward()
    assert features.grad is not None and float(features.grad.abs().sum())>0
    assert module.decode([4,3,5],["pad","unk","bos","eos","forest","water"])=="forest"


def test_internal_validation_keeps_all_tiles_of_source_together():
    assert module.development_group("P1234_0000.png")==module.development_group("P1234_0009.png")
