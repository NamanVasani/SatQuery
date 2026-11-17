"""Validate published split identities without reading final question/answer labels."""
import json
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]/"backend/validation/public-benchmarks/cdvqa"


def main():
    report={"splits":{},"temporal_images":"SECOND source per arXiv:2112.06343; archive/order must still be verified",
            "warnings":["Annotation res_x/res_y=.1524m conflicts with the source paper's 0.5–3m SECOND imagery; do not use it for area or georeferencing."]}
    identities={}
    for split in ("Train","Val","Test","Test2"):
        images=[row for row in json.loads((ROOT/f"{split}_images.json").read_text())["images"] if row["active"]]
        ids={row["id"] for row in images}; names={row["file_name"] for row in images}
        assert len(ids)==len(images),"Duplicate annotation record IDs"
        identities[split]=names
        report["splits"][split]={"pairs":len(names),"annotation_records":len(images),"record_alias_multiplicities":sorted(set(Counter(row["file_name"] for row in images).values())),"first_filename":images[0]["file_name"],"resolution_metadata":sorted({(row["res_x"],row["res_y"]) for row in images})}
        if split in ("Train","Val"):
            questions=[row for row in json.loads((ROOT/f"{split}_questions.json").read_text())["questions"] if row["active"]]
            answers={row["id"]:row for row in json.loads((ROOT/f"{split}_answers.json").read_text())["answers"] if row["active"]}
            assert all(q["img_id"] in ids and all(i in answers for i in q["answers_ids"]) for q in questions)
            report["splits"][split].update(questions=len(questions),types=dict(Counter(q["type"] for q in questions)))
    assert not identities["Train"] & (identities["Val"]|identities["Test"]|identities["Test2"]),"Training split leakage"
    assert not identities["Val"] & (identities["Test"]|identities["Test2"]),"Validation/test leakage"
    report["test_test2_shared_images"]=len(identities["Test"]&identities["Test2"])
    report["final_question_answer_labels_opened"]=False
    (ROOT/"inventory.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report))


if __name__=="__main__":
    main()
