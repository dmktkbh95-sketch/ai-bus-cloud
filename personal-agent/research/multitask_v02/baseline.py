"""Train a small, transparent comparator on the frozen synthetic train fold only."""
from collections import Counter
import json
import math
import re
import unicodedata

from split_protocol import bio_spans, build_splits, validate_splits


def grams(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"\d+", "#", text)
    text = "^" + " ".join(text.split()) + "$"
    return Counter(text[i:i+n] for n in (2, 3) for i in range(len(text)-n+1))


def fit(rows, key):
    counts, doc_counts, vocab = {}, Counter(), set()
    for r in rows:
        y = r[key]
        doc_counts[y] += 1
        g = grams(r["text"])
        vocab.update(g)
        counts.setdefault(y, Counter()).update(g)
    if not rows or not vocab:
        raise ValueError("empty training fold")
    totals = {y:sum(c.values()) for y,c in counts.items()}
    labels = sorted(counts)
    def predict(text):
        x = {g:n for g,n in grams(text).items() if g in vocab}
        def score(y):
            denominator = totals[y] + len(vocab)
            return math.log(doc_counts[y] / len(rows)) + sum(
                n * math.log((counts[y][g]+1) / denominator) for g,n in x.items())
        return max(labels, key=score)
    return predict


def evaluate(rows, intent_pred, answer_pred):
    mistakes = 0
    tallies = Counter()
    for r in rows:
        answer = answer_pred(r["text"])
        tallies["intent_correct"] += intent_pred(r["text"]) == r["intent_name"]
        tallies["answerable_correct"] += answer == r["answerable"]
        tallies["answerable_examples"] += r["answerable"]
        tallies["unanswerable_examples"] += not r["answerable"]
        mistakes += answer and not r["answerable"]
        tallies["all_O_correct_bytes"] += r["slots"].count(0)
        tallies["bytes"] += len(r["slots"])
        tallies["gold_slot_spans"] += len(bio_spans(r["slots"]))
    return {"rows":len(rows), "counts":dict(tallies), "false_answerable":mistakes,
            "intent_accuracy":tallies["intent_correct"]/len(rows),
            "answerability_accuracy":tallies["answerable_correct"]/len(rows),
            "all_O_slot_byte_accuracy":tallies["all_O_correct_bytes"]/tallies["bytes"],
            "all_O_slot_span_f1":0.0}


def report():
    splits = build_splits()
    audit = validate_splits(splits)
    train = splits["train"]
    majority_intent = sorted(Counter(r["intent_name"] for r in train).items(),
                             key=lambda kv:(-kv[1],kv[0]))[0][0]
    majority_answer = sum(r["answerable"] for r in train)*2 > len(train)
    intent = fit(train,"intent_name")
    answer = fit(train,"answerable")
    return {"mode":"SYNTHETIC_BASELINES_ONLY", "training_rows":len(train),
            "split_sha256":audit["manifest_sha256"], "tokenization":"char 2/3 grams, add-one",
            "majority_parameters":{"intent":majority_intent,"answerability":majority_answer},
            "evaluations":{fold:{"majority":evaluate(splits[fold],lambda _:majority_intent,lambda _:majority_answer),
                                 "trained_ngram":evaluate(splits[fold],intent,answer)}
                           for fold in ("val","test")},
            "transformer_status":"not_run", "external_calls":0}


if __name__ == "__main__":
    print(json.dumps(report(),ensure_ascii=False,indent=2,sort_keys=True))
