#!/usr/bin/env python3
"""Public record tree of #173 (Nhckdvrl/blocker-step-opro-records). Formal runs only; pilots excluded.

  export173.py <out dir>

package/      the pinned case package (gist df6a3ee), with licenses.txt, and SHA256 of each file
judge/        the frozen judge instruction
runs/<group>/test-r<k>/<case>/stage<n>.json and .judge.json    every Test stage: input, output, timing,
              usage, session id, and the three raw judge votes
opro/formal/  experiment record, every step's meta-prompt, proposer replies, parse decisions and history,
              every measurement (summary and its stage and judge files), the recheck selection, the
              post-freeze Train measurements
traces/<group>/<label>/<case>/<session>_*.jsonl   PenguinHarness Traces of groups B and C
analysis.json, tools/, states/ (also attached to the Release with SHA256SUMS)

Host details are replaced in every text: the data-root directory, the home directory, the user and
host names, and the host's addresses (private scrub list, as in #172).
"""
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lib173 import DATA, PKG, W  # noqa: E402

sys.path.insert(0, str(Path.home() / "work-172" / "tools"))
from redact_trace import scrub_list, scrub_text  # noqa: E402

SCRUB = scrub_list()
HOME = str(Path.home())
ROOTDIR = "/var/tmp/b173"


def clean_text(s):
    s = scrub_text(s, SCRUB)
    return s.replace(ROOTDIR, "<root-dir>").replace(HOME, "<home>")


def clean_obj(o):
    if isinstance(o, str):
        return clean_text(o)
    if isinstance(o, list):
        return [clean_obj(x) for x in o]
    if isinstance(o, dict):
        return {k: clean_obj(v) for k, v in o.items()}
    return o


def copy_json(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(json.dumps(clean_obj(json.loads(src.read_text())), ensure_ascii=False, indent=1))


def copy_text(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(clean_text(src.read_text()))


def copy_run(group, label, out, traces_out):
    base = DATA / group / label
    for p in sorted(base.rglob("*.json")):
        rel = p.relative_to(DATA)
        copy_json(p, out / "runs" / rel if group != "opro" or label.startswith("test") else out / "opro" / rel.relative_to("opro"))
        if p.name.startswith("stage") and not p.name.endswith(".judge.json"):
            r = json.loads(p.read_text())
            for t in r.get("trace_files") or []:
                tp = Path(t)
                dst = traces_out / group / label / p.parent.name / tp.name
                if tp.exists() and not dst.exists():
                    copy_text(tp, dst)


def main():
    out = Path(sys.argv[1])
    if out.exists():
        sys.exit(f"{out} exists")
    (out / "package").mkdir(parents=True)
    for f in ("cases.jsonl", "rubrics.jsonl", "split.json", "README.md", "selection.md", "licenses.txt"):
        shutil.copyfile(PKG / f, out / "package" / f)
    shutil.copyfile(W / "judge_instruction.txt", (out / "judge").mkdir(parents=True) or out / "judge" / "judge_instruction.txt")
    for g in ("direct", "base", "opro"):
        for k in (1, 2, 3):
            copy_run(g, f"test-r{k}", out, out / "traces")
    formal = DATA / "opro" / "formal"
    for p in sorted(formal.rglob("*")):
        if p.is_file():
            dst = out / "opro" / "formal" / p.relative_to(formal)
            if p.suffix == ".json":
                copy_json(p, dst)
            else:
                copy_text(p, dst)
            if p.name.startswith("stage") and p.suffix == ".json" and not p.name.endswith(".judge.json"):
                r = json.loads(p.read_text())
                for t in r.get("trace_files") or []:
                    tp = Path(t)
                    lab = p.relative_to(formal).parts[0]
                    dst2 = out / "traces" / "opro-train" / lab / p.parent.name / tp.name
                    if tp.exists() and not dst2.exists():
                        copy_text(tp, dst2)
    copy_json(DATA / "analysis.json", out / "analysis.json")
    st = out / "states"
    st.mkdir()
    for f in ("base.agent-state.tar.gz", "opro.agent-state.tar.gz", "frozen-instruction.txt", "frozen.json"):
        shutil.copyfile(W / "states" / f, st / f)
    print(f"{sum(1 for _ in out.rglob('*') if _.is_file())} files")


if __name__ == "__main__":
    main()
