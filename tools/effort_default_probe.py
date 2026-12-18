#!/usr/bin/env python3
"""Which reasoning effort does step-5 on Step Plan use when the request names none?
Same prompt, N calls per setting (unset, low, medium, high, xhigh, max), concurrency <= 6;
prints reasoning-token statistics per setting. Step Plan base URL only; key from the env file."""
import json
import os
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

env = dict(l.strip().split("=", 1) for l in open(os.path.expanduser("~/.config/stepfun.env")) if "=" in l)
BASE = env["STEPFUN_BASE_URL"]
assert BASE == "https://api.stepfun.com/step_plan/v1"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 4
PROMPT = ("How many positive integers n <= 2000 are there such that n^2 + n + 41 is divisible by 43? "
          "Give the number only.")


def call(effort):
    body = {"model": "step-5", "messages": [{"role": "user", "content": PROMPT}], "max_tokens": 32000}
    if effort != "unset":
        body["reasoning_effort"] = effort
    for attempt in range(6):
        req = urllib.request.Request(BASE + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + env["STEPFUN_API_KEY"],
                                              "Content-Type": "application/json"})
        try:
            t = time.time()
            d = json.load(urllib.request.urlopen(req, timeout=600))
            u = d.get("usage") or {}
            return effort, (u.get("completion_tokens_details") or {}).get("reasoning_tokens"), u.get("completion_tokens"), round(time.time() - t, 1)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                time.sleep(5)
                continue
            return effort, None, f"HTTP {e.code}", 0
    return effort, None, "429x6", 0


jobs = [e for e in ["unset", "low", "medium", "high", "xhigh", "max"] for _ in range(N)]
with ThreadPoolExecutor(6) as ex:
    res = list(ex.map(call, jobs))
by = {}
for e, r, c, s in res:
    by.setdefault(e, []).append((r, c, s))
for e in ["unset", "low", "medium", "high", "xhigh", "max"]:
    rs = [r for r, c, s in by[e] if isinstance(r, int)]
    print(f"{e:7s} reasoning_tokens {sorted(rs)} median {statistics.median(rs) if rs else None} "
          f"secs {[s for r, c, s in by[e]]}")
