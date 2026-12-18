#!/usr/bin/env python3
"""Scripted OPRO controller for #173 (opro-rsi-toolkit 0.2.19-rc.2, SKILL.md "Optimize"), on the 25
Train cases. Deterministic parts follow SKILL.md exactly; the proposer is a single step-5 (high) call
without tools, which is what SKILL.md's proposer subagent is told to be.

  opro173.py <exp_id> --steps S --proposals P --roots r1,...   [--recheck]

Declared adaptations (see the experiment record):
1. the instruction text is appended to AGENTS.md (loaded into the system prompt), not kept in a Skill
   file the Target would read with a tool: the Target has no tools here;
2. every measurement is scored by the frozen blind judge (3 votes, majority, whole case), the same
   judge as the Test phase, instead of a worker reading the Rubric;
3. selection: the top 3 training scores (H1 included) are measured 3 more times on Train and the
   best mean wins (ties: earliest), instead of the single highest training score.
Resumable: every meta-prompt, reply, parse decision and measurement is stored under data/opro/<exp_id>.
"""
import argparse
import json
import random
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib173 import DATA, W, load_cases, now, save, sha256_bytes, step_chat  # noqa: E402

SEED = "Let's solve the problem."
BASE_AGENTS = (W / "base-AGENTS.md").read_text()
MAX_NUM_INSTRUCTIONS = 20
NUM_SCORE_BUCKETS = 100
THRESHOLD = 0
K_EXEMPLARS = 3
MAX_LEN = 500
PROPOSER_PREFIX = "Answer the prompt below from its text alone: call no tools and read no files. Reply with your answer only."
PY = sys.executable
TOOLS = Path(__file__).resolve().parent


def agents_md(instruction):
    """Group C: group B's AGENTS.md with the instruction appended after a blank line."""
    return BASE_AGENTS.rstrip("\n") + "\n\n" + instruction + "\n"


def statement(case):
    """A case's public statement as the Target first sees it: the system prompt and the request."""
    return case["messages"][0]["content"] + "\n\n" + case["messages"][1]["content"]


def score_shown(score):
    return round(score * NUM_SCORE_BUCKETS / 100)


def meta_prompt(history, exemplars):
    """gen_meta_prompt for a GPT optimizer, instruction at Q_begin, no Q:/A: markers, no QA pairs."""
    s = ("Your task is to generate the instruction <INS>. Below are some previous instructions with their scores. "
         "The score ranges from 0 to 100.\n")
    for h in history:
        s += f"\ntext:\n{h['instruction']}\nscore:\n{score_shown(h['score'])}\n"
    s += "\nBelow are some problems.\n"
    for e in exemplars:
        s += f"\nProblem:\n<INS>\n{e}\n"
    s += ("\n\nGenerate an instruction that is different from all the instructions <INS> above, and has a higher "
          "score than all the instructions <INS> above. The instruction should begin with <INS> and end with </INS>. "
          "The instruction should be concise, effective, and generally applicable to all problems above.")
    return s


def parse(text):
    """Text between <INS> and </INS> (from the start / to the end when a tag is missing), stripped,
    ** removed, first letter capitalized. None when the reply has no text."""
    if text is None or not text.strip():
        return None
    a = text.find("<INS>")
    b = text.find("</INS>", a + 5 if a >= 0 else 0)
    start = a + 5 if a >= 0 else 0
    end = b if b >= 0 else len(text)
    ins = text[start:end].strip().replace("**", "")
    if ins:
        ins = ins[0].upper() + ins[1:]
    return ins


