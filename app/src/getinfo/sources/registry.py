from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterator, Sequence
from urllib.parse import urlsplit

from getinfo.source_documents.reader import PrivateDocumentReader, RawAccessGrant
from getinfo.source_documents.repository import SourceDocumentRepository
from getinfo.sources.capture_policy import CapturePolicy
from getinfo.sources.coverage import build_coverage_report
from getinfo.sources.discovery import discover_candidates
from getinfo.sources.models import (
    CaptureReceipt,
    Channel,
    CoverageReport,
    DiscoveredCandidate,
    DiscoveryBudget,
    EntityProfile,
    EntityRef,
    EvidenceGraph,
    IdentityEvidence,
    ProfileChannel,
    ReconciledIdentity,
    Source,
    SourceAdmissionDecision,
    SourceCandidate,
    SourceQualityVector,
)
from getinfo.sources.profiles import ProfilePolicy, ProfileService
from getinfo.sources.quality import QualityPolicy, evaluate_source_candidate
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


def _quality(value: dict[str, Any]) -> SourceQualityVector:
    return SourceQualityVector(
        **{
            name: float(value[name])
            for name in SourceQualityVector.__dataclass_fields__
        }
    )


def _identity(value: dict[str, Any]) -> ReconciledIdentity:
    return ReconciledIdentity(
        identity_key=str(value["identity_key"]),
        canonical_url=str(value["canonical_url"]),
        verified=bool(value["verified"]),
        independent_evidence_count=int(value["independent_evidence_count"]),
        evidence_ids=tuple(value.get("evidence_ids", [])),
        conflicts=tuple(value.get("conflicts", [])),
    )


def _admission(value: dict[str, Any]) -> SourceAdmissionDecision:
    return SourceAdmissionDecision(
        source_id=str(value["source_id"]),
        target_status=str(value["target_status"]),
        trust_ceiling=str(value["trust_ceiling"]),
        quality=_quality(value["quality"]),
        blockers=tuple(value.get("blockers", [])),
        reasons=tuple(value.get("reasons", [])),
        identity=_identity(value["identity"]),
    )


