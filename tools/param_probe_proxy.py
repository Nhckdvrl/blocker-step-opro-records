#!/usr/bin/env python3
"""Local check of the request parameters PenguinHarness sends: listens on 127.0.0.1:<port>, logs the
non-message fields of every Chat Completions body (model, reasoning_effort, max_tokens, stream,
temperature, tools count) to <log>, and forwards the request unchanged to the Step Plan endpoint.
Message text and headers are never logged.

    param_probe_proxy.py <port> <log>
"""
import json
import sys
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP = "https://api.stepfun.com/step_plan/v1"
PORT, LOG = int(sys.argv[1]), sys.argv[2]


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        try:
            d = json.loads(body)
            rec = {k: d.get(k) for k in ("model", "reasoning_effort", "max_tokens", "max_completion_tokens",
                                         "stream", "temperature", "top_p")}
            rec["n_tools"] = len(d.get("tools") or [])
            rec["n_messages"] = len(d.get("messages") or [])
            rec["path"] = self.path
        except Exception as e:
            rec = {"unparsed": type(e).__name__}
        with open(LOG, "a") as f:
            f.write(json.dumps(rec) + "\n")
        path = self.path[len("/v1"):] if self.path.startswith("/v1") else self.path
        req = urllib.request.Request(UP + path, data=body, method="POST",
                                     headers={k: v for k, v in self.headers.items()
                                              if k.lower() in ("authorization", "content-type", "accept")})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                self.send_response(r.status)
                for k, v in r.headers.items():
                    if k.lower() not in ("transfer-encoding", "connection", "content-length"):
                        self.send_header(k, v)
                self.end_headers()
                while True:
                    chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except urllib.error.HTTPError as e:
            self.send_response(e.code)
            self.end_headers()
            self.wfile.write(e.read())

    def log_message(self, *a):
        pass


ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
