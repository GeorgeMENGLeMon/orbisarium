"""Explicit live acceptance: one URL, one bounded three-source refresh."""

import argparse
import http.cookiejar
import json
import time
import urllib.request
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--base", required=True)
parser.add_argument("--output", type=Path, required=True)
parser.add_argument(
    "--url", default="https://www.anthropic.com/engineering/building-effective-agents"
)
args = parser.parse_args()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
prefix = args.base + "/api/v1/workbench"


def request(path, method="GET", payload=None):
    headers = {"Origin": args.base}
    if method != "GET":
        headers.update({"Content-Type": "application/json", "X-Workbench-Token": token})
    req = urllib.request.Request(
        prefix + path,
        data=json.dumps(payload).encode() if payload is not None else None,
        method=method,
        headers=headers,
    )
    with opener.open(req, timeout=30) as response:
        return json.load(response)


token = request("/session")["token"]
receipt = {"base": args.base, "historical_count": request("/timeline")["total"], "jobs": []}
for path, payload in [("/imports", {"url": args.url}), ("/refresh", None)]:
    job = request(path, "POST", payload)
    print(json.dumps({"job": job["id"], "kind": job["kind"], "status": job["status"]}), flush=True)
    deadline = time.monotonic() + 1200
    previous = ""
    while job["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(3)
        job = next(j for j in request("/jobs")["items"] if j["id"] == job["id"])
        progress = json.dumps(
            {"status": job["status"], "results": job["results"]}, ensure_ascii=False
        )
        if progress != previous:
            print(progress, flush=True)
            previous = progress
    receipt["jobs"].append(job)
receipt["final_count"] = request("/timeline")["total"]
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2))
print(f"Receipt: {args.output}", flush=True)
