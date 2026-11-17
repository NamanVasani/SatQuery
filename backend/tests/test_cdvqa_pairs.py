import importlib.util
from pathlib import Path

import pytest

spec=importlib.util.spec_from_file_location("cdvqa_features",Path(__file__).resolve().parents[2]/"scripts/prepare_cdvqa_features.py")
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_pair_identity_rejects_ambiguous_or_missing_files():
    class Archive:
        def __init__(self,names):self.names=names
        def namelist(self):return self.names
    good=Archive(["dataset/im1/0001.png","dataset/im2/0001.png"])
    assert module.archive_pairs(good,["0001.png"])["0001.png"]==tuple(good.names)
    with pytest.raises(ValueError):
        module.archive_pairs(Archive(good.names+["other/im1/0001.png"]),["0001.png"])
    with pytest.raises(ValueError):
        module.archive_pairs(good,["missing.png"])
