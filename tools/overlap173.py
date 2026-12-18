#!/usr/bin/env python3
"""Longest common substring (in characters) between an instruction and (a) every Train statement and
(b) every Train rubric text (must_convey and critical_error items), as #73 reported for its strategy.
Whitespace is collapsed first; the case shared system prompt is reported separately, since group B's
AGENTS.md already contains it and an instruction may repeat it.

  overlap173.py <instruction file or -> [--top 3]
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib173 import load_cases, load_rubrics  # noqa: E402


def lcs(a, b):
    """Length and text of the longest common substring (dynamic programming, O(len a x len b))."""
    best, end = 0, 0
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, end = cur[j], i
        prev = cur
    return best, a[end - best:end]


def norm(s):
    return re.sub(r"\s+", " ", s).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("instruction")
    ap.add_argument("--top", type=int, default=3)
    a = ap.parse_args()
    ins = norm(sys.stdin.read() if a.instruction == "-" else Path(a.instruction).read_text())
    cases = load_cases("train")
    rub = load_rubrics(set(cases))
    system = norm(next(iter(cases.values()))["messages"][0]["content"])
    res = {"instruction_chars": len(ins), "vs_shared_system_prompt": lcs(ins, system)[0]}
    st = []
    for cid, c in cases.items():
        user = norm(c["messages"][1]["content"] + " " + " ".join(e["content"] for e in c.get("events_after_reply") or []))
        n, t = lcs(ins, user)
        st.append((n, cid, t))
    rb = []
    for cid, r in rub.items():
        for s in r["stages"]:
            for item in s["must_convey"] + s["critical_error"]:
                n, t = lcs(ins, norm(item))
                rb.append((n, cid, t))
    st.sort(reverse=True)
    rb.sort(reverse=True)
    res["vs_train_statements_max"] = st[0][0]
    res["vs_train_statements_top"] = [{"chars": n, "case": c, "text": t} for n, c, t in st[:a.top]]
    res["vs_train_rubrics_max"] = rb[0][0]
    res["vs_train_rubrics_top"] = [{"chars": n, "case": c, "text": t} for n, c, t in rb[:a.top]]
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
