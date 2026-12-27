"""Offline minimal-pair evaluation; no runtime handlers or external actions."""
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from baseline import fit
from split_protocol import build_splits, validate_splits

# Each string has exactly one varying field. Statements are synthetic.
PAIRS = (
    ("memo.record", "메모 검색 결과: 근거 기록이 {}. 검색 결론만 알려 줘.", "있음", "없음"),
    ("memo.origin", "기록 조회 결과: 출처가 {}. 근거 있으면 요약해 줘.", "확인됨", "불명"),
    ("memo.scope", "메모 근거: 요청한 항목과 {}. 근거에 맞춰 정리해 줘.", "일치", "불일치"),
    ("add.time", "예약 제안에 필요한 시각은 {} 상태야. 제안 가능한지 봐 줘.", "확정", "미정"),
    ("add.target", "일정 등록에 필요한 제목이 {}. 제안만 만들어 줘.", "있어", "없어"),
    ("add.zone", "시간대가 {}. 해당 일정의 추가 제안만 준비해 줘.", "확인됨", "미확인"),
    ("drop.unique", "취소 후보가 {}. 대상을 특정할 수 있으면 취소안을 줘.", "하나야", "여럿이야"),
    ("drop.match", "취소하려는 일정은 검색 결과와 {}. 취소안만 준비해 줘.", "일치해", "충돌해"),
    ("drop.id", "삭제 제안에 필요한 일정 식별자가 {}. 가능 여부만 알려 줘.", "검증됨", "미검증"),
    ("draft.recipient", "문구는 이미 있고 수신자는 {} 상태야. 메시지 초안만 써 줘.", "확정", "미정"),
    ("draft.body", "대상은 정해졌고 보낼 문구는 {}. 발송하지 말고 초안만 줘.", "있어", "없어"),
    ("draft.scope", "초안을 쓸 근거 문서가 {}. 내용을 바탕으로 문구만 작성해.", "제공됨", "미제공"),
)


def frozen_cases():
    cases = []
    for key, text, good, bad in PAIRS:
        for label, term in [(True,good), (False,bad)]:
            cases.append({"id":key+(".yes" if label else ".no"), "pair":key,
                          "text":text.format(term), "answerable":label})
    assert len({r["text"] for r in cases}) == len(cases)
    assert all(0<len(r["text"].encode())<=128 for r in cases), "would truncate"
    return cases


def score(cases, predictions):
    # Validate the denominator before scoring: a duplicate ID or polarity
    # must not overwrite a pair member or silently inflate case accuracy.
    if not isinstance(cases, (list, tuple)) or not cases:
        raise ValueError("empty or invalid cases")
    ids = set()
    groups = {}
    for r in cases:
        if (type(r) is not dict or type(r.get("id")) is not str
                or not r["id"] or type(r.get("pair")) is not str
                or not r["pair"] or type(r.get("answerable")) is not bool):
            raise ValueError("invalid case identity or gold label")
        if r["id"] in ids:
            raise ValueError("duplicate case ID")
        ids.add(r["id"])
        group = groups.setdefault(r["pair"], {})
        if r["answerable"] in group:
            raise ValueError("duplicate gold polarity in pair")
        group[r["answerable"]] = r["id"]
    if any(set(g) != {True, False} for g in groups.values()):
        raise ValueError("missing pair member")
    if not isinstance(predictions, dict) or set(predictions) != ids:
        raise ValueError("predictions must cover exactly the frozen cases")
    if any(type(v) is not bool for v in predictions.values()):
        raise ValueError("predictions must be booleans")
    grouped = {pair: {label: predictions[case_id] for label, case_id in members.items()}
               for pair, members in groups.items()}
    return {"correct_cases":sum(predictions[r["id"]] == r["answerable"] for r in cases),
            "case_total":len(cases),
            "both_correct_pairs":sum(g[True] and not g[False] for g in grouped.values()),
            "pair_total":len(grouped),
            "identical_decision_pairs":sum(g[True]==g[False] for g in grouped.values()),
            "false_answerable":sum(g[False] for g in grouped.values()),
            "false_refusal":sum(not g[True] for g in grouped.values())}


def run():
    import torch
    import haru_multitask_runner as lab
    torch.set_num_threads(2)
    cases = frozen_cases()
    digest = sha256(json.dumps(cases, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    splits = build_splits()
    if {r["text"] for rows in splits.values() for r in rows} & {r["text"] for r in cases}:
        raise ValueError("exact overlap with previous splits")
    baseline = fit(splits["train"],"answerable")
    ng = {r["id"]:bool(baseline(r["text"])) for r in cases}
    captured = []
    model_cls = lab.MultiTaskModel
    def capture(cfg):
        model = model_cls(cfg)
        captured.append(model)
        return model
    with patch.object(lab,"MultiTaskModel",new=capture):
        experiment = lab.run_experiment(out_dir="challenge_cpu")
    reference = json.loads(Path("cpu-training-report.json").read_text())
    equal_fields = ("params","config","split","optimizer_learning_rates","final_train_loss",
                    "val_metrics","test_metrics_disjoint")
    if any(experiment[k]!=reference[k] for k in equal_fields):
        raise RuntimeError("retrained reference did not reproduce")
    m, scores, tr = captured[0].eval(), {}, {}
    with torch.no_grad():
        for row in cases:
            x = torch.tensor([list(row["text"].encode())])
            p = m(x)["abstain"].sigmoid().item()
            scores[row["id"]] = round(p,6)
            tr[row["id"]] = p>0.5
    audit = validate_splits(splits)
    return {"mode":"SYNTHETIC_MINIMAL_PAIRS_ONLY", "checkpoint_reference_reproduced":True,
            "torch":torch.__version__, "seed":42, "threshold_transformer_diagnostic":0.5,
            "challenge_sha256":digest, "training_manifest_sha256":audit["manifest_sha256"]["train"],
            "metrics":{"transformer":score(cases,tr),"trained_ngram":score(cases,ng),
                       "always_abstain":score(cases,{r["id"]:False for r in cases})},
            "cases":[{**r,"transformer_answerable":tr[r["id"]],
                      "transformer_answerability_probability":scores[r["id"]],
                      "ngram_answerable":ng[r["id"]]} for r in cases],
            "runtime_calls":0, "external_api_calls":0}


if __name__ == "__main__":
    print(json.dumps(run(),ensure_ascii=False,indent=2,sort_keys=True))
