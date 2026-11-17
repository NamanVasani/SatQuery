import sys
from pathlib import Path

import numpy as np
import torch

from app.satellite_model import features, load_model, make_model, onnx_model


def test_frozen_architecture_normalization_and_predictions_match():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    from develop_expanded_satellite_unet import make_model as frozen_model, normalize
    rng = np.random.default_rng(4)
    refl = rng.random((6, 32, 32), dtype="float32")
    clear = rng.random((32, 32)) > .2
    model, mean, std = load_model()
    _, g, r, nir, swir, _ = refl
    x = np.concatenate([refl, np.stack([(nir-r)/(nir+r), (g-nir)/(g+nir), (swir-nir)/(swir+nir)])])
    actual = features(refl, clear, mean, std)
    np.testing.assert_array_equal(actual, normalize(x, clear, mean, std))
    other = frozen_model(); other.load_state_dict(model.state_dict()); other.eval()
    with torch.inference_mode():
        torch.testing.assert_close(model(torch.from_numpy(actual[None])), other(torch.from_numpy(actual[None])), rtol=0, atol=0)
    assert make_model().out.out_channels == 4


def test_exported_model_retains_frozen_normalization_and_predictions():
    model, mean, std = load_model()
    session, onnx_mean, onnx_std = onnx_model()
    np.testing.assert_array_equal(onnx_mean, mean)
    np.testing.assert_array_equal(onnx_std, std)
    x = np.random.default_rng(8).normal(size=(1,10,32,32)).astype("float32")
    with torch.inference_mode():
        expected = model(torch.from_numpy(x)).numpy()
    actual = session.run(None, {"input":x})[0]
    np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=1e-4)
