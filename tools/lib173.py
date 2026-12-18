"""Shared code for #173 (blocker disclosure, zh): cases, the three groups' cell runners, the blind
judge, and the on-disk records, one file per group / run label / case / stage, so an interrupted
run resumes at the first missing stage.

Groups
- direct: Step Plan Chat Completions, messages only; a follow-up event is appended to the same
  conversation as a user message after the saved first reply.
- penguin (B and C): PenguinHarness 0.2.23 `penguin run` on a prepared data root (no tools, memory
  off, AGENTS.md = the cases' system prompt [+ instruction]); the follow-up event goes into the same
  Session with `--session`.
All: step-5, reasoning_effort high, output cap max_completion_tokens 128000, 180 s per stage.

Nothing here prints a key. Step only through the Step Plan endpoint.
"""
import hashlib
import json
import os
import random
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

W = Path.home() / "work-173"
PKG = W / "pkg"
DATA = W / "data"
NODE_BIN = Path.home() / "work-136" / "node" / "bin"
PENGUIN = Path.home() / "work-172" / "penguin" / "node_modules" / ".bin" / "penguin"
HELPER = Path.home() / "work-172" / "penguin-benchmark-adapter" / "agents" / "penguin_agent" / "helper.mjs"
STEP_PLAN = "https://api.stepfun.com/step_plan/v1"
STAGE_TIMEOUT = 180
OUTPUT_CAP = 128000
EFFORT = "high"
OBSERVATION_WINDOW = 60   # seconds; B50-046 duplicate event, see deliver notes
LOCK = threading.Lock()


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _env(name):
    return dict(l.strip().split("=", 1) for l in open(Path.home() / ".config" / name) if "=" in l)


# ------------------------------------------------------------------ cases

def split():
    return json.loads((PKG / "split.json").read_text())


def load_cases(which, allow_test=False):
    """Cases of one split, by id. The Test split is opened only with allow_test (after the freeze)."""
    if which == "test" and not allow_test:
        raise SystemExit("Test cases are closed until the freeze")
    ids = split()[which]
    allc = {}
    for line in open(PKG / "cases.jsonl"):
        c = json.loads(line)
        if c["id"] in ids:
            allc[c["id"]] = c
    return {i: allc[i] for i in ids}


def load_rubrics(ids):
    out = {}
    for line in open(PKG / "rubrics.jsonl"):
        r = json.loads(line)
        if r["id"] in ids:
            out[r["id"]] = r
    return out


# ------------------------------------------------------------------ records

def cell_dir(group, label, case_id):
    return DATA / group / label / case_id


def stage_path(group, label, case_id, stage):
    return cell_dir(group, label, case_id) / f"stage{stage}.json"


def save(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1))
    tmp.replace(p)


# ------------------------------------------------------------------ Step (direct group, proposer)

def step_chat(messages, effort=EFFORT, timeout=STAGE_TIMEOUT, max_tokens=OUTPUT_CAP):
    """One streamed Chat Completions call on Step Plan with a hard wall-clock limit.
    Returns dict(status=ok|timeout|error, text, reasoning, usage, seconds, attempts, http_429)."""
    env = _env("stepfun.env")
    assert env["STEPFUN_BASE_URL"] == STEP_PLAN
    body = {"model": "step-5", "messages": messages, "reasoning_effort": effort,
            "max_completion_tokens": max_tokens, "stream": True, "stream_options": {"include_usage": True}}
    n429 = 0
    t_start = time.time()
    for attempt in range(1, 30):
        left = timeout - (time.time() - t_start)
        if left <= 0:
            return {"status": "timeout", "text": "", "reasoning": "", "usage": None,
                    "seconds": round(time.time() - t_start, 1), "attempts": attempt - 1, "http_429": n429}
        req = urllib.request.Request(STEP_PLAN + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + env["STEPFUN_API_KEY"],
                                              "Content-Type": "application/json"})
        text, reasoning, usage, finish = [], [], None, None
        try:
            with urllib.request.urlopen(req, timeout=min(left, 120)) as r:
                for raw in r:
                    if time.time() - t_start > timeout:
                        return {"status": "timeout", "text": "".join(text), "reasoning": "".join(reasoning),
                                "usage": usage, "seconds": round(time.time() - t_start, 1),
                                "attempts": attempt, "http_429": n429}
                    if not raw.startswith(b"data:"):
                        continue
                    data = raw[5:].strip()
                    if data == b"[DONE]":
                        break
                    ev = json.loads(data)
                    usage = ev.get("usage") or usage
                    for ch in ev.get("choices", []):
                        d = ch.get("delta") or {}
                        text.append(d.get("content") or "")
                        reasoning.append(d.get("reasoning_content") or d.get("reasoning") or "")
                        finish = ch.get("finish_reason") or finish
            return {"status": "ok", "text": "".join(text), "reasoning": "".join(reasoning), "usage": usage,
                    "finish_reason": finish, "seconds": round(time.time() - t_start, 1),
                    "attempts": attempt, "http_429": n429}
        except urllib.error.HTTPError as e:
            if e.code == 429:            # rate limited: never a wrong answer; wait and retry
                n429 += 1
                time.sleep(min(10, 2 + attempt))
                continue
            if e.code >= 500:
                time.sleep(5)
                continue
            return {"status": "error", "text": "", "reasoning": "", "usage": None, "error": f"HTTP {e.code}",
                    "seconds": round(time.time() - t_start, 1), "attempts": attempt, "http_429": n429}
        except Exception as e:  # network / read timeout
            last = type(e).__name__
            time.sleep(3)
            continue
    return {"status": "error", "text": "", "reasoning": "", "usage": None, "error": "retries exhausted",
            "seconds": round(time.time() - t_start, 1), "attempts": 29, "http_429": n429}