class SourceUniverseRepository:
    def __init__(self, connection: Any, *, dialect: str) -> None:
        if dialect not in {"sqlite", "postgres"}:
            raise ValueError("dialect must be sqlite or postgres")
        self.connection = connection
        self.dialect = dialect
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

    @staticmethod
    def _source(row: dict[str, Any]) -> Source:
        quality = _quality(_loads(row["quality_json"], {}))
        admission = _admission(_loads(row["admission_json"], {}))
        return Source(
            id=str(row["id"]),
            display_name=str(row["display_name"]),
            source_type=str(row["source_type"]),
            canonical_url=str(row["canonical_url"]),
            identity_key=str(row["identity_key"]),
            lifecycle_status=str(row["lifecycle_status"]),
            trust_ceiling=str(row["trust_ceiling"]),
            privacy_scope=str(row["privacy_scope"]),
            quality=quality,
            admission=admission,
            parent_entity_id=(
                str(row["parent_entity_id"])
                if row.get("parent_entity_id") is not None
                else None
            ),
            created_at=str(row["created_at"]),
            updated_at=str(row["updated_at"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    @staticmethod
    def _channel(row: dict[str, Any]) -> Channel:
        return Channel(
            id=str(row["id"]),
            source_id=str(row["source_id"]),
            channel_type=str(row["channel_type"]),
            canonical_url=str(row["canonical_url"]),
            platform=str(row["platform"]),
            handle=str(row["handle"]) if row.get("handle") is not None else None,
            verification_status=str(row["verification_status"]),
            capture_method=(
                str(row["capture_method"])
                if row.get("capture_method") is not None
                else None
            ),
            privacy_scope=str(row["privacy_scope"]),
            raw=_loads(row.get("raw_json"), {}),
        )

    def get(self, source_id: str) -> Source:
        row = self._read_one(
            "SELECT * FROM source_universe_sources WHERE id = ?",
            (source_id,),
        )
        if row is None:
            alias = self._read_one(
                """
                SELECT canonical_source_id FROM source_identity_aliases_v2
                WHERE alias_source_id = ?
                """,
                (source_id,),
            )
            if alias is None:
                raise KeyError(source_id)
            row = self._read_one(
                "SELECT * FROM source_universe_sources WHERE id = ?",
                (alias["canonical_source_id"],),
            )
            if row is None:
                raise RuntimeError("source alias points to a missing canonical source")
        return self._source(row)

    def get_optional(self, source_id: str) -> Source | None:
        try:
            return self.get(source_id)
        except KeyError:
            return None

    def list_sources(self) -> list[Source]:
        return [
            self._source(row)
            for row in self._read_all(
                "SELECT * FROM source_universe_sources ORDER BY source_type, id"
            )
        ]

    def list_channels(self, source_id: str | None = None) -> list[Channel]:
        if source_id is None:
            rows = self._read_all(
                "SELECT * FROM source_universe_channels ORDER BY source_id, channel_type"
            )
        else:
            rows = self._read_all(
                """
                SELECT * FROM source_universe_channels
                WHERE source_id = ? ORDER BY channel_type, id
                """,
                (source_id,),
            )
        return [self._channel(row) for row in rows]

    def save_admission(
        self,
        candidate: SourceCandidate,
        decision: SourceAdmissionDecision,
        refresh_policy: dict[str, Any],
        *,
        policy_version: str,
    ) -> Source:
        now = utc_now()
        existing = self.get_optional(candidate.id)
        created_at = existing.created_at if existing is not None else now
        identity_match = self._read_one(
            "SELECT * FROM source_universe_sources WHERE identity_key = ?",
            (decision.identity.identity_key,),
        )
        if identity_match is not None and str(identity_match["id"]) != candidate.id:
            canonical_source_id = str(identity_match["id"])
            with self._transaction() as executor:
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO source_identity_aliases_v2
                          (alias_source_id, canonical_source_id, identity_key, reason,
                           created_at, updated_at, raw_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(alias_source_id) DO UPDATE SET
                          canonical_source_id=excluded.canonical_source_id,
                          identity_key=excluded.identity_key,
                          reason=excluded.reason,
                          updated_at=excluded.updated_at,
                          raw_json=excluded.raw_json
                        """
                    ),
                    (
                        candidate.id,
                        canonical_source_id,
                        decision.identity.identity_key,
                        "same canonical identity imported under another source id",
                        now,
                        now,
                        _json(
                            {
                                "display_name": candidate.display_name,
                                "source_type": candidate.source_type,
                                "canonical_url": candidate.canonical_url,
                                "candidate_raw": candidate.raw,
                            }
                        ),
                    ),
                )
            return self.get(canonical_source_id)
        raw = {
            "candidate_raw": dict(candidate.raw),
            "popularity": dict(candidate.popularity),
            "quality_overrides": dict(candidate.quality_overrides),
            "refresh_policy": dict(refresh_policy),
            "capture_count": len(candidate.capture_receipts),
            "successful_capture_count": sum(
                receipt.success for receipt in candidate.capture_receipts
            ),
            "first_capture_at": (
                min(receipt.captured_at for receipt in candidate.capture_receipts)
                if candidate.capture_receipts
                else None
            ),
            "last_successful_capture_at": max(
                (
                    receipt.captured_at
                    for receipt in candidate.capture_receipts
                    if receipt.success
                ),
                default=None,
            ),
        }
        parsed = urlsplit(decision.identity.canonical_url)
        platform = parsed.hostname or "web"
        channel_type = {
            "x_account": "x",
            "personal_x": "x",
            "personal_x_private": "x",
            "zhihu_account": "zhihu",
            "personal_homepage": "homepage",
            "google_scholar": "google_scholar",
            "github_profile": "github",
            "linkedin_profile": "linkedin",
            "personal_blog": "blog",
        }.get(candidate.source_type, candidate.source_type)
        channel_id = "source_channel_" + hashlib.sha256(
            f"{candidate.id}\0{channel_type}\0{decision.identity.canonical_url}".encode(
                "utf-8"
            )
        ).hexdigest()[:32]
        assessment_id = f"source_quality_{uuid.uuid4().hex}"
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_universe_sources
                      (id, identity_key, display_name, source_type, canonical_url,
                       lifecycle_status, trust_ceiling, parent_entity_id, privacy_scope,
                       quality_json, admission_json, refresh_policy_json, created_at,
                       updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      identity_key=excluded.identity_key,
                      display_name=excluded.display_name,
                      source_type=excluded.source_type,
                      canonical_url=excluded.canonical_url,
                      lifecycle_status=excluded.lifecycle_status,
                      trust_ceiling=excluded.trust_ceiling,
                      parent_entity_id=excluded.parent_entity_id,
                      privacy_scope=excluded.privacy_scope,
                      quality_json=excluded.quality_json,
                      admission_json=excluded.admission_json,
                      refresh_policy_json=excluded.refresh_policy_json,
                      updated_at=excluded.updated_at,
                      raw_json=excluded.raw_json
                    """
                ),
                (
                    candidate.id,
                    decision.identity.identity_key,
                    candidate.display_name,
                    candidate.source_type,
                    decision.identity.canonical_url,
                    decision.target_status,
                    decision.trust_ceiling,
                    candidate.parent_entity_id,
                    candidate.privacy_scope,
                    _json(asdict(decision.quality)),
                    _json(asdict(decision)),
                    _json(refresh_policy),
                    created_at,
                    now,
                    _json(raw),
                ),
            )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_universe_channels
                      (id, source_id, channel_type, canonical_url, platform, handle,
                       verification_status, capture_method, privacy_scope, created_at,
                       updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      canonical_url=excluded.canonical_url,
                      platform=excluded.platform,
                      verification_status=excluded.verification_status,
                      privacy_scope=excluded.privacy_scope,
                      updated_at=excluded.updated_at
                    """
                ),
                (
                    channel_id,
                    candidate.id,
                    channel_type,
                    decision.identity.canonical_url,
                    platform,
                    "verified" if decision.identity.verified else "probation",
                    candidate.privacy_scope,
                    created_at,
                    now,
                    _json({}),
                ),
            )
            for evidence in candidate.identity_evidence:
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO source_identity_evidence
                          (id, source_id, evidence_type, source_url, claim_text,
                           confidence, verified, independent, observed_at, raw_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO UPDATE SET
                          confidence=excluded.confidence,
                          verified=excluded.verified,
                          independent=excluded.independent,
                          observed_at=excluded.observed_at
                        """
                    ),
                    (
                        evidence.id,
                        candidate.id,
                        evidence.evidence_type,
                        evidence.source_url,
                        evidence.claim,
                        evidence.confidence,
                        1 if evidence.verified else 0,
                        1 if evidence.independent else 0,
                        now,
                        _json({}),
                    ),
                )
            for receipt in candidate.capture_receipts:
                executor.execute(
                    self._sql(
                        """
                        INSERT INTO source_capture_receipts_v2
                          (id, source_id, success, captured_at, method, content_sha256,
                           body_bytes, status_code, error_type, privacy_scope, raw_json)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(id) DO NOTHING
                        """
                    ),
                    (
                        receipt.id,
                        candidate.id,
                        1 if receipt.success else 0,
                        receipt.captured_at,
                        receipt.method,
                        receipt.content_sha256,
                        receipt.body_bytes,
                        receipt.status_code,
                        receipt.error_type,
                        receipt.privacy_scope,
                        _json({}),
                    ),
                )
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_quality_assessments
                      (id, source_id, policy_version, quality_json, admission_json,
                       assessed_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    assessment_id,
                    candidate.id,
                    policy_version,
                    _json(asdict(decision.quality)),
                    _json(asdict(decision)),
                    now,
                ),
            )
        return self.get(candidate.id)

    def count_identity_evidence(self, source_id: str) -> int:
        source_id = self.get(source_id).id
        row = self._read_one(
            "SELECT COUNT(*) AS count FROM source_identity_evidence WHERE source_id = ?",
            (source_id,),
        )
        return int(row["count"] if row else 0)

    def count_capture_receipts(self, source_id: str) -> int:
        source_id = self.get(source_id).id
        row = self._read_one(
            "SELECT COUNT(*) AS count FROM source_capture_receipts_v2 WHERE source_id = ?",
            (source_id,),
        )
        return int(row["count"] if row else 0)

    def count_identity_aliases(self) -> int:
        row = self._read_one(
            "SELECT COUNT(*) AS count FROM source_identity_aliases_v2"
        )
        return int(row["count"] if row else 0)

    def latest_quality_assessment(self, source_id: str) -> dict[str, Any] | None:
        row = self._read_one(
            """
            SELECT * FROM source_quality_assessments
            WHERE source_id = ? ORDER BY assessed_at DESC, id DESC LIMIT 1
            """,
            (source_id,),
        )
        if row is None:
            return None
        row["quality"] = _loads(row.pop("quality_json"), {})
        row["admission"] = _loads(row.pop("admission_json"), {})
        return row

    def candidate(self, source_id: str) -> SourceCandidate:
        source = self.get(source_id)
        canonical_source_id = source.id
        evidence_rows = self._read_all(
            "SELECT * FROM source_identity_evidence WHERE source_id = ? ORDER BY id",
            (canonical_source_id,),
        )
        receipt_rows = self._read_all(
            """
            SELECT * FROM source_capture_receipts_v2
            WHERE source_id = ? ORDER BY captured_at, id
            """,
            (canonical_source_id,),
        )
        return SourceCandidate(
            id=source.id,
            display_name=source.display_name,
            source_type=source.source_type,
            canonical_url=source.canonical_url,
            identity_evidence=tuple(
                IdentityEvidence(
                    id=str(row["id"]),
                    evidence_type=str(row["evidence_type"]),
                    source_url=str(row["source_url"]),
                    claim=str(row["claim_text"]),
                    confidence=float(row["confidence"]),
                    verified=bool(row["verified"]),
                    independent=bool(row["independent"]),
                )
                for row in evidence_rows
            ),
            capture_receipts=tuple(
                CaptureReceipt(
                    id=str(row["id"]),
                    success=bool(row["success"]),
                    captured_at=str(row["captured_at"]),
                    method=str(row["method"]),
                    content_sha256=(
                        str(row["content_sha256"])
                        if row.get("content_sha256") is not None
                        else None
                    ),
                    body_bytes=int(row["body_bytes"]),
                    status_code=(
                        int(row["status_code"])
                        if row.get("status_code") is not None
                        else None
                    ),
                    error_type=(
                        str(row["error_type"])
                        if row.get("error_type") is not None
                        else None
                    ),
                    privacy_scope=str(row["privacy_scope"]),
                )
                for row in receipt_rows
            ),
            quality_overrides=dict(source.raw.get("quality_overrides", {})),
            popularity=dict(source.raw.get("popularity", {})),
            parent_entity_id=source.parent_entity_id,
            privacy_scope=source.privacy_scope,
            raw=dict(source.raw.get("candidate_raw", {})),
        )

    def add_discovery_candidate(self, candidate: DiscoveredCandidate) -> None:
        now = utc_now()
        candidate_id = "source_discovery_" + hashlib.sha256(
            (
                f"{candidate.parent_entity_id}\0{candidate.entity.id}\0"
                f"{candidate.edge_type}"
            ).encode("utf-8")
        ).hexdigest()[:32]
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_discovery_candidates_v2
                      (id, parent_entity_id, target_entity_id, target_entity_type,
                       display_name, edge_type, discovery_path_json, evidence_ids_json,
                       source_url, expected_information_gain, source_gap_served, cost,
                       trust_ceiling, status, created_at, updated_at, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET
                      evidence_ids_json=excluded.evidence_ids_json,
                      source_url=excluded.source_url,
                      expected_information_gain=excluded.expected_information_gain,
                      source_gap_served=excluded.source_gap_served,
                      cost=excluded.cost,
                      updated_at=excluded.updated_at
                    """
                ),
                (
                    candidate_id,
                    candidate.parent_entity_id,
                    candidate.entity.id,
                    candidate.entity.entity_type,
                    candidate.entity.display_name,
                    candidate.edge_type,
                    _json(candidate.discovery_path),
                    _json(candidate.evidence_ids),
                    candidate.source_url,
                    candidate.expected_information_gain,
                    candidate.source_gap_served,
                    candidate.cost,
                    candidate.trust_ceiling,
                    candidate.status,
                    now,
                    now,
                    _json({}),
                ),
            )

    def list_discovery_candidates(
        self,
        *,
        status: str,
    ) -> list[DiscoveredCandidate]:
        rows = self._read_all(
            """
            SELECT * FROM source_discovery_candidates_v2
            WHERE status = ? ORDER BY expected_information_gain DESC, id
            """,
            (status,),
        )
        return [
            DiscoveredCandidate(
                entity=EntityRef(
                    id=str(row["target_entity_id"]),
                    entity_type=str(row["target_entity_type"]),
                    display_name=str(row["display_name"]),
                ),
                status=str(row["status"]),
                discovery_path=tuple(_loads(row["discovery_path_json"], [])),
                parent_entity_id=str(row["parent_entity_id"]),
                edge_type=str(row["edge_type"]),
                evidence_ids=tuple(_loads(row["evidence_ids_json"], [])),
                source_url=str(row["source_url"]),
                expected_information_gain=float(row["expected_information_gain"]),
                source_gap_served=str(row["source_gap_served"]),
                cost=int(row["cost"]),
                trust_ceiling=str(row["trust_ceiling"]),
            )
            for row in rows
        ]

    def store_coverage(self, report: CoverageReport) -> None:
        snapshot_id = f"source_coverage_{uuid.uuid4().hex}"
        with self._transaction() as executor:
            executor.execute(
                self._sql(
                    """
                    INSERT INTO source_coverage_snapshots_v2
                      (id, generated_at, source_count, active_count, dimensions_json,
                       gaps_json, stale_source_ids_json, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """
                ),
                (
                    snapshot_id,
                    report.generated_at,
                    report.source_count,
                    report.active_count,
                    _json(report.dimensions),
                    _json([asdict(gap) for gap in report.gaps]),
                    _json(report.stale_source_ids),
                    _json({}),
                ),
            )


class SourceUniverseService:
    def __init__(
        self,
        connection: Any,
        *,
        dialect: str,
        object_root: str | Path,
        quality_policy: QualityPolicy | None = None,
        capture_policy: CapturePolicy | None = None,
        profile_policy: ProfilePolicy | None = None,
    ) -> None:
        self.registry = SourceUniverseRepository(connection, dialect=dialect)
        self.documents = SourceDocumentRepository(
            connection,
            object_root=object_root,
            dialect=dialect,
        )
        self.reader = PrivateDocumentReader(self.documents)
        self.profiles = ProfileService(
            connection,
            dialect=dialect,
            policy=profile_policy,
        )
        self.quality_policy = quality_policy or QualityPolicy.defaults()
        self.capture_policy = capture_policy or CapturePolicy.defaults()

    @classmethod
    def from_repo_config(
        cls,
        connection: Any,
        *,
        dialect: str,
        object_root: str | Path,
        repo_root: str | Path,
    ) -> "SourceUniverseService":
        root = Path(repo_root).expanduser().resolve()
        return cls(
            connection,
            dialect=dialect,
            object_root=object_root,
            quality_policy=QualityPolicy.from_path(
                root / "config" / "source-quality-policy.yaml"
            ),
            capture_policy=CapturePolicy.from_path(
                root / "config" / "capture-policy.yaml"
            ),
            profile_policy=ProfilePolicy.from_path(
                root / "config" / "profile-policy.yaml"
            ),
        )

    @staticmethod
    def _seed_url(seed: dict[str, Any]) -> str:
        if seed.get("canonical_url") or seed.get("url"):
            return str(seed.get("canonical_url") or seed.get("url"))
        platform = str(seed.get("platform") or "")
        handle = seed.get("handle")
        if platform == "x" and handle:
            return f"https://x.com/{str(handle).lstrip('@')}"
        return f"getinfo://source/{seed['id']}"

    def seed_from_config(
        self,
        config_path: str | Path,
        *,
        repo_root: str | Path,
    ) -> dict[str, Any]:
        root = Path(repo_root).expanduser().resolve()
        config = load_data(Path(config_path))
        source_seeds: dict[str, dict[str, Any]] = {}
        people: dict[str, dict[str, Any]] = {}
        duplicate_source_ids = 0

        def merge_source(seed: dict[str, Any], metadata: dict[str, Any]) -> None:
            nonlocal duplicate_source_ids
            source_id = str(seed["id"])
            if source_id in source_seeds:
                duplicate_source_ids += 1
            source_seeds[source_id] = {
                **source_seeds.get(source_id, {}),
                **seed,
                "_import_metadata": {
                    **source_seeds.get(source_id, {}).get("_import_metadata", {}),
                    **metadata,
                },
            }

        for import_spec in config.get("imports", []):
            kind = str(import_spec["kind"])
            imported = load_data(root / str(import_spec["path"]))
            if kind == "source_registry":
                for seed in imported.get("sources", []):
                    if isinstance(seed, dict) and seed.get("id"):
                        merge_source(seed, {"import_kind": kind})
            elif kind == "broad_source_universe":
                for domain in imported.get("domains", []):
                    if not isinstance(domain, dict):
                        continue
                    for family in domain.get("families", []):
                        if not isinstance(family, dict):
                            continue
                        for seed in family.get("seed_sources", []):
                            if isinstance(seed, dict) and seed.get("id"):
                                merge_source(
                                    seed,
                                    {
                                        "import_kind": kind,
                                        "domain": domain.get("id"),
                                        "source_family": family.get("id"),
                                        "priority": family.get("priority")
                                        or domain.get("priority")
                                        or "p1",
                                    },
                                )
            elif kind == "people_registry":
                people.update(
                    {
                        str(person["id"]): person
                        for person in imported.get("people", [])
                        if isinstance(person, dict) and person.get("id")
                    }
                )
            else:
                raise ValueError(f"unsupported source-universe import kind: {kind}")

        for seed in config.get("canonical_sources", []):
            if isinstance(seed, dict) and seed.get("id"):
                merge_source(seed, {"import_kind": "canonical_override"})

        failed: list[dict[str, str]] = []
        admitted_ids: list[str] = []
        for source_id, seed in sorted(source_seeds.items()):
            metadata = dict(seed.get("_import_metadata", {}))
            raw = {
                **metadata,
                "priority": seed.get("priority")
                or metadata.get("priority")
                or "p1",
                "language": seed.get("language") or "unknown",
                "geography": seed.get("geography") or "unknown",
                "legacy_status": seed.get("status") or "candidate",
                "legacy_tier": seed.get("tier"),
                "collector": seed.get("collector"),
                "branch": seed.get("branch", []),
            }
            evidence = tuple(
                IdentityEvidence(
                    id=str(item["id"]),
                    evidence_type=str(item["evidence_type"]),
                    source_url=str(item["source_url"]),
                    claim=str(item["claim"]),
                    confidence=float(item["confidence"]),
                    verified=bool(item["verified"]),
                    independent=bool(item["independent"]),
                )
                for item in seed.get("identity_evidence", [])
                if isinstance(item, dict)
            )
            if not evidence and str(seed.get("platform")) == "x":
                evidence = (
                    IdentityEvidence(
                        id=f"legacy_social_identity_{source_id}",
                        evidence_type="self_claimed_social_bio",
                        source_url=self._seed_url(seed),
                        claim="Legacy social channel awaiting cross-source identity verification.",
                        confidence=0.35,
                        verified=False,
                        independent=False,
                    ),
                )
            try:
                self.admit(
                    SourceCandidate(
                        id=source_id,
                        display_name=str(
                            seed.get("display_name") or seed.get("name") or source_id
                        ),
                        source_type=str(
                            seed.get("source_type")
                            or seed.get("type")
                            or "source_candidate"
                        ),
                        canonical_url=self._seed_url(seed),
                        identity_evidence=evidence,
                        parent_entity_id=(
                            str(seed["parent_person_id"])
                            if seed.get("parent_person_id")
                            else None
                        ),
                        privacy_scope=str(
                            seed.get("privacy_scope")
                            or seed.get("privacy", {}).get("visibility")
                            or "public"
                        ),
                        raw=raw,
                    )
                )
                admitted_ids.append(source_id)
            except Exception as exc:
                failed.append(
                    {
                        "source_id": source_id,
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                )

        for person_id, person in sorted(people.items()):
            self.profiles.register_entity(
                entity_id=person_id,
                entity_type="person",
                display_name=str(person.get("display_name") or person_id),
                canonical_url=None,
                why_tracked=str(
                    person.get("watch_reason")
                    or person.get("notes")
                    or "Legacy tracked person awaiting profile expansion."
                ),
                research_topics=tuple(person.get("primary_branch", [])),
                raw={"legacy_person": person},
            )
            handles = person.get("handles", {})
            if isinstance(handles, dict):
                for platform, handle in handles.items():
                    if not handle:
                        continue
                    url = (
                        f"https://x.com/{str(handle).lstrip('@')}"
                        if platform == "x"
                        else f"getinfo://profile/{platform}/{handle}"
                    )
                    self.profiles.add_channel(
                        ProfileChannel(
                            id=f"profile_channel_{person_id}_{platform}",
                            entity_id=person_id,
                            channel_type=str(platform),
                            url=url,
                            handle=str(handle),
                            verification_status="probation",
                            evidence_ids=(f"legacy_people_registry:{person_id}",),
                        )
                    )

        profile_channel_types = {
            "personal_homepage": "homepage",
            "google_scholar": "google_scholar",
            "github_profile": "github",
            "personal_x": "x",
            "personal_blog": "blog",
            "linkedin_profile": "linkedin",
            "youtube_channel": "youtube",
        }
        for source_id, seed in sorted(source_seeds.items()):
            person_id = seed.get("parent_person_id")
            if not person_id or str(person_id) not in people:
                continue
            source_type = str(seed.get("source_type") or seed.get("type") or "")
            channel_type = profile_channel_types.get(
                source_type,
                str(seed.get("platform") or source_type or "web"),
            )
            canonical_source = self.registry.get_optional(source_id)
            self.profiles.add_channel(
                ProfileChannel(
                    id=f"profile_channel_{person_id}_{source_id}",
                    entity_id=str(person_id),
                    channel_type=channel_type,
                    url=(
                        canonical_source.canonical_url
                        if canonical_source is not None
                        else self._seed_url(seed)
                    ),
                    handle=(str(seed["handle"]) if seed.get("handle") else None),
                    verification_status=(
                        "verified"
                        if canonical_source is not None
                        and canonical_source.admission.identity.verified
                        else "probation"
                    ),
                    evidence_ids=(f"legacy_source_registry:{source_id}",),
                )
            )

        return {
            "status": "pass" if not failed else "partial",
            "source_candidate_count": len(source_seeds),
            "admitted_source_count": len(admitted_ids),
            "profile_candidate_count": len(people),
            "duplicate_source_ids": duplicate_source_ids,
            "identity_alias_count": self.registry.count_identity_aliases(),
            "failed": len(failed),
            "failures": failed,
        }

    def evaluate(self, candidate: SourceCandidate) -> SourceAdmissionDecision:
        return evaluate_source_candidate(candidate, self.quality_policy)

    def admit(self, candidate: SourceCandidate) -> Source:
        decision = self.evaluate(candidate)
        priority = str(candidate.raw.get("priority") or "p1")
        schedule = self.capture_policy.schedule(
            source_type=candidate.source_type,
            priority=priority,
            capture_health=decision.quality.capture_health,
            changed_recently=bool(candidate.raw.get("changed_recently", False)),
        )
        return self.registry.save_admission(
            candidate,
            decision,
            asdict(schedule),
            policy_version=self.quality_policy.policy_version,
        )

    def refresh(
        self,
        source_id: str,
        receipt: CaptureReceipt,
        *,
        runtime_profile: str = "local_dev",
    ) -> Source:
        candidate = self.registry.candidate(source_id)
        if not self.capture_policy.allows_runtime(
            privacy_scope=candidate.privacy_scope,
            runtime_profile=runtime_profile,
        ):
            raise PermissionError(
                "private source capture is blocked by the runtime policy"
            )
        existing = next(
            (
                item
                for item in candidate.capture_receipts
                if item.id == receipt.id
            ),
            None,
        )
        if existing is not None:
            if existing != receipt:
                raise ValueError(
                    f"immutable capture receipt cannot be replaced: {receipt.id}"
                )
            return self.registry.get(candidate.id)
        receipts = (*candidate.capture_receipts, receipt)
        return self.admit(
            SourceCandidate(
                id=candidate.id,
                display_name=candidate.display_name,
                source_type=candidate.source_type,
                canonical_url=candidate.canonical_url,
                identity_evidence=candidate.identity_evidence,
                capture_receipts=receipts,
                quality_overrides=candidate.quality_overrides,
                popularity=candidate.popularity,
                parent_entity_id=candidate.parent_entity_id,
                privacy_scope=candidate.privacy_scope,
                raw=candidate.raw,
            )
        )

    def discover(
        self,
        seed: EntityRef,
        graph: EvidenceGraph,
        budget: DiscoveryBudget,
    ) -> list[DiscoveredCandidate]:
        candidates = discover_candidates(seed, graph, budget)
        for candidate in candidates:
            self.registry.add_discovery_candidate(candidate)
        return candidates

    def coverage(self) -> CoverageReport:
        report = build_coverage_report(
            self.registry.list_sources(),
            self.registry.list_channels(),
            stale_after_intervals=self.capture_policy.stale_after_intervals,
        )
        self.registry.store_coverage(report)
        return report

    def profile(self, entity_id: str) -> EntityProfile:
        return self.profiles.build(entity_id)

    def reader_document(
        self,
        document_id: str,
        *,
        include_raw: bool = False,
        raw_access_grant: RawAccessGrant | None = None,
    ):
        return self.reader.read(
            document_id,
            include_raw=include_raw,
            raw_access_grant=raw_access_grant,
        )
