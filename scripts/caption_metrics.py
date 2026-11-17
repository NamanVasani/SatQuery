"""Standard local caption metrics with the published PTB tokenization pipeline."""
import json
import os
from pathlib import Path


def caption_metrics(references, predictions):
    from pycocoevalcap.tokenizer.ptbtokenizer import PTBTokenizer
    from pycocoevalcap.bleu.bleu import Bleu
    from pycocoevalcap.rouge.rouge import Rouge
    from pycocoevalcap.cider.cider import Cider
    from pycocoevalcap.meteor.meteor import Meteor
    directory=Path(__file__).resolve().parents[1]/"backend/validation/public-benchmarks/tools"
    java=json.loads((directory/"java.json").read_text())
    original_path=os.environ.get("PATH","")
    os.environ["PATH"]=str(directory/java["home"]/"bin")+os.pathsep+original_path
    meteor=None
    try:
        if set(references)!=set(predictions):raise ValueError("Caption prediction/reference identities differ")
        tokenizer=PTBTokenizer()
        refs=tokenizer.tokenize({key:[{"caption":text} for text in texts] for key,texts in references.items()})
        preds=tokenizer.tokenize({key:[{"caption":text}] for key,text in predictions.items()})
        scores={}
        meteor=Meteor()
        scorers=[("BLEU",Bleu(4)),("ROUGE_L",Rouge()),("CIDEr",Cider()),("METEOR",meteor)]
        for name,scorer in scorers:
            score,_=scorer.compute_score(refs,preds)
            if name=="BLEU":scores.update({f"BLEU_{i+1}":float(value) for i,value in enumerate(score)})
            else:scores[name]=float(score)
        return scores
    finally:
        if meteor is not None:
            meteor.meteor_p.stdin.close();meteor.meteor_p.kill();meteor.meteor_p.wait()
        os.environ["PATH"]=original_path