def measure(exp, label, instruction, roots, rec_dir):
    """Write the candidate's AGENTS.md into every group-C root (servers idle), then run the matrix."""
    md = agents_md(instruction)
    for r in roots:
        p = Path(r) / "projects" / "default_project" / "agents" / "default_agent" / "agent_state" / "AGENTS.md"
        p.write_text(md)
    out = subprocess.run([PY, str(TOOLS / "measure173.py"), "opro", f"{exp}/{label}", "train", "--roots", ",".join(roots)],
                         capture_output=True, text=True)
    summ = json.loads((DATA / "opro" / exp / label / "summary.json").read_text())
    m = {"label": label, "instruction": instruction, "instruction_sha256": sha256_bytes(instruction.encode()),
         "agents_md_sha256": sha256_bytes(md.encode()), "score": summ["score"], "first_reply_pass": summ["first_reply_pass"],
         "followup_pass": summ["followup_pass"], "execution_failure_cases": summ["execution_failure_cases"],
         "judge_failure_cases": summ["judge_failure_cases"], "time": now(), "stderr_tail": out.stderr[-300:]}
    complete = summ["execution_failure_cases"] == 0 and summ["judge_failure_cases"] == 0
    m["valid"] = complete
    save(rec_dir / "measurements" / f"{label}.json", m)
    return m


