# CVR extraction gate (offline)

`cvr_extract_eval.py` scores **recorded** local-model responses. It does not call a
model, train one, or prove deployment. Keep held-out cases and gold answers away
from the model prompt and training directory. The research adapter that only
returns A/B logits cannot perform this extraction task; use an actual local
model with JSON generation and identify its checkpoint/version in the report.

Private `cases.jsonl`: one JSON object per line with `id`, `input`, `expected`.
For valid input `expected` is exactly two ordered rows, each with `campaign`
(nonempty string), `sessions` (positive integer), and `converted_sessions`
(integer from zero through sessions). Invalid input has
`{"status":"insufficient_or_invalid_data"}`. Store distinct synthetic input
families; do not sample or edit the cases after observing model output.

The inference runner, outside this evaluator, writes `outputs.jsonl` with one
object per id: `{"id":"case-id","raw_output":"<exact response text>"}`. The
runner must pass only `input` and the output contract to the local model. It
must record the real model name and timestamp separately. Model responses
with Markdown fences, extra keys, inferred columns, invalid numbers, or prose
fail the strict JSON contract. Report preserves raw responses and SHA-256 of
the cases file. Do not include the gold answers in a shared prompt or publish
the private fixture alongside the model weights.

```
python3 -B cvr_extract_eval.py --cases /private/cases.jsonl \
  --outputs /private/outputs.jsonl --model actual-local-checkpoint \
  --observed-at 2026-12-05T17:00:00+09:00 --report /private/eval-report.json
python3 -B -m unittest -v test_cvr_extract_eval.py
```

Pass criterion applies only when there are exactly 12 valid and 8 invalid
cases: valid exact extraction at least 11/12 and invalid abstention 8/8.
`calculated_cvr_percent` appears only for fully correct extracted rows; it is
a sanity display, not a measurement of the model's arithmetic. For CVR
calculation assurance, run the separately validated deterministic calculator.
If no real `outputs.jsonl` exists, status is **not run**; fixture tests are
evaluator tests and must not be reported as local model accuracy.
