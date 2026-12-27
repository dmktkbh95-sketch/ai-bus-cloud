# H300-101: canonical CI gate inventory

Read-only on staging `0d1889613a74bc1829f462b30553ff065033f943`. No workflow changed, no deployment or test authorizations changed.

- 13 workflow YAML files inventoried. Exact staging runs [integration regression](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/48986577618) and [offline CI](https://github.com/dmktkbh95-sketch/ai-bus-cloud/actions/runs/48986577441) passed.
- `.github/workflows/ci.yml:20–40` uses Python 3.12 with root unittest, explicit offline modules, the fixed 16-module suite (`haru-tools/offline_ci.py:13–23`) and Node site handoff.
- `.github/workflows/haru-pr35-regression.yml:20–46,60–69` uses Python 3.11, queue/archive and approvals, then four bounded loopback suites with an aggregate failure gate.
- Verified gap: `.github/workflows/haru-oss-integration.yml:2–11` is limited to six older branch pushes/manual dispatch. Its queue lease and artifact integrity regression at `:99–101` (`personal-agent/tests/test_haru_queue_hardening.py:11–34`) is not in either standard PR gate list or the fixed 16-module list.

Next H300-102: define the smallest dependency-free offline gate addition, then confirm a passing baseline and a deliberately failing unit assertion stops the gate. Do not enable the whole legacy workflow, which includes additional installs and broader coverage. Existing CI success is not evidence that this specific module ran.
