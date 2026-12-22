"""Versioned, local-only directory. A mention does not establish employment."""

import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException, Query

from getinfo.utils import utc_now

SCHEMA = """
CREATE TABLE IF NOT EXISTS geo_profiles (
 id TEXT PRIMARY KEY, category TEXT, title TEXT, context TEXT, summary TEXT, state TEXT,
 priority INTEGER, payload TEXT, digest TEXT, batch TEXT);
CREATE TABLE IF NOT EXISTS geo_profile_versions (
 id TEXT, digest TEXT, imported TEXT, payload TEXT, PRIMARY KEY(id,digest));
CREATE TABLE IF NOT EXISTS geo_links (
 src TEXT REFERENCES geo_profiles(id), dst TEXT REFERENCES geo_profiles(id),
 relation TEXT, evidence TEXT, PRIMARY KEY(src,dst,relation));
CREATE INDEX IF NOT EXISTS geo_links_to ON geo_links(dst);
CREATE INDEX IF NOT EXISTS geo_by_category ON geo_profiles(category, priority DESC);
"""


def safe_url(url):
    v = urlsplit(url)
    return v.scheme in ("https", "http") and bool(v.hostname) and not (v.username or v.password)


def import_profiles(store, path: Path):
    bundle = json.loads(path.read_text(encoding="utf-8"))
    nodes = bundle["profiles"]
    ids = {n["id"] for n in nodes}
    if not nodes or len(ids) != len(nodes) or bundle["schema"] != 1:
        raise ValueError("Invalid profile catalog")
    stamp = utc_now()
    records = []
    versions = []
    for n in nodes:
        if not n["sources"] or not all(safe_url(v) for _, v in n["sources"]):
            raise ValueError("Invalid profile source")
        payload = json.dumps(n, sort_keys=True, ensure_ascii=False)
        digest = hashlib.sha256(payload.encode()).hexdigest()
        records.append(
            (
                n["id"],
                n["category"],
                n["title"],
                n["context"],
                n["summary"],
                n["state"],
                n["priority"],
                payload,
                digest,
                stamp,
            )
        )
        versions.append((n["id"], digest, stamp, payload))
    for src, dst, relation, evidence in bundle["links"]:
        if src not in ids or dst not in ids or not safe_url(evidence):
            raise ValueError("Invalid profile link")
    with store.connection() as c:
        c.executescript(SCHEMA)
        c.execute("DELETE FROM geo_links")
        c.execute("DELETE FROM geo_profiles")
        c.executemany("INSERT INTO geo_profiles VALUES(?,?,?,?,?,?,?,?,?,?)", records)
        c.executemany("INSERT OR IGNORE INTO geo_profile_versions VALUES(?,?,?,?)", versions)
        c.executemany("INSERT OR IGNORE INTO geo_links VALUES(?,?,?,?)", bundle["links"])
    return len(nodes)


def search(store, category="", q="", offset=0):
    with store.connection() as c:
        counts = dict(c.execute("SELECT category,count(*) FROM geo_profiles GROUP BY category"))
        sql = (
            """ FROM geo_profiles WHERE (?='' OR category=?) AND instr(lower(payload),lower(?))>0"""
        )
        args = category, category, q.strip()
        total = c.execute("SELECT count(*)" + sql, args).fetchone()[0]
        items = [
            dict(r)
            for r in c.execute(
                "SELECT id,category,title,context,summary,state"
                + sql
                + " ORDER BY priority DESC,title,id LIMIT 24 OFFSET ?",
                (*args, offset),
            )
        ]
        return {"items": items, "counts": counts, "total": total}


def profile(store, uid):
    with store.connection() as c:
        row = c.execute("SELECT payload FROM geo_profiles WHERE id=?", (uid,)).fetchone()
        if not row:
            raise HTTPException(404, "profile_not_found")
        data = json.loads(row[0])
        data["neighbors"] = [
            dict(r)
            for r in c.execute(
                """
           SELECT p.id,p.title,p.category,p.context,l.relation,l.evidence
           FROM (SELECT dst AS neighbor,relation,evidence FROM geo_links WHERE src=?
           UNION ALL SELECT src AS neighbor,relation,evidence FROM geo_links WHERE dst=?) l
           JOIN geo_profiles p ON p.id=l.neighbor
           ORDER BY p.priority DESC,p.title""",
                (uid, uid),
            )
        ]
        data["signals"] = []
        for publisher in data.get("watch", []):
            data["signals"].extend(
                dict(r)
                for r in c.execute(
                    """
                SELECT g.category,v.title,d.canonical_url AS url,v.published_at AS published
                FROM geo_items g JOIN document_versions v ON v.id=g.version
                JOIN documents d ON v.document_id=d.id
                WHERE g.publisher=? AND g.misses=0 AND d.privacy_scope='public'
                ORDER BY v.published_at DESC LIMIT 8""",
                    (publisher,),
                )
            )
        return data


def install(app, store, prefix):
    with store.connection() as c:
        c.executescript(SCHEMA)

    @app.get(prefix + "/geo/profiles")
    def directory(
        category: str = "", q: str = Query("", max_length=120), offset: int = Query(0, ge=0)
    ):
        return search(store, category, q, offset)

    @app.get(prefix + "/geo/profiles/{uid}")
    def detail(uid: str):
        return profile(store, uid)
