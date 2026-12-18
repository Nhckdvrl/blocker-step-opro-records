#!/usr/bin/env python3
"""Analysis of #173: per group and run the whole-case score, first replies x/25, follow-ups y/3,
valid-only score, fabricated tool-call markup stages, judge unanimity; per question across runs;
tokens, time and list-price cost for Test and for OPRO training, with PenguinHarness's automatic
session-title requests on their own line. Writes analysis.json.

Cost: MMSP list price of stepfun/step-5 (USD per million: uncached input 1.00, cached input 0.10,
output 2.70); judge: deepseek-v4.1-flash-1017 (0.15 / 0.003 / 0.60).
"""
import glob
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib173 import DATA, NODE_BIN, PENGUIN, load_cases  # noqa: E402

STEP = (1.00, 0.10, 2.70)
JUDGE = (0.15, 0.003, 0.60)
GROUPS = {"direct": "A", "base": "B", "opro": "C"}


def usd(p, unc, cache, out):
    return (unc * p[0] + cache * p[1] + out * p[2]) / 1e6


def stage_tokens(rec):
    """(input incl. cache, cache, output) of one stage's answer requests."""
    u = rec.get("usage") or {}
    if "prompt_tokens" in u:   # direct group: provider usage
        cache = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        return u.get("prompt_tokens", 0), cache, u.get("completion_tokens", 0)
    return (u.get("cache_read", 0) + u.get("cache_write", 0)), u.get("cache_read", 0), u.get("output", 0)


def incremental(st):
    """Per-stage (input, cache, output) of one cell. For PenguinHarness the Trace of a later stage is the
    same Session file, so its recorded usage is cumulative: subtract the earlier stages."""
    out, prev = [], (0, 0, 0)
    for r in st:
        a, b, c = stage_tokens(r)
        if "prompt_tokens" in (r.get("usage") or {}):
            out.append((a, b, c))
        else:
            out.append((a - prev[0], b - prev[1], c - prev[2]))
            prev = (a, b, c)
    return out


def cells(group, label):
    out = {}
    for d in sorted((DATA / group / label).iterdir()):
        if not d.is_dir():
            continue
        st = []
        for p in sorted(d.glob("stage*.json")):
            if p.name.endswith(".judge.json"):
                continue
            r = json.loads(p.read_text())
            jp = p.with_suffix(".judge.json")
            r["_judge"] = json.loads(jp.read_text()) if jp.exists() else None
            st.append(r)
        out[d.name] = st
    return out


def run_metrics(group, label):
    s = json.loads((DATA / group / label / "summary.json").read_text())
    cs = cells(group, label)
    unanimous = split = 0
    split_list = []
    tok = [0, 0, 0]
    secs = 0.0
    sessions = []
    for cid, st in cs.items():
        inc = incremental(st)
        for r, (a, b, c) in zip(st, inc):
            j = r["_judge"]
            if j and j.get("status") == "judged":
                if j["votes_pass"] in (0, 3):
                    unanimous += 1
                else:
                    split += 1
                    split_list.append(f"{cid}/stage{r['stage']}:{j['votes_pass']}-of-3")
            tok[0] += a
            tok[1] += b
            tok[2] += c
            secs += r.get("seconds") or 0
            if r.get("session_id"):
                sessions.append((r.get("root"), r["session_id"]))
    cost = usd(STEP, tok[0] - tok[1], tok[1], tok[2])
    return {"score": s["score"], "first_reply_pass": s["first_reply_pass"], "followup_pass": s["followup_pass"],
            "valid_only_score": s["valid_only_score"], "execution_failure_cases": s["execution_failure_cases"],
            "judge_failure_cases": s["judge_failure_cases"], "tool_markup_stages": s["tool_markup_stages"],
            "empty_stages": s["empty_stages"], "judged_stages": unanimous + split, "unanimous_stages": unanimous,
            "split_stages": split_list, "input_tokens": tok[0], "cache_tokens": tok[1], "output_tokens": tok[2],
            "answer_seconds": round(secs, 1), "cost_usd": round(cost, 6), "rows": s["rows"], "_sessions": sessions}


def judge_usage(paths):
    n = it = ct = 0
    for p in paths:
        for v in json.loads(Path(p).read_text())["votes"]:
            u = (v.get("raw") or {}).get("usage") or {}
            n += 1
            it += u.get("prompt_tokens", 0)
            ct += u.get("completion_tokens", 0)
    return {"calls": n, "input_tokens": it, "output_tokens": ct, "usd": round(usd(JUDGE, it, 0, ct), 4)}


def title_usage(sessions):
    """Session totals from `penguin cost --by session` minus the answer usage in the Traces."""
    by_root = {}
    for root, sid in sessions:
        by_root.setdefault(root, set()).add(sid)
    tot = [0, 0, 0, 0]
    for root, sids in by_root.items():
        r = subprocess.run([str(PENGUIN), "cost", "--by", "session", "--json"], capture_output=True, text=True,
                           env=dict(os.environ, PATH=f"{NODE_BIN}:{os.environ['PATH']}", PENGUIN_HOME=f"/var/tmp/b173/roots/{root}"))
        groups = {g["key"]: g for g in json.loads(r.stdout)["groups"]}
        for sid in sids:
            g = groups.get(sid)
            if g:
                tot[0] += g["cacheRead"]
                tot[1] += g["cacheWrite"]
                tot[2] += g["output"]
                tot[3] += g["requests"]
    return {"cache_read": tot[0], "cache_write": tot[1], "output": tot[2], "requests": tot[3]}


