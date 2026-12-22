"""Geo Observatory. Public snapshots and strictly local Admissions Radar projection."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import httpx
from filelock import FileLock

from getinfo.utils import utc_now

from .geo_sources import SOURCES, parse
from .profiles import import_profiles
from .store import CollectorV2Store

SCHEMA = """
CREATE TABLE IF NOT EXISTS geo_scans (
 id INTEGER PRIMARY KEY, publisher TEXT, category TEXT, url TEXT, checked TEXT,
 status TEXT, total INTEGER, added INTEGER, missing INTEGER);
CREATE TABLE IF NOT EXISTS geo_items (
 publisher TEXT, category TEXT, ref TEXT, version TEXT REFERENCES document_versions(id),
 first_seen TEXT, last_seen TEXT, misses INTEGER DEFAULT 0, PRIMARY KEY(publisher, category, ref));
CREATE TABLE IF NOT EXISTS geo_history (
 scan INTEGER REFERENCES geo_scans(id), ref TEXT, version TEXT REFERENCES document_versions(id),
 PRIMARY KEY(scan,ref));
CREATE TABLE IF NOT EXISTS geo_radar (
 category TEXT, title TEXT, publisher TEXT, body TEXT, url TEXT, checked TEXT);
"""


def radar_rows(root):
    db = root / "data/radar.sqlite"
    if db.exists():
        with closing(sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            yield from conn.execute("""
                SELECT '高校', o.name, o.country, group_concat(r.scheme||' '||r.rank_label||' · '||r.edition, ' / '),
                       o.website, max(r.observed_at)
                FROM organizations o JOIN rankings r ON r.org_id=o.id
                WHERE r.rank<=200 AND r.edition=(SELECT max(i.edition) FROM ranking_imports i
                    WHERE i.scheme=r.scheme AND i.complete=1) GROUP BY o.id""")
            yield from conn.execute("""
                SELECT '招生', r.name, o.name, r.kind||' · '||r.cycle||' · 历史状态 '||r.status||
                ' · 待复核 '||coalesce(r.evidence,''),coalesce(r.url,''),r.updated_at
                FROM records r JOIN organizations o ON o.id=r.org_id""")
    network = root / "research_watch/network.csv"
    if network.exists():
        with network.open(encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            next(reader)
            for org, lab, who, project, question, task, channel, primary, link, checked in reader:
                yield (
                    "团队",
                    project,
                    org + " · " + lab,
                    "\n".join([who, question, task, "历史线索，待复核 · " + channel, primary]),
                    link,
                    checked,
                )
    people = root / "data/faculty_candidates.csv"
    if people.exists():
        with people.open(encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                yield (
                    "研究者",
                    row["name"],
                    row["institution"],
                    "2021–25 论文领域线索，任职与招生待核 · " + row["areas"],
                    row["url"],
                    row["checked"],
                )


def import_radar(store, root):
    rows = list(radar_rows(root))
    if not rows:
        raise ValueError("Radar data unavailable")
    with store.connection() as conn:
        conn.executescript(SCHEMA)
        for category in {r[0] for r in rows}:
            conn.execute("DELETE FROM geo_radar WHERE category=?", (category,))
        conn.executemany("INSERT INTO geo_radar VALUES(?,?,?,?,?,?)", rows)
    catalog = root / "data/geo_profiles.json"
    if catalog.is_file():
        import_profiles(store, catalog)
    return len(rows)


def save(store, source, rows):
    category, publisher, kind, url = source
    checked = utc_now()
    versions = {}
    for ref, (link, title, body, date) in rows.items():
        receipt = store.upsert_document_version(
            url=link,
            title=title,
            body=body,
            source_kind="rss" if kind == "feed" else "manual",
            author=publisher,
            published_at=date or None,
            metadata={"source": url, "category": category},
        )
        if receipt["privacyScope"] != "public":
            raise ValueError("Private document collision")
        versions[ref] = receipt["versionId"]
    with store.connection() as c:
        previous = dict(
            c.execute(
                "SELECT ref,misses FROM geo_items WHERE publisher=? AND category=?",
                (publisher, category),
            )
        )
        added = len(versions.keys() - previous.keys()) if previous else None
        missing = None
        if category == "岗位" and previous:
            if len(versions) < 0.7 * sum(m == 0 for m in previous.values()):
                raise ValueError("Incomplete board suspected")
            missing = sum(previous[k] == 1 for k in previous.keys() - versions.keys())
            c.execute(
                "UPDATE geo_items SET misses=misses+1 WHERE publisher=? AND category=?",
                (publisher, category),
            )
        scan = c.execute(
            "INSERT INTO geo_scans VALUES(NULL,?,?,?,?,?,?,?,?)",
            (publisher, category, url, checked, "ok", len(rows), added, missing),
        ).lastrowid
        c.executemany(
            "INSERT INTO geo_history VALUES(?,?,?)", [(scan, k, v) for k, v in versions.items()]
        )
        c.executemany(
            """INSERT INTO geo_items VALUES(?,?,?,?,?,?,0)
            ON CONFLICT(publisher,category,ref) DO UPDATE SET version=excluded.version,
            last_seen=excluded.last_seen, misses=0""",
            [(publisher, category, k, v, checked, checked) for k, v in versions.items()],
        )


def refresh(store, sources=SOURCES):
    def fetch(source):
        try:
            response = httpx.get(
                source[-1],
                timeout=35,
                follow_redirects=True,
                headers={
                    "User-Agent": "Orbisarium Research https://github.com/GeorgeMENGLeMon/orbisarium"
                },
            )
            return parse(source, response.raise_for_status().content)
        except Exception as exc:  # noqa: BLE001 - isolate each provider and keep the last successful snapshot
            return exc

    results = {}
    with (
        FileLock(str(store.root / "geo.lock"), timeout=0),
        ThreadPoolExecutor(max_workers=4) as pool,
    ):
        with store.connection() as c:
            c.executescript(SCHEMA)
        for source, rows in zip(sources, pool.map(fetch, sources)):
            category, publisher, _, url = source
            label = category + " / " + publisher
            try:
                if isinstance(rows, Exception):
                    raise rows
                save(store, source, rows)
                results[label] = len(rows)
            except Exception as exc:  # noqa: BLE001 - isolate each provider and keep the last successful snapshot
                error = type(exc).__name__
                if isinstance(exc, httpx.HTTPStatusError):
                    error += " " + str(exc.response.status_code)
                with store.connection() as c:
                    c.execute(
                        "INSERT INTO geo_scans VALUES(NULL,?,?,?,?,?,0,NULL,NULL)",
                        (publisher, category, url, utc_now(), error),
                    )
                results[label] = error
    return results


def main():
    from getinfo.workbench.workspace_reading_stream import (
        DEFAULT_PERSONAL_OVERLAY_ROOT,
        assert_safe_overlay_root,
    )

    parser = argparse.ArgumentParser()
    parser.add_argument("--overlay", type=Path, default=DEFAULT_PERSONAL_OVERLAY_ROOT)
    parser.add_argument("--radar", type=Path)
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    if not args.refresh and not args.radar:
        parser.error("select --radar PATH or --refresh")
    assert_safe_overlay_root(
        args.overlay, args.radar or Path.home() / ".local/share/getinformation"
    )
    store = CollectorV2Store(args.overlay)
    if args.radar:
        print("Radar", import_radar(store, args.radar))
    if args.refresh:
        result = refresh(store)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if not any(isinstance(v, int) for v in result.values()):
            raise SystemExit(1)


if __name__ == "__main__":
    main()
