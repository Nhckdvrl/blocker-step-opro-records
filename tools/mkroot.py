#!/usr/bin/env python3
"""Build one PenguinHarness 0.2.23 data root for groups B and C of #173 and leave its server running.

  mkroot.py <root> <port> <agents_md_file>

1. Start the server once on an empty root so it provisions the stock default_agent State, then stop it.
2. In that State's system_config.yaml set tools.builtin = [] and tools.mcpServers = [] (no tools at
   all) and memory.enabled = false; nothing else changes. Write AGENTS.md from <agents_md_file>
   (group B: the cases' shared system prompt; group C: the same text plus the frozen instruction).
3. Add the model entry stepfun/step-5 on the Step Plan endpoint (openai-chat) and write its key from
   ~/.config/stepfun.env into the Project file (mode 600), never on a command line.
4. Start the server again on <port> and wait until the Project answers.
Prints the SHA-256 of system_config.yaml and AGENTS.md.
"""
import hashlib
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import yaml

NODE_BIN = Path.home() / "work-136" / "node" / "bin"
PENGUIN = Path.home() / "work-172" / "penguin" / "node_modules" / ".bin" / "penguin"
STEP_PLAN = "https://api.stepfun.com/step_plan/v1"


def env(root):
    return dict(os.environ, PATH=f"{NODE_BIN}:{os.environ['PATH']}", PENGUIN_HOME=str(root))


def server(root, port):
    log = open(root.parent / f"{root.name}.server.log", "a")
    return subprocess.Popen([str(PENGUIN), "server", "--port", str(port)], env=env(root), stdout=log,
                            stderr=subprocess.STDOUT, start_new_session=True, cwd=str(root))


def stop(root):
    subprocess.run([str(PENGUIN), "server", "stop", "--root", str(root)], env=env(root),
                   capture_output=True, check=False)


def wait_state(root, t=180):
    p = root / "projects" / "default_project" / "agents" / "default_agent" / "agent_state" / "system_config.yaml"
    for _ in range(t):
        if p.exists() and p.stat().st_size > 1000:
            time.sleep(5)
            return p
        time.sleep(1)
    raise SystemExit("no State provisioned")


def wait_ready(root, t=240):
    for _ in range(t):
        r = subprocess.run([str(PENGUIN), "server", "status", "--root", str(root)], env=env(root),
                           capture_output=True, text=True)
        if '"running":true' in r.stdout.replace(" ", ""):
            tok = root / "api-token"
            if any(root.glob("*token*")) or tok.exists():
                return True
        time.sleep(1)
    raise SystemExit("server not ready")


def main():
    root, port, agents_md = Path(sys.argv[1]).resolve(), int(sys.argv[2]), Path(sys.argv[3])
    if root.exists():
        sys.exit(f"{root} exists")
    root.mkdir(parents=True)
    proc = server(root, port)
    cfg = wait_state(root)
    stop(root)
    proc.wait(timeout=60)
    state = cfg.parent
    d = yaml.safe_load(cfg.read_text())
    d["tools"]["builtin"] = []
    d["tools"]["mcpServers"] = []
    d["memory"]["enabled"] = False
    cfg.write_text(yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=100000))
    (state / "AGENTS.md").write_text(agents_md.read_text())
    # model entry, key from the env file
    e = env(root)
    subprocess.run([str(PENGUIN), "config", "model", "add", "--root", str(root), "--provider", "stepfun",
                    "--model-id", "step-5", "--client-type", "openai-chat", "--base-url", STEP_PLAN,
                    "--context-window", "1000000", "--max-tokens", "128000", "--vision",
                    "--price-cache-write", "1.0", "--price-cache-read", "0.1", "--price-output", "2.7",
                    "--set-default"], env=e, check=True, capture_output=True)
    pc = root / "projects" / "default_project" / ".project_config.toml"
    keyenv = dict(l.strip().split("=", 1) for l in open(Path.home() / ".config" / "stepfun.env") if "=" in l)
    # thinking_levels: PenguinHarness withholds --thinking from an openai-chat model on a custom
    # endpoint unless the entry lists at least two levels (penguin-core withholdsThinking); these are
    # the levels the Step Plan model list states for step-5.
    s = pc.read_text().replace('model_id = "step-5"\n', 'model_id = "step-5"\napi_key = "%s"\nthinking_levels = ["low", "medium", "high", "xhigh", "max"]\n' % keyenv["STEPFUN_API_KEY"], 1)
    pc.write_text(s)
    os.chmod(pc, 0o600)
    ms = [m for m in tomllib.loads(s)["models"] if m.get("provider") == "stepfun" and m.get("model_id") == "step-5"]
    assert len(ms) == 1 and ms[0]["base_url"] == STEP_PLAN and ms[0]["api_key"], "model entry"
    assert ms[0]["thinking_levels"] == ["low", "medium", "high", "xhigh", "max"], "thinking levels"
    server(root, port)
    wait_ready(root)
    h = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    print(f"ready {root.name} port {port} system_config {h(cfg)} AGENTS.md {h(state / 'AGENTS.md')}")


if __name__ == "__main__":
    main()
