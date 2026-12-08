# Personal Agent | guarded dispatch candidate (offline)

This package hardens the Gemini v0.1 handoff before the new HARU server is
wired. It does not replace the preserved legacy `personal-agent/server.py`.
No action provider, model call, job enqueue, database write, or external
operation is included. Do not expose a direct model-output-to-handler path.

- The future server dispatch boundary calls `guarded_dispatch(raw, trusted,
  local_memo_read=...)`. This calls `parse_and_guard` then `route`; only a
  validated, grounded, calibrated, explicitly enabled local memo lookup may
  reach its allowlisted handler. Confirmation outcomes never dispatch.
- The server must build `TrustedContext` from its own evidence and explicit
  user policy. Never accept its values from the model or just copy user text.
  Missing or invalid confidence, or an unverified condition, abstains.
  There is no production threshold default. 0.55 is uncalibrated.
- Apply the split check with `python3 split_audit.py train.txt eval.txt
  --entities aliases.json`. Provide private/synthetic alias lists for
  `hospital`, `person`, `place` in the JSON; the tool prints no names or
  example text. Include all aliases relevant to both sets. Unlisted names
  are not masked. A nonempty split passes only with exactly zero matching
  normalized skeletons. Character 3-gram overlap is diagnostic, not a
  substitute for leakage review or a semantic independence guarantee.
- Verify with `python3 -B -m unittest -v test_guard_integration.py`.

The 139,136-parameter adapter bundle's aggregate 95/160 (59.375%) is a
forced A/B benchmark. The largest error category there is "smaller" (33/47
incorrect). It has no per-example raw action output or abstention score.
Do not synthesize these fields from aggregate counts or choose a patch
for `eval_errors.py` from that A/B report.
