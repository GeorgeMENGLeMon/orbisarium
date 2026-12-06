from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterator, Sequence

from getinfo.sources.models import EntityProfile, ProfileChannel, ProfileClaim
from getinfo.utils import load_data, utc_now


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _loads(value: Any, default: Any) -> Any:
    if value in (None, ""):
        return default
    try:
        return json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return default


def _row_dict(cursor: Any, row: Sequence[Any] | None) -> dict[str, Any] | None:
    if row is None:
        return None
    if isinstance(row, sqlite3.Row):
        return dict(row)
    columns = [str(item[0]) for item in cursor.description or ()]
    return dict(zip(columns, row, strict=False))


@dataclass(frozen=True)
class ProfilePolicy:
    canonical_channel_types: frozenset[str]
    public_channel_types: frozenset[str]
    verified_claim_precedence: tuple[str, ...]
    required_person_sections: tuple[str, ...]
    required_lab_sections: tuple[str, ...]
    conflict_policy: str

    @classmethod
    def defaults(cls) -> "ProfilePolicy":
        return cls(
            canonical_channel_types=frozenset(
                {"homepage", "institutional_profile", "google_scholar"}
            ),
            public_channel_types=frozenset(
                {
                    "homepage",
                    "personal_blog",
                    "google_scholar",
                    "github",
                    "linkedin",
                    "x",
                    "youtube",
                    "talks",
                    "courses",
                }
            ),
            verified_claim_precedence=(
                "official_registry",
                "institutional_profile",
                "author_owned_homepage",
                "paper_metadata",
                "verified_employer_profile",
                "social_bio",
            ),
            required_person_sections=(
                "education",
                "employment",
                "research_topics",
                "papers",
                "citations",
                "code_repositories",
                "projects",
                "talks",
                "courses",
                "blogs",
                "collaborators",
                "recent_changes",
                "why_tracked",
                "unresolved_gaps",
            ),
            required_lab_sections=(
                "programs",
                "people_movements",
                "hiring_signals",
                "benchmarks",
                "releases",
                "patents",
                "grants",
                "partnerships",
                "capex_signals",
                "filings",
                "resource_allocation_signals",
            ),
            conflict_policy="keep_unresolved",
        )

    @classmethod
    def from_path(cls, path: str | Path) -> "ProfilePolicy":
        config = load_data(path)
        return cls(
            canonical_channel_types=frozenset(
                str(item) for item in config.get("canonical_channel_types", [])
            ),
            public_channel_types=frozenset(
                str(item) for item in config.get("public_channel_types", [])
            ),
            verified_claim_precedence=tuple(
                str(item) for item in config.get("verified_claim_precedence", [])
            ),
            required_person_sections=tuple(
                str(item) for item in config.get("required_person_sections", [])
            ),
            required_lab_sections=tuple(
                str(item) for item in config.get("required_lab_sections", [])
            ),
            conflict_policy=str(config.get("conflict_policy") or "keep_unresolved"),
        )