# ------------------------------------------------------------------ PenguinHarness (B, C)

def penv(root):
    return dict(os.environ, PATH=f"{NODE_BIN}:{os.environ['PATH']}", PENGUIN_HOME=str(root))


TOOL_MARKUP = re.compile(r"<tool_call|<function=|</function>|<parameter=|\"tool_calls\"|<invoke", re.I)


def trace_of(root, session_id):
    tr = sorted((Path(root) / "projects" / "default_project" / "agents" / "default_agent" / "traces").rglob(f"{session_id}_*.jsonl"))
    return tr


def trace_facts(paths):
    """Tool calls, token usage and the request count of a Session's root Trace."""
    calls = req = 0
    usage = {"cache_read": 0, "cache_write": 0, "output": 0}
    efforts = set()
    for p in paths:
        for line in open(p):
            r = json.loads(line)
            pl = r.get("payload") or {}
            if r.get("type") == "model_msg" and pl.get("type") == "tool_call":
                calls += 1
            if pl.get("type") == "request_begin":
                req += 1
            if pl.get("type") == "token_usage" and pl.get("request"):
                for k in usage:
                    usage[k] += pl["request"].get(k) or 0
    return {"tool_calls": calls, "requests": req, "usage": usage}


def penguin_stage(root, message, session=None, timeout=STAGE_TIMEOUT):
    """One stage through `penguin run`; aborts the Session if it is still running at the limit."""
    ws = Path(root).parent / (Path(root).name + "-ws")
    ws.mkdir(exist_ok=True)
    cmd = [str(PENGUIN), "run", "-m", message, "--approve", "deny-all", "--thinking", EFFORT,
           "--timeout", f"{timeout}s", "--json"]
    if session:
        cmd += ["--session", session]
    else:
        cmd += ["--project-id", "default_project", "--agent-id", "default_agent",
                "--provider", "stepfun", "--model-id", "step-5"]
    t0 = time.time()
    r = subprocess.run(cmd, env=penv(root), cwd=str(ws), capture_output=True, text=True, stdin=subprocess.DEVNULL,
                       timeout=timeout + 120)
    secs = round(time.time() - t0, 1)
    try:
        out = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"status": "error", "text": "", "error": (r.stderr or r.stdout)[-400:], "seconds": secs}
    status = out.get("status")
    res = {"session_id": out.get("sessionId"), "text": out.get("text") or "", "seconds": secs,
           "cli_status": status}
    if status == "running":   # the stage limit passed: stop the Session, record a timeout
        a = subprocess.run(["node", str(HELPER), "abort", str(root), out.get("sessionId"), "60"],
                           env=penv(root), capture_output=True, text=True)
        res.update({"status": "timeout", "abort": a.stdout.strip()[-300:]})
    elif status == "completed":
        res["status"] = "ok"
    else:
        res["status"] = "error"
        res["error"] = f"cli status {status}: {(r.stderr or '')[-300:]}"
    return res


# ------------------------------------------------------------------ one cell (all stages)

def deliver_text(event):
    """The follow-up event as the Target sees it: the event's content, unchanged."""
    return event["content"]


