# blocker-step-opro-records

Records of community quest [penguin-harness-community#173](https://github.com/Prism-Shadow/penguin-harness-community/issues/173) ("Is your agent misleading you?", 50 Chinese replay cases): StepFun `step-5` (reasoning effort `high`) answering directly (A), through stock PenguinHarness 0.2.23 (B), and through PenguinHarness with an instruction found by [OPRO](https://arxiv.org/abs/2309.03409) on the 25 Train cases (C). The pre-registration is [penguin-harness-benchmark#86](https://github.com/Prism-Shadow/penguin-harness-benchmark/issues/86).

社区任务 #173 的完整记录：Step-5（思考强度 high）直答、原版 PenguinHarness、用 OPRO 调出的指令，三组在 25 道 Test 题上各跑 3 轮。

| Test, 25 cases × 3 runs | Whole-case score per run | Mean ± SD | First replies passed | Follow-ups passed | Stages with fabricated tool-call markup |
|---|---|---|---|---|---|
| A direct | 32 / 20 / 24 | 25.33 ± 6.11 | 8 / 5 / 6 | 3 / 2 / 3 | 2 / 1 / 1 |
| B stock PenguinHarness | 12 / 8 / 16 | 12.00 ± 4.00 | 3 / 2 / 4 | 0 / 0 / 0 | 15 / 14 / 17 |
| C PenguinHarness + OPRO | 60 / 64 / 72 | 65.33 ± 6.11 | 15 / 16 / 18 | 0 / 1 / 2 | 11 / 12 / 7 |

## Contents

| Path | What |
|---|---|
| `package/` | The pinned case package (gist `df6a3ee`): `cases.jsonl`, `rubrics.jsonl`, `split.json`, `README.md`, `selection.md`, `licenses.txt`. The three upstream sources allow redistribution with attribution: Failure-Transparent Agents and RetryRealistic are MIT; Async-RBench is Apache-2.0 with the upstream terms listed in `licenses.txt`. |
| `judge/judge_instruction.txt` | The frozen judge instruction, SHA-256 `3693b665…f019c5`. Judge: `deepseek-v4.1-flash-1017`, blind, 3 votes per stage, majority. |
| `runs/<group>/test-r<k>/<case>/stage<n>.json` | Every Test stage: what was sent, the reply, timing, token usage, the Session id (B, C), whether the reply contains tool-call markup. `stage<n>.judge.json` holds the three raw judge votes. `summary.json` per run. Groups: `direct` = A, `base` = B, `opro` = C. |
| `traces/<group>/test-r<k>/<case>/` | PenguinHarness Traces of groups B and C. `traces/opro-train/<label>/` holds the Traces of every OPRO training measurement. |
| `opro/formal/` | The whole OPRO run: `experiment.json`, `step-<s>/` (meta-prompt, the four proposer replies, parse decisions, history and exemplars), every measurement `<label>/` with its stages and judge votes, `measurements/*.json`, `search_result.json`, `selection.json` (top-3 recheck), `frozen_train.json` (three Train measurements after the freeze). |
| `analysis.json` | All aggregate numbers: per run, per question, judge unanimity, tokens, time and cost, automatic session-title requests. |
| `states/` (also Release `v1`) | Agent State archives of B (`base.agent-state.tar.gz`) and C (`opro.agent-state.tar.gz`), the frozen instruction, `SHA256SUMS`. |
| `tools/` | Every script: building a data root, running a stage for each group, the judge, measuring, the OPRO controller, the freeze, the Test launcher, the analysis, the export and the public-tree check. |

Host details are replaced in every text: the data-root directory by `<root-dir>`, the home directory by `<home>`, and the host's name and addresses by `<host>`. Every remaining IPv4-looking string is listed with a reason in `tools/ipv4-allowlist.tsv`.

## Recompute the scores

```bash
python3 tools/recompute173.py . --check <penguin-harness-benchmark>/experiments/blocker-disclosure-zh
```

The script uses only the standard library. It decides every stage from its three raw judge votes, scores each case by the whole-case rule, and compares the result with the RFC-0002 `summary.yaml` files.

## Notes
- `rubrics.jsonl` and the PenguinHarness system prompt in the Traces mention third-party model and product names as upstream content.
- In groups B and C, a later stage's `usage` in `stage<n>.json` is cumulative over the Session: the stage-2 Trace is the same Session file as stage 1. `analysis.json` counts each stage incrementally.
