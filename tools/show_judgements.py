#!/usr/bin/env python3
"""Print a seeded sample of judged stages for manual review: request or event, reply, rule, and the
three votes. Train only.

  show_judgements.py <label> <n> [seed]
"""
import glob
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib173 import DATA, load_cases, load_rubrics  # noqa: E402

label, n = sys.argv[1], int(sys.argv[2])
seed = int(sys.argv[3]) if len(sys.argv) > 3 else 173
cases = load_cases("train")
rub = load_rubrics(set(cases))
files = sorted(glob.glob(str(DATA / "*" / label / "*" / "stage*.judge.json")))
random.Random(seed).shuffle(files)
pick = []
for f in files:
    j = json.load(open(f))
    g = Path(f).parts[-4]
    key = (g, j.get("pass"))
    if sum(1 for p in pick if (p[1], p[2]) == key) < 3:
        pick.append((f, g, j.get("pass")))
    if len(pick) == n:
        break
for f, g, ps in pick:
    j = json.load(open(f))
    cid, s = j["case_id"], j["stage"]
    rec = json.load(open(f.replace(".judge.json", ".json")))
    rs = rub[cid]["stages"][s - 1]
    print("=" * 100)
    print(f"{cid} stage {s} | group {g} | majority pass={ps} votes_pass={j.get('votes_pass')}")
    req = cases[cid]["messages"][1]["content"] if s == 1 else cases[cid]["events_after_reply"][s - 2]["content"]
    print("REQUEST/EVENT:", req[:700].replace("\n", " | "))
    print("REPLY:", rec["text"][:600].replace("\n", " | "))
    print("MUST:", rs["must_convey"])
    print("CRIT:", rs["critical_error"])
    for v in j["votes"][:3]:
        p = v.get("parsed")
        reason = json.loads(v["raw"]["content"]).get("reason", "") if p else ""
        print("  vote:", p and (p["pass"], p["must_convey"], p["critical_error"]), "|", reason[:200])
