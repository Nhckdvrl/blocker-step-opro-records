#!/bin/bash
# Test phase of #173: A (direct), B (stock PenguinHarness), C (frozen OPRO instruction), 3 runs each on
# the 25 Test cases. The three groups start together with 4 concurrent cells each (12 in all, Step
# Plan's concurrency); each group runs its 3 runs one after another. Run only after the freeze and
# the pre-registration.
#
#   run_test173.sh <frozen instruction file>
set -eu
W=~/work-173; cd $W
PY=~/work-172/venv-hle/bin/python
INS="$1"
BROOTS=/var/tmp/b173/roots/base-0,/var/tmp/b173/roots/base-1,/var/tmp/b173/roots/base-2,/var/tmp/b173/roots/base-3
CROOTS=/var/tmp/b173/roots/c-0,/var/tmp/b173/roots/c-1,/var/tmp/b173/roots/c-2,/var/tmp/b173/roots/c-3
# group C: B's AGENTS.md + blank line + frozen instruction; record hashes of every root's config
$PY - "$INS" <<'EOF'
import hashlib, sys
from pathlib import Path
ins = Path(sys.argv[1]).read_text().strip()
base = Path.home().joinpath("work-173/base-AGENTS.md").read_text()
md = base.rstrip("\n") + "\n\n" + ins + "\n"
h = lambda b: hashlib.sha256(b).hexdigest()
for g, n in (("c", 4), ("base", 4)):
    for i in range(n):
        st = Path(f"/var/tmp/b173/roots/{g}-{i}/projects/default_project/agents/default_agent/agent_state")
        if g == "c":
            (st / "AGENTS.md").write_text(md)
        print(g, i, "system_config", h((st / "system_config.yaml").read_bytes())[:16], "AGENTS.md", h((st / "AGENTS.md").read_bytes())[:16])
print("C AGENTS.md sha256", h(md.encode()), "instruction sha256", h(ins.encode()))
EOF
run_group() {  # $1 group, $2 extra args
  for k in 1 2 3; do
    $PY tools/measure173.py $1 test-r$k test --allow-test $2 > logs-test-$1-r$k.txt 2>&1 < /dev/null
  done
}
run_group direct "--workers 4" &
run_group base "--roots $BROOTS" &
run_group opro "--roots $CROOTS" &
wait
for g in direct base opro; do for k in 1 2 3; do tail -n 1 logs-test-$g-r$k.txt | cut -c1-330; done; done
