#!/bin/bash
# Resume test: start a direct-group Train measurement at 16 workers (above Step Plan's 12, to provoke
# 429s), kill it by PID after a few seconds, then run it again and check that it finishes without
# rewriting the stages that were already saved.
W=~/work-173; cd $W
PY=~/work-172/venv-hle/bin/python
L=resume-test-2
$PY tools/measure173.py direct $L train --workers 16 > logs-$L-a.txt 2>&1 < /dev/null &
PID=$!
sleep "${1:-8}"
kill $PID; wait $PID 2>/dev/null
n1=$(find data/direct/$L -name "stage*.json" ! -name "*judge*" 2>/dev/null | wc -l)
find data/direct/$L -name "stage*.json" ! -name "*judge*" -exec stat -c "%n %Y" {} \; | sort > $W/.before
echo "after kill: $n1 stage files saved"
$PY tools/measure173.py direct $L train --workers 16 > logs-$L-b.txt 2>&1 < /dev/null
n2=$(find data/direct/$L -name "stage*.json" ! -name "*judge*" | wc -l)
echo "after resume: $n2 stage files"
changed=0; while read f t; do [ "$t" != "$(stat -c %Y $f)" ] && changed=$((changed+1)); done < $W/.before; rm -f $W/.before
echo "stage files saved before the kill and rewritten by the resume: $changed"
tail -n 1 logs-$L-b.txt | cut -c1-330
$PY - <<EOF
import json, glob
fs = [f for f in glob.glob("data/direct/$L/*/stage*.json") if "judge" not in f]
print("429 retries recorded:", sum(json.load(open(f)).get("http_429", 0) for f in fs),
      "| statuses:", {s: [json.load(open(f))["status"] for f in fs].count(s) for s in {json.load(open(f))["status"] for f in fs}})
EOF
