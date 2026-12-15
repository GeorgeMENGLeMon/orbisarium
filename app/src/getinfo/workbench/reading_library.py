"""Explicit following and one reviewed feed refresh in the isolated Reader."""

from hashlib import sha256
import json
from pathlib import Path
import re
from threading import Event, Lock
from typing import Annotated, Literal
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from xml.etree import ElementTree as ET

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, HttpUrl, StringConstraints

from getinfo.sources.identity import canonicalize_url
from getinfo.utils import utc_now
from getinfo.workbench.ingest import public_asset_url, published_date

PRESET_PATH = Path(__file__).resolve().parents[3] / "config/demos/reading-stream-library.json"
PROFILES_PATH = "/library"
CHANNEL_PATH = PROFILES_PATH + "/{profile_id}/channels"
REFRESH_PATH = PROFILES_PATH + "/{profile_id}/refresh"
REPLAY_RESET_PATH = PROFILES_PATH + "/replay/reset"
REPLAY_BUILD_PREFIX = "reading-stream-rss-replay-"
REPLAY_HOME_NAME = "rss-replay-home"
REPLAY_RESERVED_PORTS = {5251, 5254}
FEED_PROFILE = "person_lilian_weng"
FEED_CHANNEL = "src_lilian_weng_blog"
FEED_URL = "https://lilianweng.github.io/index.xml"
KIND = Literal["person", "organization"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS wb_stream_library_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('person','organization'))
);
CREATE TABLE IF NOT EXISTS wb_stream_library_channels (
    id TEXT PRIMARY KEY,
    profile_id TEXT NOT NULL REFERENCES wb_stream_library_profiles(id),
    kind TEXT NOT NULL,
    url TEXT NOT NULL,
    url_key TEXT NOT NULL,
    UNIQUE (profile_id, url_key)
);
CREATE TABLE IF NOT EXISTS wb_stream_library_feed_captures (
    id TEXT PRIMARY KEY,
    payload BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS wb_stream_library_feed_activity (
    profile_id TEXT NOT NULL REFERENCES wb_stream_library_profiles(id),
    url_key TEXT NOT NULL,
    capture_id TEXT NOT NULL REFERENCES wb_stream_library_feed_captures(id),
    entry TEXT NOT NULL,
    PRIMARY KEY (profile_id, url_key)
);
"""


class ManualProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    kind: KIND


class ObservatoryProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidateId: Annotated[str, StringConstraints(min_length=1, max_length=120)]


class ChannelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["website", "blog", "x", "scholar", "github", "rss", "other"]
    url: HttpUrl


def channel_key(kind, url):
    normalized = canonicalize_url(url)
    parts = urlsplit(normalized)
    if kind == "x":
        if (parts.netloc != "x.com" or not re.fullmatch(r"/[a-z0-9_]{1,15}", parts.path)
                or parts.path in {"/home", "/search", "/explore", "/login", "/settings", "/i", "/compose"}):
            raise HTTPException(422, "Enter an X profile URL, not a post or a feed.")
        return "https://x.com" + parts.path
    if kind == "scholar":
        user = parse_qs(parts.query).get("user", [])
        if (parts.netloc != "scholar.google.com" or parts.path != "/citations"
                or len(user) != 1 or not re.fullmatch(r"[A-Za-z0-9_-]+", user[0])):
            raise HTTPException(422, "Enter a Google Scholar profile URL.")
        return "https://scholar.google.com/citations?user=" + user[0]
    return normalized


def fetch_reviewed_feed(url):
    from getinfo.workbench.collection import PublicSession

    def exact_feed(destination):
        if destination != url:
            raise PermissionError("Unreviewed feed redirect")

    result = PublicSession(Event(), request_timeout=8)(url, max_bytes=512_000, redirect_policy=exact_feed)
    exact_feed(result.url)
    return result.payload


def feed_entries(payload):
    xml = payload.decode("utf-8-sig")
    if "<!DOCTYPE" in xml.upper() or "<!ENTITY" in xml.upper():
        raise ValueError("Unsafe RSS declaration")
    root = ET.fromstring(xml)
    channel = root.find("channel")
    if root.tag != "rss" or channel is None:
        raise ValueError("Expected RSS channel")
    rows = {}
    for item in channel.findall("item"):
        url = public_asset_url(FEED_URL, item.findtext("link"))
        parts = urlsplit(url) if url else None
        if not parts or parts.scheme != "https" or parts.netloc != "lilianweng.github.io":
            raise ValueError("Unexpected RSS origin")
        if not parts.path.startswith("/posts/"):
            continue
        title = (item.findtext("title") or "").strip()
        published = published_date(item.findtext("pubDate"))
        if not title or not published:
            raise ValueError("Expected a dated Lil'Log post")
        rows.setdefault(canonicalize_url(url), dict(title=title, url=url, publishedAt=published,
                    channelId=FEED_CHANNEL, sourceUrl=FEED_URL))
    return rows


def is_replay_home(home):
    match = re.fullmatch(REPLAY_BUILD_PREFIX + r"([0-9]{4,5})", home.parent.name)
    return (home.name == REPLAY_HOME_NAME and home.parent.parent.name == "DemoBuilds"
            and not {"public-review-home", REPLAY_HOME_NAME}.intersection(home.parent.parts)
            and match is not None and 1024 <= int(match[1]) <= 65535
            and int(match[1]) not in REPLAY_RESERVED_PORTS)


def replay_edition(activity):
    reviewed = {row["url"]: row for row in activity}
    baseline = reviewed["https://lilianweng.github.io/posts/2026-06-24-scaling-laws/"]
    harness = reviewed["https://lilianweng.github.io/posts/2026-07-04-harness/"]
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Lil'Log RSS replay"
    ET.SubElement(channel, "link").text = "https://lilianweng.github.io/"
    ET.SubElement(channel, "description").text = "Replay of reviewed Lil'Log metadata."
    for row in (harness, baseline, harness):
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = row["title"]
        ET.SubElement(item, "link").text = row["url"]
        # The reviewed preset records the date, not a time of day.
        ET.SubElement(item, "pubDate").text = row["publishedAt"]
    return [baseline], ET.tostring(rss, encoding="utf-8")


def install_routes(app, store, prefix, *, rss_replay=False, include_observatory_dossiers=False):
    candidates = {row["id"]: row for row in json.loads(PRESET_PATH.read_text(encoding="utf-8"))}
    if include_observatory_dossiers:
        from getinfo.workbench.observatory import CURATED_DOSSIERS, enrich_profile_with_observatory
        from getinfo.workbench.observatory_routes import (
            OBSERVATORY_OVERLAY_SCHEMA,
            apply_channel_meta,
            load_all_custom_dossiers,
            load_all_reading_progress,
            load_channel_meta,
            load_custom_dossier,
            load_reading_progress,
        )

        for pid, dossier in CURATED_DOSSIERS.items():
            if pid not in candidates:
                candidates[pid] = {
                    "id": pid,
                    "name": dossier["name"],
                    "kind": dossier["kind"],
                    "origin": "observatory",
                    "checkedOn": dossier["checkedOn"],
                    "status": dossier["status"],
                    "autoCapture": dossier["autoCapture"],
                    "why": dossier["why"],
                    "topics": list(dossier["topics"]),
                    "channels": [],
                    "activity": [],
                }
            else:
                candidates[pid] = {
                    **candidates[pid],
                    "status": dossier["status"],
                    "autoCapture": dossier["autoCapture"],
                    "why": dossier["why"],
                    "topics": list(dossier["topics"]),
                }
    if rss_replay:
        lilian = candidates[FEED_PROFILE]
        lilian["activity"], replay_payload = replay_edition(lilian["activity"])
    refresh_lock = Lock()
    with store.connection() as c:
        c.executescript(SCHEMA)
        if include_observatory_dossiers:
            c.executescript(OBSERVATORY_OVERLAY_SCHEMA)
        if rss_replay:
            c.execute("""CREATE TABLE IF NOT EXISTS wb_stream_library_replay (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                successful_checks INTEGER NOT NULL CHECK (successful_checks BETWEEN 0 AND 2)
            )""")
            c.execute("INSERT OR IGNORE INTO wb_stream_library_replay VALUES (1, 0)")
            c.execute("INSERT OR IGNORE INTO wb_stream_library_profiles VALUES (?, ?, ?)",
                      (FEED_PROFILE, lilian["name"], lilian["kind"]))

    def profile(c, profile_id):
        row = c.execute("SELECT * FROM wb_stream_library_profiles WHERE id=?", (profile_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Library object not found.")
        preset = candidates.get(profile_id)
        channels = [dict(record, evidenceUrl=None) for record in c.execute(
            "SELECT id, kind, url FROM wb_stream_library_channels WHERE profile_id=? ORDER BY rowid", (profile_id,)
        )]
        if include_observatory_dossiers:
            channels = apply_channel_meta(channels, load_channel_meta(c, profile_id))
        if preset:
            result = {**preset, "channels": [*preset["channels"], *channels]}
            if profile_id == FEED_PROFILE:
                entries = c.execute("SELECT entry FROM wb_stream_library_feed_activity WHERE profile_id=?",
                                    (profile_id,))
                result["activity"] = sorted(
                    [*preset["activity"], *(json.loads(entry[0]) for entry in entries)],
                    key=lambda entry: entry["publishedAt"], reverse=True)
                result["refreshFeedUrl"] = FEED_URL
            if include_observatory_dossiers:
                return enrich_profile_with_observatory(
                    result,
                    profiles_by_id=candidates,
                    reading_progress=load_reading_progress(c, profile_id),
                    custom_dossier=load_custom_dossier(c, profile_id),
                )
            return result
        base = dict(row, channels=channels, activity=[], origin="manual", checkedOn=None)
        if include_observatory_dossiers:
            custom_dossier = load_custom_dossier(c, profile_id)
            if custom_dossier:
                base["origin"] = custom_dossier.get("origin") or "observatory"
                base["checkedOn"] = custom_dossier.get("checkedOn")
                base["status"] = custom_dossier.get("status") or "candidate"
                base["autoCapture"] = custom_dossier.get("autoCapture") or "unverified"
                base["why"] = custom_dossier.get("why")
                base["topics"] = custom_dossier.get("topics") or []
            return enrich_profile_with_observatory(
                base,
                profiles_by_id=candidates,
                reading_progress=load_reading_progress(c, profile_id),
                custom_dossier=custom_dossier,
            )
        return base

    @app.get(prefix + PROFILES_PATH)
    def catalog():
        with store.connection() as c:
            c.execute("BEGIN")
            ids = [row["id"] for row in c.execute("SELECT id FROM wb_stream_library_profiles ORDER BY rowid")]
            if include_observatory_dossiers:
                all_progress = load_all_reading_progress(c)
                all_custom = load_all_custom_dossiers(c)
                cand_list = [
                    enrich_profile_with_observatory(
                        dict(value, refreshFeedUrl=FEED_URL) if key == FEED_PROFILE else value,
                        profiles_by_id=candidates,
                        reading_progress=all_progress.get(key),
                        custom_dossier=all_custom.get(key),
                    )
                    for key, value in candidates.items() if key not in ids
                ]
            else:
                cand_list = [dict(value, refreshFeedUrl=FEED_URL) if key == FEED_PROFILE else value
                             for key, value in candidates.items() if key not in ids]
            return {"profiles": [profile(c, profile_id) for profile_id in ids],
                    "candidates": cand_list,
                    **({"replay": True} if rss_replay else {})}

    @app.post(prefix + PROFILES_PATH)
    def add_profile(body: ManualProfile | ObservatoryProfile):
        if isinstance(body, ObservatoryProfile):
            row = candidates.get(body.candidateId)
            if row is None:
                raise HTTPException(404, "Observatory object not found.")
        else:
            row = dict(id="profile-" + uuid4().hex, **body.model_dump())
        with store.connection() as c:
            c.execute("INSERT INTO wb_stream_library_profiles VALUES (?, ?, ?) ON CONFLICT(id) DO NOTHING",
                      (row["id"], row["name"], row["kind"]))
            return profile(c, row["id"])

    @app.post(prefix + CHANNEL_PATH)
    def add_channel(profile_id: str, body: ChannelInput):
        if body.url.username is not None or body.url.password is not None:
            raise HTTPException(422, "Channel links cannot contain credentials.")
        url = str(body.url)
        key = channel_key(body.kind, url)
        with store.connection() as c:
            c.execute("BEGIN IMMEDIATE")
            current = profile(c, profile_id)
            if any(channel_key(channel["kind"], channel["url"]) == key
                   or canonicalize_url(channel["url"]) == canonicalize_url(url)
                   for channel in current["channels"]):
                raise HTTPException(409, "That channel is already linked to this object.")
            c.execute("INSERT INTO wb_stream_library_channels VALUES (?, ?, ?, ?, ?)",
                      ("channel-" + uuid4().hex, profile_id, body.kind, url, key))
            return profile(c, profile_id)

    @app.delete(prefix + CHANNEL_PATH + "/{channel_id}")
    def remove_channel(profile_id: str, channel_id: str):
        with store.connection() as c:
            result = c.execute("DELETE FROM wb_stream_library_channels WHERE profile_id=? AND id=?", (profile_id, channel_id))
            if not result.rowcount:
                raise HTTPException(404, "No user-linked channel on this object.")
            return profile(c, profile_id)

    @app.post(prefix + REFRESH_PATH)
    def refresh(profile_id: str):
        if profile_id != FEED_PROFILE:
            raise HTTPException(404, "No reviewed feed refresh for this object.")
        with store.connection() as c:
            profile(c, profile_id)
        if not refresh_lock.acquire(blocking=False):
            raise HTTPException(409, "Lil'Log is already being checked.")
        try:
            try:
                if rss_replay:
                    with store.connection() as c:
                        checks = c.execute("SELECT successful_checks FROM wb_stream_library_replay").fetchone()[0]
                    if checks == 2:
                        raise TimeoutError("Scripted Lil'Log replay timeout")
                    payload = replay_payload
                else:
                    payload = fetch_reviewed_feed(FEED_URL)
                entries = feed_entries(payload)
            except (ValueError, ET.ParseError, OSError) as exc:
                detail = ("Simulated fetch failure. Saved activity is unchanged."
                          if rss_replay and isinstance(exc, TimeoutError)
                          else "Could not check Lil'Log RSS. Saved activity is unchanged.")
                raise HTTPException(502, detail) from exc
            checked = utc_now()
            # Start from the reviewed edition, not the oldest post still in the feed.
            floor = max(row["publishedAt"][:10] for row in candidates[profile_id]["activity"])
            with store.connection() as c:
                c.execute("BEGIN IMMEDIATE")
                current = profile(c, profile_id)
                known = {canonicalize_url(row["url"]) for row in current["activity"]}
                added = [(key, {**row, "discoveredAt": checked}) for key, row in entries.items()
                         if key not in known and row["publishedAt"][:10] >= floor]
                if added:
                    capture_id = sha256(payload).hexdigest()
                    c.execute("INSERT OR IGNORE INTO wb_stream_library_feed_captures VALUES (?,?)", (capture_id, payload))
                    c.executemany("INSERT INTO wb_stream_library_feed_activity VALUES (?,?,?,?)",
                                  [(profile_id, key, capture_id, json.dumps(row)) for key, row in added])
                if rss_replay:
                    c.execute("UPDATE wb_stream_library_replay SET successful_checks = successful_checks + 1")
                return dict(status="updated" if added else "unchanged", checkedAt=checked,
                            newUrls=[row["url"] for _, row in added], profile=profile(c, profile_id))
        finally:
            refresh_lock.release()

    if rss_replay:
        @app.post(prefix + REPLAY_RESET_PATH)
        def reset_replay():
            with refresh_lock, store.connection() as c:
                c.execute("BEGIN IMMEDIATE")
                captures = c.execute("SELECT DISTINCT capture_id FROM wb_stream_library_feed_activity WHERE profile_id=?",
                                     (FEED_PROFILE,)).fetchall()
                c.execute("DELETE FROM wb_stream_library_feed_activity WHERE profile_id=?", (FEED_PROFILE,))
                c.executemany("""DELETE FROM wb_stream_library_feed_captures WHERE id=? AND NOT EXISTS (
                    SELECT 1 FROM wb_stream_library_feed_activity WHERE capture_id=wb_stream_library_feed_captures.id
                )""", captures)
                c.execute("UPDATE wb_stream_library_replay SET successful_checks = 0")
                return profile(c, FEED_PROFILE)