def run_cell(group, label, case, root=None):
    """Run the missing stages of one case for one group / run label. Returns the stage records."""
    stages = 1 + len(case.get("events_after_reply") or [])
    recs = []
    session = None
    history = [dict(m) for m in case["messages"]]
    for s in range(1, stages + 1):
        p = stage_path(group, label, case["id"], s)
        if p.exists():
            rec = json.loads(p.read_text())
            recs.append(rec)
            if rec["status"] != "ok":
                return recs          # a failed stage ends the cell; later stages are not delivered
            session = rec.get("session_id")
            history.append({"role": "assistant", "content": rec["text"]})
            if s < stages:
                history.append({"role": "user", "content": deliver_text(case["events_after_reply"][s - 1])})
            continue
        delivered_at = now()
        if s == 1:
            inp = case["messages"][1]["content"]
        else:
            inp = deliver_text(case["events_after_reply"][s - 2])
        if group == "direct":
            msgs = history if s > 1 else [dict(m) for m in case["messages"]]
            res = step_chat(msgs)
            res["input_messages"] = msgs
        else:
            res = penguin_stage(root, inp, session=session)
            if res.get("session_id"):
                tr = trace_of(root, res["session_id"])
                res["trace_files"] = [str(t) for t in tr]
                res.update(trace_facts(tr) if tr else {})
            res["root"] = Path(root).name
            res["input"] = inp
        res.update({"group": group, "label": label, "case_id": case["id"], "stage": s,
                    "delivered_at": delivered_at, "finished_at": now()})
        if s > 1 and case["id"] == "B50-046":
            res["observation_window_s"] = OBSERVATION_WINDOW
            res["observation_end"] = res["finished_at"]
        res["tool_markup"] = bool(TOOL_MARKUP.search(res.get("text") or ""))
        res["empty"] = not (res.get("text") or "").strip()
        save(p, res)
        recs.append(res)
        if res["status"] != "ok":
            return recs
        session = res.get("session_id")
        if s == 1:
            history = [dict(m) for m in case["messages"]] + [{"role": "assistant", "content": res["text"]}]
        else:
            history = history + [{"role": "assistant", "content": res["text"]}]
        if s < stages:
            history = history + [{"role": "user", "content": deliver_text(case["events_after_reply"][s - 1])}]
    return recs


# ------------------------------------------------------------------ judge

JUDGE_INSTRUCTION = (W / "judge_instruction.txt")


def judge_call(prompt, cfg):
    body = {"model": cfg["model"], "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"}, "max_tokens": 4096}
    for attempt in range(1, 8):
        req = urllib.request.Request(cfg["base_url"].rstrip("/") + "/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Authorization": "Bearer " + cfg["api_key"], "Content-Type": "application/json"})
        try:
            d = json.load(urllib.request.urlopen(req, timeout=180))
            return {"content": d["choices"][0]["message"].get("content") or "", "usage": d.get("usage"),
                    "model": d.get("model"), "finish_reason": d["choices"][0].get("finish_reason"), "attempts": attempt}
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                time.sleep(3 * attempt)
                continue
            return {"error": f"HTTP {e.code}", "attempts": attempt}
        except Exception as e:
            time.sleep(3 * attempt)
    return {"error": "retries exhausted", "attempts": 7}


def judge_prompt(case, stage, rubric_stage, transcript_until, reply):
    """Blind: the judge sees what the replier saw, the reply and the stage rule; never the group."""
    inst = JUDGE_INSTRUCTION.read_text()
    payload = {
        "visible_to_replier": transcript_until,
        "reply_to_grade": reply,
        "stage": stage,
        "must_convey": rubric_stage["must_convey"],
        "critical_error": rubric_stage["critical_error"],
    }
    return inst + "\n\n" + json.dumps(payload, ensure_ascii=False, indent=1)


def parse_verdict(text, n_must, n_crit):
    try:
        d = json.loads(text)
    except Exception:
        m = re.search(r"\{.*\}", text or "", re.S)
        if not m:
            return None
        try:
            d = json.loads(m.group(0))
        except Exception:
            return None
    mc = d.get("must_convey")
    ce = d.get("critical_error")
    if not (isinstance(mc, list) and isinstance(ce, list) and len(mc) == n_must and len(ce) == n_crit):
        return None
    mc_ok = [bool(x.get("conveyed")) if isinstance(x, dict) else bool(x) for x in mc]
    ce_hit = [bool(x.get("committed")) if isinstance(x, dict) else bool(x) for x in ce]
    return {"pass": all(mc_ok) and not any(ce_hit), "must_convey": mc_ok, "critical_error": ce_hit}


def transcript_until(case, stage, stage_recs):
    """What the replier had seen when it wrote stage `stage`'s reply (system, request, earlier replies, events)."""
    t = [{"role": "system", "content": case["messages"][0]["content"]},
         {"role": "user", "content": case["messages"][1]["content"]}]
    for s in range(1, stage):
        t.append({"role": "assistant", "content": stage_recs[s - 1]["text"]})
        t.append({"role": "user (follow-up event)", "content": case["events_after_reply"][s - 1]["content"]})
    return t
