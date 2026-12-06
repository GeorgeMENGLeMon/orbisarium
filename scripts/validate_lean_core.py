"""Bounded local acceptance on an isolated installed bundle. Never calls a model."""
from __future__ import annotations

import argparse
import hashlib
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

from getinfo.discovery.investigations import Investigations
from getinfo.discovery.codex_policy import ContinuationRejected
from getinfo.discovery.sessions import select_session, session_scope
from getinfo.workbench.store import WorkbenchStore, annotation_blocks


def validate(root: Path, base: str, output: Path, capture_url: str | None):
    protected = (Path.home() / ".local/share/getinformation/workbench").resolve()
    if root.resolve().is_relative_to(protected):
        raise ValueError("Never use the original Workbench for acceptance writes")
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    opener = build_opener(HTTPCookieProcessor(CookieJar()))
    session = json.load(opener.open(base + "/api/v1/workbench/session"))["token"]

    def request(path, data=None, method=None):
        req = Request(base + path, data=json.dumps(data).encode() if data is not None else None,
                      method=method, headers={"Origin": base, "X-Workbench-Token": session,
                                              "Content-Type": "application/json"})
        return json.load(opener.open(req, timeout=20))

    prefix = "/api/v1/workbench"
    caps = request(prefix + "/investigations/capabilities")
    assert caps["enabled"] is False and caps["automaticScheduling"] is False
    store = WorkbenchStore(root)
    before = request(prefix + "/timeline")
    receipt = {"modelCalls": 0, "nativeSessionCreated": False, "timers": False,
               "initialTimelineCount": before["total"], "capabilities": caps}
    if capture_url:
        job = request(prefix + "/imports", {"url": capture_url})
        deadline = time.monotonic() + 100
        while time.monotonic() < deadline:
            jobs = request(prefix + "/jobs")["items"]
            latest = next(j for j in jobs if j["id"] == job["id"])
            if latest["status"] not in ("queued", "running"):
                break
            time.sleep(0.5)
        assert latest["status"] == "success", latest
        receipt["publicCapture"] = latest
    timeline = request(prefix + "/timeline")
    reader = request(prefix + "/events/" + timeline["items"][0]["id"])
    assert reader["bodyStatus"] == "available" and len(reader["body"]) > 200
    blocks = annotation_blocks(reader["body"])
    block_id, text = next((key, value) for key, value in blocks.items() if len(value) > 40)
    quote = text[:32]
    annotation = request(prefix + "/events/" + reader["id"] + "/annotations", {
        "versionId": reader["versionId"], "bodyHash": reader["bodyHash"], "blockId": block_id,
        "startOffset": 0, "endOffset": len(quote.encode("utf-16-le")) // 2,
        "quoteText": quote, "note": "Lean runtime acceptance; local validation note, not research evidence."})
    assert WorkbenchStore(root).annotations(reader["id"])["active"][-1]["id"] == annotation["id"]
    evidence = request(prefix + "/events/" + reader["id"] + "/evidence")
    receipt.update(reader={"eventId": reader["id"], "versionId": reader["versionId"],
                           "sourceUrl": reader["sourceUrl"], "bodyHash": reader["bodyHash"],
                           "bodyCharacters": len(reader["body"])},
                   annotationId=annotation["id"], annotationFreshConnection=True,
                   evidence=evidence, finalTimelineCount=timeline["total"])
    jobs = Investigations(store)
    completed = [j for j in store.jobs() if j["kind"] == "investigation" and j["status"] == "success"]
    saved = next(j for j in completed if jobs.result(j["id"])["draft"])
    text = jobs.handoff(saved["id"])
    (output / "research-handoff.private.md").write_text(text)
    receipt["handoff"] = {"runId": saved["id"], "characters": len(text),
                           "sha256": hashlib.sha256(text.encode()).hexdigest()}
    lineage = next(j for j in completed if j["payload"].get("previousRunId"))
    scope = session_scope(jobs, inventory=[], instructions="acceptance-only", account_scope="not-an-auth-credential")
    try:
        select_session(jobs, lineage["id"], scope)
    except ContinuationRejected as exc:
        receipt["changedScopeRejected"] = str(exc)
    else:
        raise AssertionError("Changed-scope continuation must fail closed")
    count = len(store.jobs())
    try:
        request(prefix + "/investigations", {"question": "Must not start any native session"})
    except HTTPError as exc:
        assert exc.code == 503
        receipt["startBlocked"] = True
    else:
        raise AssertionError("Read-only discovery must not enqueue")
    assert len(store.jobs()) == count
    (output / "acceptance.private.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({k: receipt[k] for k in ("modelCalls", "initialTimelineCount", "finalTimelineCount",
                                             "startBlocked", "changedScopeRejected", "annotationFreshConnection")}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", default="http://127.0.0.1:5181")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--capture-url")
    args = parser.parse_args()
    if not args.base.startswith("http://127.0.0.1:"):
        parser.error("Loopback acceptance only")
    os.umask(0o077)
    validate(args.root, args.base, args.output, args.capture_url)