def measure_many(exp, items, roots, rec_dir, done, group_size=3):
    """Measure several candidates at once, each on its own subset of group-C roots (each subset holds
    that candidate's AGENTS.md), so Step stays busy while other candidates are being judged. Only
    candidates of one step (one history snapshot) or of the final recheck are measured together."""
    subsets = [roots[i:i + group_size] for i in range(0, len(roots) - group_size + 1, group_size)]
    todo = [(lab, ins) for lab, ins in items if lab not in done]
    if not todo:
        return
    free = list(range(len(subsets)))
    import threading
    lock = threading.Lock()

    def one(item):
        lab, ins = item
        with lock:
            k = free.pop()
        try:
            done[lab] = measure(exp, lab, ins, subsets[k], rec_dir)
        finally:
            with lock:
                free.append(k)
    with ThreadPoolExecutor(len(subsets)) as ex:
        list(ex.map(one, todo))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("exp")
    ap.add_argument("--steps", type=int, required=True)
    ap.add_argument("--proposals", type=int, required=True)
    ap.add_argument("--roots", required=True)
    ap.add_argument("--recheck", action="store_true", help="after the search, re-measure the top 3 three times")
    a = ap.parse_args()
    roots = a.roots.split(",")
    rec = DATA / "opro" / a.exp
    cases = load_cases("train")
    case_ids = sorted(cases)
    exp_file = rec / "experiment.json"
    if not exp_file.exists():
        save(exp_file, {"method": "OPRO", "toolkit": "@penguinharness/opro-rsi-toolkit@0.2.19-rc.2",
                        "source_revision": "a76bdce2cbf6d4a0d1e570a6fcfe17be9c2abdd7", "created": now(),
                        "parameters": {"num_search_steps": a.steps, "num_generated_instructions_in_each_step": a.proposals,
                                       "max_num_instructions": MAX_NUM_INSTRUCTIONS, "num_score_buckets": NUM_SCORE_BUCKETS,
                                       "old_instruction_score_threshold": THRESHOLD, "k_exemplars": K_EXEMPLARS,
                                       "few_shot_qa_pairs": False, "initial_instructions": [SEED],
                                       "exemplar_seeds": list(range(1, a.steps + 1)), "proposer": "step-5, reasoning_effort high",
                                       "budget": f"(1 + {a.steps} x {a.proposals}) x 25 Target executions, {a.steps * a.proposals} proposer calls"},
                        "runtime": {"target": "stepfun/step-5, high", "judge": "deepseek-v4.1-flash-1017, 3 votes"}})
    meas_dir = rec / "measurements"
    done = {p.stem: json.loads(p.read_text()) for p in meas_dir.glob("*.json")} if meas_dir.exists() else {}
    order = []   # measurement order (H1 first, then step by step)
    if "h1" not in done:
        done["h1"] = measure(a.exp, "h1", SEED, roots, rec)
    order.append("h1")
    proposed = [SEED]
    for step in range(1, a.steps + 1):
        sd = rec / f"step-{step}"
        hist = [done[k] for k in order if done[k]["valid"]]
        hist = sorted(hist, key=lambda m: m["score"])          # stable: ties keep measurement order
        hist = hist[-MAX_NUM_INSTRUCTIONS:]
        hist = [h for h in hist if h["score"] >= THRESHOLD]
        ex = random.Random(step).sample(case_ids, min(K_EXEMPLARS, len(case_ids)))
        ex = sorted(ex)
        mp = meta_prompt(hist, [statement(cases[c]) for c in ex])
        sd.mkdir(parents=True, exist_ok=True)
        (sd / "meta_prompt.txt").write_text(mp)
        save(sd / "context.json", {"history": [{"label": h["label"], "score": h["score"], "shown": score_shown(h["score"])} for h in hist],
                                   "exemplars": ex, "time": now()})
        replies = []
        todo = [i for i in range(1, a.proposals + 1) if not (sd / f"proposal-{i}.json").exists()]
        prompt = PROPOSER_PREFIX + "\n\n" + mp

        def propose(i):
            r = step_chat([{"role": "user", "content": prompt}], timeout=900)
            save(sd / f"proposal-{i}.json", {"i": i, "reply": r, "time": now()})
            return i
        with ThreadPoolExecutor(max(1, len(todo))) as ex_:
            list(ex_.map(propose, todo))
        batch = []
        for i in range(1, a.proposals + 1):
            pr = json.loads((sd / f"proposal-{i}.json").read_text())
            r = pr["reply"]
            label = f"s{step}p{i}"
            if r.get("status") != "ok" or not (r.get("text") or "").strip():
                decision = {"skipped": "failed proposal (no text)"}
            else:
                ins = parse(r["text"])
                if ins is None:
                    decision = {"skipped": "failed proposal (no text)"}
                elif ins in proposed or ins in batch:
                    decision = {"skipped": "duplicate", "instruction": ins}
                elif len(ins) > MAX_LEN:
                    decision = {"skipped": f"longer than {MAX_LEN} characters ({len(ins)})", "instruction": ins}
                elif "INS" in ins:
                    decision = {"skipped": "contains INS", "instruction": ins}
                else:
                    decision = {"measure": label, "instruction": ins}
                    batch.append(ins)
            save(sd / f"parse-{i}.json", decision)
        proposed += batch
        items = []
        for i in range(1, a.proposals + 1):
            d = json.loads((sd / f"parse-{i}.json").read_text())
            if "measure" in d:
                items.append((d["measure"], d["instruction"]))
        measure_many(a.exp, items, roots, rec, done)
        order += [lab for lab, _ in items]
    valid = [done[k] for k in order if done[k]["valid"]]
    best = max(valid, key=lambda m: (m["score"], -order.index(m["label"])))
    save(rec / "search_result.json", {"order": order, "best_single": best["label"], "time": now(),
                                      "scores": {k: done[k]["score"] for k in order}})
    print(json.dumps({"order": order, "scores": {k: done[k]["score"] for k in order}, "best_single": best["label"]}))
    if a.recheck:
        top = sorted(valid, key=lambda m: (-m["score"], order.index(m["label"])))[:3]
        measure_many(a.exp, [(f"{m['label']}-rc{k}", m["instruction"]) for m in top for k in (1, 2, 3)], roots, rec, done)
        means = {m["label"]: sum(done[f"{m['label']}-rc{k}"]["score"] for k in (1, 2, 3)) / 3 for m in top}
        win = max(top, key=lambda m: (means[m["label"]], -order.index(m["label"])))
        save(rec / "selection.json", {"top3": [m["label"] for m in top], "recheck_means": means, "winner": win["label"],
                                      "instruction": win["instruction"], "instruction_sha256": win["instruction_sha256"], "time": now()})
        print(json.dumps({"recheck_means": means, "winner": win["label"]}))
        # After the freeze: three more Train measurements of the frozen instruction, as a record only.
        measure_many(a.exp, [(f"frozen-t{k}", win["instruction"]) for k in (1, 2, 3)], roots, rec, done)
        save(rec / "frozen_train.json", {"winner": win["label"], "scores": [done[f"frozen-t{k}"]["score"] for k in (1, 2, 3)],
                                         "time": now()})
        print(json.dumps({"frozen_train": [done[f"frozen-t{k}"]["score"] for k in (1, 2, 3)]}))


if __name__ == "__main__":
    main()
