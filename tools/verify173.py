#!/usr/bin/env python3
"""Checks on the #173 public record tree before it is pushed: every .json/.jsonl parses; neither key
appears; no user name, home path, host name, data-root path or host/proxy address (the private
scrub list) appears; every IPv4-looking string is in tools/ipv4-allowlist.tsv with a reason.
The state archives are unpacked and scanned too.

  verify173.py <tree> [--allowlist file]
"""
import json
import os
import re
import socket
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path.home() / "work-172" / "tools"))
from redact_trace import scrub_list  # noqa: E402

tree = Path(sys.argv[1])
allow_file = Path(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[2] == "--allowlist" else tree / "tools" / "ipv4-allowlist.tsv"
fail = 0
texts = {}
for p in tree.rglob("*"):
    if not p.is_file() or ".git" in p.relative_to(tree).parts:
        continue
    if p.suffixes[-2:] == [".tar", ".gz"]:
        with tempfile.TemporaryDirectory() as d:
            with tarfile.open(p) as t:
                t.extractall(d, filter="data")
            for q in Path(d).rglob("*"):
                if q.is_file():
                    texts[f"{p.relative_to(tree)}::{q.relative_to(d)}"] = q.read_text(errors="ignore")
        continue
    t = p.read_text(errors="ignore")
    texts[str(p.relative_to(tree))] = t
    try:
        if p.suffix == ".json":
            json.loads(t)
        elif p.suffix == ".jsonl":
            for line in t.splitlines():
                if line.strip():
                    json.loads(line)
    except Exception as e:
        fail += 1
        print("PARSE", p, e)
keys = []
for f in ("stepfun.env", "penguin-gateway.env"):
    env = dict(l.strip().split("=", 1) for l in open(Path.home() / ".config" / f) if "=" in l)
    keys += [v for k, v in env.items() if "KEY" in k]
user = os.environ.get("USER", "")
pats = [re.compile(rf"\b{re.escape(user)}\b"), re.compile(re.escape(str(Path.home()))),
        re.compile(rf"\b{re.escape(socket.gethostname())}\b")] + [rx for rx, _ in scrub_list()]
ROOTDIR = re.compile(r"/var/tmp/b173")   # the data-root directory: a configuration path in tools/, scrubbed elsewhere
for name, t in texts.items():
    if any(k in t for k in keys):
        fail += 1
        print("KEY", name)
    for rx in pats + ([] if name.startswith("tools/") else [ROOTDIR]):
        if rx.search(t):
            fail += 1
            print("IDENTITY", rx.pattern[:40], name)
allow = {}
if allow_file.exists():
    for line in allow_file.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            ip, _, why = line.partition("\t")
            allow[ip.strip()] = why.strip()
IPV4 = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}\.){3}[0-9]{1,3}(?![0-9])")
seen = {}
for name, t in texts.items():
    for m in IPV4.finditer(t):
        ip = m.group(0)
        if all(int(o) <= 255 for o in ip.split(".")):
            seen.setdefault(ip, (name, t[max(0, m.start() - 60):m.end() + 30].replace("\n", " ")))
unknown = {ip: v for ip, v in seen.items() if ip not in allow}
print(f"files scanned: {len(texts)}; IPv4-looking strings: {len(seen)} distinct, {len(seen) - len(unknown)} allow-listed, {len(unknown)} not")
for ip, (name, ctx) in sorted(unknown.items()):
    fail += 1
    print("IPV4", ip, name, "|", ctx)
print("FAIL" if fail else "OK", fail)
sys.exit(1 if fail else 0)
