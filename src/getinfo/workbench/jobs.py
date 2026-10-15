from __future__ import annotations

import threading

from filelock import FileLock, Timeout

from getinfo.workbench.ingest import capture, refresh_source
from getinfo.workbench.store import SOURCES


class JobRunner:
    def __init__(self, store, *, refresh=refresh_source, importer=capture, investigator=None):
        self.store, self.refresh, self.importer = store, refresh, importer
        self.investigator = investigator
        self.stop = threading.Event()
        self.thread = None

    def start(self):
        self.thread = threading.Thread(target=self.loop, name="workbench-fetch", daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop.is_set():
            if not self.run_once():
                self.stop.wait(0.5)

    def close(self):
        self.stop.set()
        if self.thread:
            self.thread.join(timeout=35)

    def run_once(self):
        try:
            with FileLock(str(self.store.root / "worker.lock"), timeout=0):
                with self.store.connection() as conn:
                    row = conn.execute(
                        "SELECT id FROM wb_jobs WHERE status='queued' ORDER BY created_at,id LIMIT 1"
                    ).fetchone()
                if not row:
                    return False
                job = self.store.job(row[0])
                self.store.update_job(job["id"], "running", [])
                results = []
                try:
                    if job["kind"] == "import":
                        article = self.importer(job["payload"]["url"])
                        results.append(self.store.save_article(article))
                        status = "success"
                    elif job["kind"] == "investigation" and self.investigator is not None:
                        status, results = self.investigator(job, self.stop)
                    elif job["kind"] == "refresh":
                        for source in SOURCES:
                            if self.stop.is_set():
                                break
                            result = {
                                "sourceId": source["id"],
                                "name": source["name"],
                                "added": 0,
                                "updated": 0,
                                "duplicate": 0,
                                "failed": 0,
                                "errors": [],
                            }
                            try:
                                for article in self.refresh(source):
                                    if self.stop.is_set():
                                        break
                                    if isinstance(article, Exception):
                                        result["failed"] += 1
                                        result["errors"].append(str(article)[:600])
                                    else:
                                        outcome = self.store.save_article(
                                            article, source=source, origin="refresh"
                                        )
                                        result[outcome["outcome"]] += 1
                                    self.store.update_job(job["id"], "running", results + [result])
                            except Exception as exc:
                                result["failed"] += 1
                                result["errors"].append(str(exc)[:600])
                            results.append(result)
                            self.store.record_source(source, result)
                        successes = sum(r["added"] + r["duplicate"] + r["updated"] for r in results)
                        failures = sum(r["failed"] for r in results)
                        status = (
                            "partial"
                            if failures and successes
                            else "failed"
                            if failures
                            else "success"
                        )
                        if self.stop.is_set():
                            status = "interrupted"
                    else:
                        raise ValueError("Job kind is not enabled; no acquisition fallback")
                    self.store.update_job(job["id"], status, results)
                except Exception as exc:
                    self.store.update_job(
                        job["id"],
                        "failed",
                        results + [{"error": str(exc)[:800], "url": job["payload"].get("url")}],
                    )
                return True
        except Timeout:
            return False
