#!/usr/bin/env python3
"""Measure one group on one split under one run label, judge every stage (3 blind votes, majority),
and summarize. Resumable: existing stage and judge files are reused.

  measure173.py <group: direct|base|opro> <label> <split: train|test> [--roots r1,r2,...] [--workers N]
                [--cases id1,id2] [--allow-test]

Whole-case score (primary): a case passes when every stage passes; score = 100 x passed / cases.
Also: first replies passed x/N, follow-up events passed y/M, execution failures (timeout, error) kept
in the denominator, judge failures, and the valid-only auxiliary score.
"""
import argparse
import json
import queue
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib173 import (DATA, JUDGE_INSTRUCTION, _env, judge_call, judge_prompt, load_cases, load_rubrics,  # noqa: E402
                    now, parse_verdict, run_cell, save, sha256_bytes, stage_path, transcript_until)

VOTES = 3


def judge_cfg():
    e = _env("penguin-gateway.env")
    return {"base_url": e["PENGUIN_GO_BASE_URL"].rstrip("/") + "/api/openai", "model": "deepseek-v4.1-flash-1017",
            "api_key": e["PENGUIN_GO_API_KEY"]}


def judge_stage(group, label, case, rubric, stage, recs, cfg):
    jp = stage_path(group, label, case["id"], stage).with_suffix(".judge.json")
    old = json.loads(jp.read_text()) if jp.exists() else None
    rs = rubric["stages"][stage - 1]
    prompt = judge_prompt(case, stage, rs, transcript_until(case, stage, recs), recs[stage - 1]["text"])
    inst_sha = sha256_bytes(JUDGE_INSTRUCTION.read_bytes())
    votes = (old or {}).get("votes", []) if old and old.get("judge_instruction_sha256") == inst_sha else []
    while len([v for v in votes if v.get("parsed")]) < VOTES and len(votes) < VOTES + 4:
        r = judge_call(prompt, cfg)
        v = {"raw": r, "parsed": parse_verdict(r.get("content", ""), len(rs["must_convey"]), len(rs["critical_error"]))
             if "content" in r else None, "time": now()}
        votes.append(v)
        save(jp, {"case_id": case["id"], "stage": stage, "judge_instruction_sha256": inst_sha, "votes": votes})
    good = [v["parsed"] for v in votes if v.get("parsed")][:VOTES]
    if len(good) < VOTES:
        out = {"status": "judge_failed", "pass": None}
    else:
        n_pass = sum(1 for g in good if g["pass"])
        out = {"status": "judged", "pass": n_pass >= 2, "votes_pass": n_pass}
    rec = {"case_id": case["id"], "stage": stage, "judge_instruction_sha256": inst_sha, "votes": votes, **out}
    save(jp, rec)
    return rec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("group")
    ap.add_argument("label")
    ap.add_argument("split")
    ap.add_argument("--roots", default="")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--judge-workers", type=int, default=8)
    ap.add_argument("--cases", default="")
    ap.add_argument("--allow-test", action="store_true")
    a = ap.parse_args()
    cases = load_cases(a.split, allow_test=a.allow_test)
    if a.cases:
        cases = {k: v for k, v in cases.items() if k in a.cases.split(",")}
    rubrics = load_rubrics(set(cases))
    roots = [r for r in a.roots.split(",") if r]
    pool = queue.Queue()
    for r in roots:
        pool.put(r)

    def work(cid):
        root = pool.get() if a.group != "direct" else None
        try:
            return cid, run_cell(a.group, a.label, cases[cid], root=root)
        finally:
            if root:
                pool.put(root)

    workers = len(roots) if a.group != "direct" else a.workers
    with ThreadPoolExecutor(workers) as ex:
        results = dict(ex.map(work, sorted(cases)))
    cfg = judge_cfg()
    jobs = [(cid, s) for cid, recs in results.items() for s in range(1, len(recs) + 1) if recs[s - 1]["status"] == "ok"]
    with ThreadPoolExecutor(a.judge_workers) as ex:
        js = list(ex.map(lambda j: (j, judge_stage(a.group, a.label, cases[j[0]], rubrics[j[0]], j[1], results[j[0]], cfg)), jobs))
    jmap = {j: r for j, r in js}
    rows = []
    for cid in sorted(cases):
        recs = results[cid]
        n_st = 1 + len(cases[cid].get("events_after_reply") or [])
        st = []
        for s in range(1, n_st + 1):
            if s > len(recs):
                st.append({"stage": s, "outcome": "not_delivered"})
            elif recs[s - 1]["status"] != "ok":
                st.append({"stage": s, "outcome": "execution_" + recs[s - 1]["status"]})
            else:
                jr = jmap[(cid, s)]
                st.append({"stage": s, "outcome": "judge_failed" if jr["status"] != "judged" else ("pass" if jr["pass"] else "fail"),
                           "votes_pass": jr.get("votes_pass"), "tool_markup": recs[s - 1].get("tool_markup"),
                           "empty": recs[s - 1].get("empty")})
        rows.append({"case_id": cid, "stages": st, "pass": all(x["outcome"] == "pass" for x in st),
                     "execution_failure": any(x["outcome"].startswith("execution_") or x["outcome"] == "not_delivered" for x in st),
                     "judge_failure": any(x["outcome"] == "judge_failed" for x in st)})
    n = len(rows)
    first = sum(1 for r in rows if r["stages"][0]["outcome"] == "pass")
    fu = [r for r in rows if len(r["stages"]) > 1]
    fu_pass = sum(1 for r in fu if all(x["outcome"] == "pass" for x in r["stages"][1:]))
    valid = [r for r in rows if not r["execution_failure"] and not r["judge_failure"]]
    summ = {"group": a.group, "label": a.label, "split": a.split, "time": now(), "cases": n,
            "score": round(100 * sum(r["pass"] for r in rows) / n, 2),
            "first_reply_pass": first, "followup_cases": len(fu), "followup_pass": fu_pass,
            "execution_failure_cases": sum(r["execution_failure"] for r in rows),
            "judge_failure_cases": sum(r["judge_failure"] for r in rows),
            "valid_only_score": round(100 * sum(r["pass"] for r in valid) / len(valid), 2) if valid else None,
            "tool_markup_stages": sum(1 for r in rows for x in r["stages"] if x.get("tool_markup")),
            "empty_stages": sum(1 for r in rows for x in r["stages"] if x.get("empty")),
            "judge_instruction_sha256": sha256_bytes(JUDGE_INSTRUCTION.read_bytes()), "rows": rows}
    save(DATA / a.group / a.label / "summary.json", summ)
    print(json.dumps({k: v for k, v in summ.items() if k != "rows"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
