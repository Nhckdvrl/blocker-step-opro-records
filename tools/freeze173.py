#!/usr/bin/env python3
"""Freeze record of #173: the frozen instruction, group C's AGENTS.md, and Agent State archives of
groups B and C (contents of agent_state without .vault.toml, memory/ and schedule/), with SHA-256
values. Writes states/frozen.json.

  freeze173.py
"""
import hashlib
import json
import subprocess
from pathlib import Path

W = Path.home() / "work-173"
SEL = json.loads((W / "data" / "opro" / "formal" / "selection.json").read_text())
h = lambda b: hashlib.sha256(b).hexdigest()
ins = SEL["instruction"]
assert h(ins.encode()) == SEL["instruction_sha256"]
base_md = (W / "base-AGENTS.md").read_text()
c_md = base_md.rstrip("\n") + "\n\n" + ins + "\n"
out = W / "states"
out.mkdir(exist_ok=True)
rec = {"frozen_at_utc": SEL["time"], "winner": SEL["winner"], "instruction_sha256": SEL["instruction_sha256"],
       "instruction_chars": len(ins), "c_agents_md_sha256": h(c_md.encode()), "b_agents_md_sha256": h(base_md.encode())}
for g, root in (("base", "/var/tmp/b173/roots/base-0"), ("opro", "/var/tmp/b173/roots/c-0")):
    st = Path(root) / "projects" / "default_project" / "agents" / "default_agent" / "agent_state"
    md = (st / "AGENTS.md").read_text()
    want = base_md if g == "base" else c_md
    if md != want:
        (st / "AGENTS.md").write_text(want)
    tar = out / f"{g}.agent-state.tar.gz"
    subprocess.run(["tar", "--exclude=./.vault.toml", "--exclude=./memory", "--exclude=./schedule", "--sort=name",
                    "--owner=0", "--group=0", "--numeric-owner", "--mtime=2026-12-18 00:00:00Z",
                    "-czf", str(tar), "-C", str(st), "."], check=True)
    rec[f"{g}_state_sha256"] = h(tar.read_bytes())
    rec[f"{g}_system_config_sha256"] = h((st / "system_config.yaml").read_bytes())
    rec[f"{g}_agents_md_sha256_on_disk"] = h((st / "AGENTS.md").read_bytes())
(out / "frozen-instruction.txt").write_text(ins + "\n")
(out / "frozen.json").write_text(json.dumps(rec, indent=1))
print(json.dumps(rec, indent=1))