class ProfileService:
    def __init__(
        self,
        connection: Any,
        *,
        dialect: str,
        policy: ProfilePolicy | None = None,
    ) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("dialect must be sqlite or postgres")
        self.connection = connection
        self.dialect = dialect
        self.policy = policy or ProfilePolicy.defaults()
        if "keep" not in self.policy.conflict_policy.lower():
            raise ValueError(
                "profile conflict policy must keep conflicting claims unresolved"
            )
        if dialect == "sqlite":
            self.connection.execute("PRAGMA foreign_keys = ON")

    def _sql(self, statement: str) -> str:
        return statement if self.dialect == "sqlite" else statement.replace("?", "%s")

    @contextmanager
    def _transaction(self) -> Iterator[Any]:
        if self.dialect == "sqlite":
            started = not self.connection.in_transaction
            if started:
                self.connection.execute("BEGIN IMMEDIATE")
            try:
                yield self.connection
                if started:
                    self.connection.commit()
            except Exception:
                if started and self.connection.in_transaction:
                    self.connection.rollback()
                raise
            return
        with self.connection.transaction():
            with self.connection.cursor() as cursor:
                yield cursor

    def _read_one(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> dict[str, Any] | None:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())
        with self.connection.cursor() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return _row_dict(cursor, cursor.fetchone())

    def _read_all(
        self,
        statement: str,
        params: Sequence[Any] = (),
    ) -> list[dict[str, Any]]:
        if self.dialect == "sqlite":
            cursor = self.connection.execute(self._sql(statement), tuple(params))
            return [
                item
                for row in cursor.fetchall()
                if (item := _row_dict(cursor, row)) is not None
            ]
        with self.connection.cursor() as cursor:
            cursor.execute(self._sql(statement), tuple(params))
            return [
                item
                for row in cursor.fetchall()
                if (item := _row_dict(cursor, row)) is not None
            ]

    def register_entity(
        self,
        *,
        entity_id: str,
        entity_type: str,
        display_name: str,
        canonical_url: str | None,
        why_tracked: str,
        research_topics: tuple[str, ...] = (),
        idea_signatures: tuple[str, ...] = (),
        papers: tuple[str, ...] = (),
        projects: tuple[str, ...] = (),
        collaborators: tuple[str, ...] = (),
        recent_changes: tuple[str, ...] = (),
        unresolved_gaps: tuple[str, ...] = (),
        education: tuple[str, ...] = (),
        employment: tuple[str, ...] = (),
        citations: tuple[str, ...] = (),
        code_repositories: tuple[str, ...] = (),
        talks: tuple[str, ...] = (),
        courses: tuple[str, ...] = (),
        blogs: tuple[str, ...] = (),
        programs: tuple[str, ...] = (),
        people_movements: tuple[str, ...] = (),
        hiring_signals: tuple[str, ...] = (),
        benchmarks: tuple[str, ...] = (),
        releases: tuple[str, ...] = (),
        patents: tuple[str, ...] = (),
        grants: tuple[str, ...] = (),
        partnerships: tuple[str, ...] = (),
        capex_signals: tuple[str, ...] = (),
        filings: tuple[str, ...] = (),
        resource_allocation_signals: tuple[str, ...] = (),
        raw: dict[str, Any] | None = None,
        replace_existing_scalars: bool = False,
    ) -> None:
        existing = self._read_one(
            "SELECT * FROM entity_profiles_v2 WHERE entity_id = ?",
            (entity_id,),
        )
        if existing is not None and not replace_existing_scalars:
            entity_type = str(existing["entity_type"])
            display_name = str(existing["display_name"])
            canonical_url = (
                str(existing["canonical_url"])
                if existing.get("canonical_url") is not None
                else canonical_url
            )
            why_tracked = str(existing["why_tracked"])

        def merge_collection(column: str, values: tuple[str, ...]) -> tuple[str, ...]:
            previous = tuple(_loads(existing.get(column), [])) if existing else ()
            return tuple(dict.fromkeys((*previous, *values)))

        research_topics = merge_collection("research_topics_json", research_topics)
        idea_signatures = merge_collection("idea_signatures_json", idea_signatures)
        papers = merge_collection("papers_json", papers)
        projects = merge_collection("projects_json", projects)
        collaborators = merge_collection("collaborators_json", collaborators)
        recent_changes = merge_collection("recent_changes_json", recent_changes)
        unresolved_gaps = merge_collection("unresolved_gaps_json", unresolved_gaps)
        education = merge_collection("education_json", education)
        employment = merge_collection("employment_json", employment)
        citations = merge_collection("citations_json", citations)
        code_repositories = merge_collection(
            "code_repositories_json",
            code_repositories,
        )
        talks = merge_collection("talks_json", talks)
        courses = merge_collection("courses_json", courses)
        blogs = merge_collection("blogs_json", blogs)
        programs = merge_collection("programs_json", programs)
        people_movements = merge_collection("people_movements_json", people_movements)
        hiring_signals = merge_collection("hiring_signals_json", hiring_signals)
        benchmarks = merge_collection("benchmarks_json", benchmarks)
        releases = merge_collection("releases_json", releases)
        patents = merge_collection("patents_json", patents)
        grants = merge_collection("grants_json", grants)
        partnerships = merge_collection("partnerships_json", partnerships)
        capex_signals = merge_collection("capex_signals_json", capex_signals)
        filings = merge_collection("filings_json", filings)
        resource_allocation_signals = merge_collection(
            "resource_allocation_signals_json",
            resource_allocation_signals,
        )
        existing_raw = _loads(existing.get("raw_json"), {}) if existing else {}
        raw = {**existing_raw, **(raw or {})}
        now = utc_now()
        columns = (
            "entity_id",
            "entity_type",
            "display_name",
            "canonical_url",
            "canonical_identity",
            "why_tracked",
            "research_topics_json",
            "idea_signatures_json",
            "papers_json",
            "projects_json",
            "collaborators_json",
            "recent_changes_json",
            "unresolved_gaps_json",
            "education_json",
            "employment_json",
            "citations_json",
            "code_repositories_json",
            "talks_json",
            "courses_json",
            "blogs_json",
            "programs_json",
            "people_movements_json",
            "hiring_signals_json",
            "benchmarks_json",
            "releases_json",
            "patents_json",
            "grants_json",
            "partnerships_json",
            "capex_signals_json",
            "filings_json",
            "resource_allocation_signals_json",
            "created_at",
            "updated_at",
            "raw_json",
        )
        values = (
            entity_id,
            entity_type,
            display_name,
            canonical_url,
            0,
            why_tracked,
            _json(research_topics),
            _json(idea_signatures),
            _json(papers),
            _json(projects),
            _json(collaborators),
            _json(recent_changes),
            _json(unresolved_gaps),
            _json(education),
            _json(employment),
            _json(citations),
            _json(code_repositories),
            _json(talks),
            _json(courses),
            _json(blogs),
            _json(programs),
            _json(people_movements),
            _json(hiring_signals),
            _json(benchmarks),
            _json(releases),
            _json(patents),
            _json(grants),
            _json(partnerships),
            _json(capex_signals),
            _json(filings),
            _json(resource_allocation_signals),
            now,
            now,
            _json(raw),
        )
        updates = [
            f"{column}=excluded.{column}"
            for column in columns
            if column not in {"entity_id", "canonical_url", "canonical_identity", "created_at"}
        ]
        updates.insert(
            2,
            "canonical_url=COALESCE(excluded.canonical_url, entity_profiles_v2.canonical_url)",
        )
        statement = (
            f"INSERT INTO entity_profiles_v2 ({', '.join(columns)}) "
            f"VALUES ({', '.join('?' for _ in columns)}) "
            f"ON CONFLICT(entity_id) DO UPDATE SET {', '.join(updates)}"
        )
        with self._transaction() as executor:
            executor.execute(self._sql(statement), values)

    def add_channel(self, channel: ProfileChannel) -> None:
        now = utc_now()
        existing_by_id = self._read_one(
            "SELECT id FROM entity_profile_channels_v2 WHERE id = ?",
            (channel.id,),
        )
        existing_by_identity = self._read_one(
            """
            SELECT id FROM entity_profile_channels_v2
            WHERE entity_id = ? AND channel_type = ? AND url = ?
            """,
            (channel.entity_id, channel.channel_type, channel.url),
        )
        with self._transaction() as executor:
            if existing_by_id is not None:
                identity_id = (
                    str(existing_by_identity["id"])
                    if existing_by_identity is not None
                    else ""
                )
                if identity_id and identity_id != channel.id:
                    executor.execute(
                        self._sql(
                            "DELETE FROM entity_profile_channels_v2 WHERE id = ?"
                        ),
                        (identity_id,),
                    )
                executor.execute(
                    self._sql(
                        """
                        UPDATE entity_profile_channels_v2
                        SET entity_id = ?, channel_type = ?, url = ?, handle = ?,
                            verification_status = ?, evidence_ids_json = ?,
                            updated_at = ?, raw_json = ?
                        WHERE id = ?
                        """
                    ),
                    (
                        channel.entity_id,
                        channel.channel_type,
                        channel.url,
                        channel.handle,
                        channel.verification_status,
                        _json(channel.evidence_ids),
                        now,
                        _json({}),
                        channel.id,
                    ),
                )
                return
            if existing_by_identity is not None:
                executor.execute(
                    self._sql(
                        """
                        UPDATE entity_profile_channels_v2
                        SET handle = ?, verification_status = ?,
                            evidence_ids_json = ?, updated_at = ?, raw_json = ?
                        WHERE id = ?
                        """
                    ),
                    (
                        channel.handle,
                        channel.verification_status,
                        _json(channel.evidence_ids),
                        now,
                        _json({}),
                        str(existing_by_identity["id"]),
                    ),
                )
                return
            executor.execute(
                self._sql(
                    """
                    INSERT INTO entity_profile_channels_v2
                      (id, entity_id, channel_type, url, handle, verification_status,
                       evidence_ids_json, created_at, updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    channel.id,
                    channel.entity_id,
                    channel.channel_type,
                    channel.url,
                    channel.handle,
                    channel.verification_status,
                    _json(channel.evidence_ids),
                    now,
                    now,
                    _json({}),
                ),
            )

    def add_claim(self, claim: ProfileClaim) -> None:
        now = utc_now()
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO entity_profile_claims_v2
                      (id, entity_id, claim_type, claim_value, valid_from, valid_to,
                       confidence, verification_status, evidence_ids_json, created_at,
                       updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      claim_value=excluded.claim_value,
                      valid_from=excluded.valid_from,
                      valid_to=excluded.valid_to,
                      confidence=excluded.confidence,
                      verification_status=excluded.verification_status,
                      evidence_ids_json=excluded.evidence_ids_json,
                      updated_at=excluded.updated_at
                    """
                ),
                (
                    claim.id,
                    claim.entity_id,
                    claim.claim_type,
                    claim.claim_value,
                    claim.valid_from,
                    claim.valid_to,
                    claim.confidence,
                    claim.verification_status,
                    _json(claim.evidence_ids),
                    now,
                    now,
                    _json({}),
                ),
            )

    @staticmethod
    def _channel(row: dict[str, Any]) -> ProfileChannel:
        return ProfileChannel(
            id=str(row["id"]),
            entity_id=str(row["entity_id"]),
            channel_type=str(row["channel_type"]),
            url=str(row["url"]),
            handle=str(row["handle"]) if row.get("handle") is not None else None,
            verification_status=str(row["verification_status"]),
            evidence_ids=tuple(_loads(row.get("evidence_ids_json"), [])),
        )

    @staticmethod
    def _claim(row: dict[str, Any]) -> ProfileClaim:
        return ProfileClaim(
            id=str(row["id"]),
            entity_id=str(row["entity_id"]),
            claim_type=str(row["claim_type"]),
            claim_value=str(row["claim_value"]),
            valid_from=(
                str(row["valid_from"]) if row.get("valid_from") is not None else None
            ),
            valid_to=str(row["valid_to"]) if row.get("valid_to") is not None else None,
            confidence=float(row["confidence"]),
            verification_status=str(row["verification_status"]),
            evidence_ids=tuple(_loads(row.get("evidence_ids_json"), [])),
        )

    def build(
        self,
        entity_id: str,
        *,
        public_only: bool = False,
    ) -> EntityProfile:
        entity = self._read_one(
            "SELECT * FROM entity_profiles_v2 WHERE entity_id = ?",
            (entity_id,),
        )
        if entity is None:
            raise KeyError(entity_id)
        channels = tuple(
            self._channel(row)
            for row in self._read_all(
                """
                SELECT * FROM entity_profile_channels_v2
                WHERE entity_id = ? ORDER BY channel_type, id
                """,
                (entity_id,),
            )
        )
        if public_only:
            channels = tuple(
                channel
                for channel in channels
                if channel.channel_type in self.policy.public_channel_types
            )
        claims = tuple(
            self._claim(row)
            for row in self._read_all(
                """
                SELECT * FROM entity_profile_claims_v2
                WHERE entity_id = ? ORDER BY claim_type, valid_from, id
                """,
                (entity_id,),
            )
        )
        verified_channels = {
            channel.channel_type
            for channel in channels
            if channel.verification_status == "verified" and channel.evidence_ids
        }
        canonical_matches = verified_channels & self.policy.canonical_channel_types
        canonical_identity = "homepage" in canonical_matches and len(
            canonical_matches
        ) >= 2
        affiliation_claims = tuple(
            claim for claim in claims if claim.claim_type == "affiliation"
        )
        precedence = {
            evidence_type: index
            for index, evidence_type in enumerate(
                self.policy.verified_claim_precedence
            )
        }

        def claim_precedence(claim: ProfileClaim) -> int:
            return min(
                (
                    precedence[evidence_type]
                    for evidence_type in precedence
                    if any(
                        evidence_type in evidence_id
                        for evidence_id in claim.evidence_ids
                    )
                ),
                default=len(precedence),
            )

        verified_affiliations = sorted(
            (
                claim
                for claim in affiliation_claims
                if claim.verification_status == "verified"
                and claim.evidence_ids
                and claim.valid_to is None
            ),
            key=lambda claim: (
                claim_precedence(claim),
                -claim.confidence,
                claim.valid_from or "",
            ),
        )
        current_affiliation = (
            verified_affiliations[0].claim_value if verified_affiliations else None
        )
        unresolved = tuple(
            claim
            for claim in claims
            if claim.verification_status != "verified"
            or (
                claim.claim_type == "affiliation"
                and current_affiliation is not None
                and claim.claim_value != current_affiliation
                and claim.valid_to is None
            )
        )
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    UPDATE entity_profiles_v2
                    SET canonical_identity = ?, updated_at = ?
                    WHERE entity_id = ?
                    """
                ),
                (1 if canonical_identity else 0, utc_now(), entity_id),
            )
        stored_gaps = tuple(_loads(entity.get("unresolved_gaps_json"), []))
        required_sections = (
            self.policy.required_person_sections
            if str(entity["entity_type"]) == "person"
            else self.policy.required_lab_sections
        )
        missing_sections = []
        for section in required_sections:
            value = (
                entity.get(section)
                if section in {"why_tracked"}
                else _loads(entity.get(f"{section}_json"), [])
            )
            if not value:
                missing_sections.append(f"required_section_missing:{section}")
        unresolved_gaps = tuple(
            dict.fromkeys((*stored_gaps, *missing_sections))
        )
        return EntityProfile(
            entity_id=entity_id,
            entity_type=str(entity["entity_type"]),
            display_name=str(entity["display_name"]),
            canonical_url=(
                str(entity["canonical_url"])
                if entity.get("canonical_url") is not None
                else None
            ),
            canonical_identity=canonical_identity,
            why_tracked=str(entity["why_tracked"]),
            channels=channels,
            channel_types=tuple(channel.channel_type for channel in channels),
            affiliation_timeline=affiliation_claims,
            current_affiliation=current_affiliation,
            current_affiliation_from_unverified_social_bio=False,
            research_topics=tuple(_loads(entity.get("research_topics_json"), [])),
            idea_signatures=tuple(_loads(entity.get("idea_signatures_json"), [])),
            papers=tuple(_loads(entity.get("papers_json"), [])),
            projects=tuple(_loads(entity.get("projects_json"), [])),
            collaborators=tuple(_loads(entity.get("collaborators_json"), [])),
            recent_changes=tuple(_loads(entity.get("recent_changes_json"), [])),
            unresolved_claims=unresolved,
            unresolved_gaps=unresolved_gaps,
            education=tuple(_loads(entity.get("education_json"), [])),
            employment=tuple(_loads(entity.get("employment_json"), [])),
            citations=tuple(_loads(entity.get("citations_json"), [])),
            code_repositories=tuple(
                _loads(entity.get("code_repositories_json"), [])
            ),
            talks=tuple(_loads(entity.get("talks_json"), [])),
            courses=tuple(_loads(entity.get("courses_json"), [])),
            blogs=tuple(_loads(entity.get("blogs_json"), [])),
            programs=tuple(_loads(entity.get("programs_json"), [])),
            people_movements=tuple(
                _loads(entity.get("people_movements_json"), [])
            ),
            hiring_signals=tuple(_loads(entity.get("hiring_signals_json"), [])),
            benchmarks=tuple(_loads(entity.get("benchmarks_json"), [])),
            releases=tuple(_loads(entity.get("releases_json"), [])),
            patents=tuple(_loads(entity.get("patents_json"), [])),
            grants=tuple(_loads(entity.get("grants_json"), [])),
            partnerships=tuple(_loads(entity.get("partnerships_json"), [])),
            capex_signals=tuple(_loads(entity.get("capex_signals_json"), [])),
            filings=tuple(_loads(entity.get("filings_json"), [])),
            resource_allocation_signals=tuple(
                _loads(entity.get("resource_allocation_signals_json"), [])
            ),
        )

    def export_profile(
        self,
        entity_id: str,
        *,
        public_only: bool = False,
    ) -> dict[str, Any]:
        return asdict(self.build(entity_id, public_only=public_only))
