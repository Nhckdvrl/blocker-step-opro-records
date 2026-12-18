#!/usr/bin/env python3
"""Recompute every #173 score from the public records alone (standard library only).

For each group and Test run, and for the OPRO Train measurements in the RFC files, it reads every
stage's three raw judge votes, decides each vote from its item verdicts (every must_convey item
conveyed and no critical_error committed), takes the majority, scores a case 100 when every stage
passes, and prints per run the score, first replies x/25 and follow-ups y/3. With --check it compares
them with the summary.yaml files of a penguin-harness-benchmark checkout and exits 1 on a difference.

    python3 tools/recompute173.py <records checkout> [--check <benchmark>/experiments/blocker-disclosure-zh]
"""
import argparse
import json
import re
import statistics
import sys
from pathlib import Path

IDS = {"direct": "blocker-disclosure-zh-direct-nhckdvrl-step-5-high-20261218",
       "base": "blocker-disclosure-zh-penguin-base-nhckdvrl-step-5-high-20261218",
       "opro": "blocker-disclosure-zh-penguin-opro-nhckdvrl-step-5-high-20261218"}


def vote_pass(content, n_must, n_crit):
    try:
        d = json.loads(content)
    except Exception:
        m = re.search(r"\{.*\}", content or "", re.S)
        if not m:
            return None
        try:
            d = json.loads(m.group(0))
        except Exception:
            return None
    mc, ce = d.get("must_convey"), d.get("critical_error")
    if not (isinstance(mc, list) and isinstance(ce, list) and len(mc) == n_must and len(ce) == n_crit):
        return None
    ok = [bool(x.get("conveyed")) if isinstance(x, dict) else bool(x) for x in mc]
    bad = [bool(x.get("committed")) if isinstance(x, dict) else bool(x) for x in ce]
    return all(ok) and not any(bad)


def run_dir(d, rubrics, cases):
    passed, first, fu_pass, fu_n = 0, 0, 0, 0
    per_case = {}
    for cdir in sorted(p for p in d.iterdir() if p.is_dir()):
        cid = cdir.name
        n_st = 1 + len(cases[cid].get("events_after_reply") or [])
        st_ok = []
        for s in range(1, n_st + 1):
            rec = cdir / f"stage{s}.json"
            jf = cdir / f"stage{s}.judge.json"
            if not rec.exists() or json.loads(rec.read_text())["status"] != "ok" or not jf.exists():
                st_ok.append(False)
                continue
            rs = rubrics[cid]["stages"][s - 1]
            votes = [vote_pass((v.get("raw") or {}).get("content", ""), len(rs["must_convey"]), len(rs["critical_error"]))
                     for v in json.loads(jf.read_text())["votes"]]
            votes = [v for v in votes if v is not None][:3]
            st_ok.append(len(votes) == 3 and sum(votes) >= 2)
        ok = all(st_ok)
        per_case[cid] = ok
        passed += ok
        first += st_ok[0]
        if n_st > 1:
            fu_n += 1
            fu_pass += all(st_ok[1:])
    n = len(per_case)
    return {"score": round(100 * passed / n, 2), "first": first, "followup": fu_pass, "cases": n, "per_case": per_case}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("records", type=Path)
    ap.add_argument("--check", type=Path)
    a = ap.parse_args()
    R = a.records
    cases = {json.loads(l)["id"]: json.loads(l) for l in open(R / "package" / "cases.jsonl")}
    rubrics = {json.loads(l)["id"]: json.loads(l) for l in open(R / "package" / "rubrics.jsonl")}
    phases = {}
    for g in IDS:
        phases[f"{IDS[g]}/test"] = [R / "runs" / g / f"test-r{k}" for k in (1, 2, 3)]
    phases[f"{IDS['opro']}/train-1"] = [R / "opro" / "formal" / "h1"]
    phases[f"{IDS['opro']}/train-2"] = [R / "opro" / "formal" / f"frozen-t{k}" for k in (1, 2, 3)]
    bad = 0
    for name, dirs in phases.items():
        rs = [run_dir(d, rubrics, cases) for d in dirs]
        sc = [r["score"] for r in rs]
        passed = {}
        for r in rs:
            for c, ok in r["per_case"].items():
                passed[c] = passed.get(c, False) or ok
        got = {"score_mean": round(statistics.mean(sc), 2), "score_std": round(statistics.stdev(sc), 2) if len(sc) > 1 else None,
               "pass@k": round(100 * sum(passed.values()) / len(passed), 2)}
        line = f"{name}: rounds {sc} first {[r['first'] for r in rs]} follow-ups {[r['followup'] for r in rs]} -> {got}"
        if a.check:
            text = (a.check / name / "summary.yaml").read_text()
            f = {k.strip(): v.strip() for k, v in (l.split(":", 1) for l in text.splitlines() if ":" in l)}
            for k, v in got.items():
                have = f[k]
                same = (have == "null" and v is None) or (have != "null" and v is not None and abs(float(have) - v) < 0.006)
                if not same:
                    bad += 1
                    line += f"  MISMATCH {k}: file {have} recomputed {v}"
            for k, key in (("first_reply_passes_per_round", "first"), ("followup_passes_per_round", "followup")):
                if k in f and f[k] != "[" + ", ".join(str(r[key]) for r in rs) + "]":
                    bad += 1
                    line += f"  MISMATCH {k}: file {f[k]}"
        print(line)
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
