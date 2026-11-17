import pytest
from app.vqa_labels import answer_category


@pytest.mark.parametrize("answer,expected", [("0","0"),("1","between 0 and 10"),("10","between 0 and 10"),
    ("11","between 10 and 100"),("100","between 10 and 100"),("101","between 100 and 1000"),
    ("1000","between 100 and 1000"),("1001","more than 1000"),("yes","yes")])
def test_author_count_bin_boundaries(answer, expected):
    assert answer_category(answer) == expected