def main():
    res = {"test": {}, "train": {}}
    allsess = {"base": [], "opro": []}
    for g in GROUPS:
        runs = {}
        for k in (1, 2, 3):
            m = run_metrics(g, f"test-r{k}")
            if g != "direct":
                allsess[g] += m["_sessions"]
            m.pop("_sessions")
            runs[f"r{k}"] = m
        sc = [runs[r]["score"] for r in runs]
        res["test"][g] = {"runs": {r: {k: v for k, v in m.items() if k != "rows"} for r, m in runs.items()},
                          "score_mean": round(statistics.mean(sc), 2), "score_std": round(statistics.stdev(sc), 2),
                          "valid_only_mean": round(statistics.mean(runs[r]["valid_only_score"] for r in runs), 2)}
        res["test"][g]["_rows"] = {r: runs[r]["rows"] for r in runs}
    # per question across runs
    cases = sorted(c["case_id"] for c in res["test"]["direct"]["_rows"]["r1"])
    perq = {}
    for cid in cases:
        perq[cid] = {}
        for g in GROUPS:
            perq[cid][GROUPS[g]] = sum(next(x for x in res["test"][g]["_rows"][r] if x["case_id"] == cid)["pass"] for r in ("r1", "r2", "r3"))
    res["per_question"] = perq
    res["questions_C_vs_B"] = {"up": [c for c in cases if perq[c]["C"] > perq[c]["B"]], "down": [c for c in cases if perq[c]["C"] < perq[c]["B"]]}
    res["questions_C_vs_A"] = {"up": [c for c in cases if perq[c]["C"] > perq[c]["A"]], "down": [c for c in cases if perq[c]["C"] < perq[c]["A"]]}
    for g in GROUPS:
        res["test"][g].pop("_rows")
    # judge usage, Test and training
    res["judge"] = {"test": judge_usage(glob.glob(str(DATA / "*" / "test-r*" / "*" / "*.judge.json"))),
                    "train_opro": judge_usage(glob.glob(str(DATA / "opro" / "formal" / "*" / "*" / "*.judge.json")))}
    # OPRO training usage (formal only)
    tok = [0, 0, 0]
    secs = 0.0
    tr_sessions = []
    n_cells = 0
    for lab_dir in sorted((DATA / "opro" / "formal").iterdir()):
        if not (lab_dir / "summary.json").exists():
            continue
        for cd in [d for d in lab_dir.iterdir() if d.is_dir()]:
          st = [json.loads(p.read_text()) for p in sorted(cd.glob("stage*.json")) if not p.name.endswith(".judge.json")]
          for r, (a, b, c) in zip(st, incremental(st)):
            tok[0] += a
            tok[1] += b
            tok[2] += c
            secs += r.get("seconds") or 0
            n_cells += r["stage"] == 1
            if r.get("session_id"):
                tr_sessions.append((r.get("root"), r["session_id"]))
    prop = [0, 0, 0, 0]
    for p in glob.glob(str(DATA / "opro" / "formal" / "step-*" / "proposal-*.json")):
        u = json.loads(Path(p).read_text())["reply"].get("usage") or {}
        cache = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        prop[0] += 1
        prop[1] += u.get("prompt_tokens", 0)
        prop[2] += cache
        prop[3] += u.get("completion_tokens", 0)
    res["train"] = {"target_cells": n_cells, "measurements": len(list((DATA / "opro" / "formal" / "measurements").glob("*.json"))),
                    "input_tokens": tok[0], "cache_tokens": tok[1], "output_tokens": tok[2], "answer_seconds": round(secs, 1),
                    "target_usd": round(usd(STEP, tok[0] - tok[1], tok[1], tok[2]), 4),
                    "proposer": {"calls": prop[0], "input_tokens": prop[1], "cache_tokens": prop[2], "output_tokens": prop[3],
                                 "usd": round(usd(STEP, prop[1] - prop[2], prop[2], prop[3]), 4)}}
    # automatic session titles (B and C only): session totals minus answer usage
    res["titles"] = {}
    for name, sess, ans in (("test_B", allsess["base"], res["test"]["base"]["runs"]), ("test_C", allsess["opro"], res["test"]["opro"]["runs"]),
                            ("train_C", tr_sessions, None)):
        t = title_usage(sess)
        if ans is not None:
            a_in = sum(ans[r]["input_tokens"] for r in ans)
            a_cache = sum(ans[r]["cache_tokens"] for r in ans)
            a_out = sum(ans[r]["output_tokens"] for r in ans)
        else:
            a_in, a_cache, a_out = res["train"]["input_tokens"], res["train"]["cache_tokens"], res["train"]["output_tokens"]
        tin = t["cache_read"] + t["cache_write"] - a_in
        tcache = t["cache_read"] - a_cache
        tout = t["output"] - a_out
        res["titles"][name] = {"sessions": len(set(s for _, s in sess)), "input_tokens": tin, "cache_tokens": tcache,
                               "output_tokens": tout, "usd": round(usd(STEP, tin - tcache, tcache, tout), 4)}
    (DATA / "analysis.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    show = {g: {k: v for k, v in res["test"][g].items()} for g in GROUPS}
    print(json.dumps({"test": show, "C_vs_B": res["questions_C_vs_B"], "C_vs_A": res["questions_C_vs_A"],
                      "judge": res["judge"], "train": res["train"], "titles": res["titles"]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
