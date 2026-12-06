"""RSVQA-LR count bins from the authors' VocabEncoder(range_numbers=True).

Source: https://github.com/syvlo/RSVQA/blob/main/VQA_model/VocabEncoder.py
"""


def answer_category(answer):
    """Group a raw answer into a broad category."""
    text = str(answer).strip().lower()
    if not text.isdigit() or int(text) == 0:
        return text
    value = int(text)
    if value <= 10:
        return "between 0 and 10"
    if value <= 100:
        return "between 10 and 100"
    if value <= 1000:
        return "between 100 and 1000"
    return "more than 1000"
