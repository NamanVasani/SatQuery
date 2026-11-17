from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from expand_landcover_training import scene_screening_eligible


def test_scene_screening_limit_is_inclusive_and_rejects_empty_or_over_cap():
    assert not scene_screening_eligible(0)
    assert scene_screening_eligible(1)
    assert scene_screening_eligible(100)
    assert not scene_screening_eligible(101)
