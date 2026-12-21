"""Pydantic V2 API JSON Contracts for Collector V2, Local Clipper, and Stream/Sources V2."""
from __future__ import annotations

from typing import Annotated, Any, Literal
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, StringConstraints

ChannelStatusV2 = Literal["verified", "unverified", "blocked"]
ChannelKindV2 = Literal[
    "rss", "atom", "arxiv", "github_release", "openalex",
    "website", "blog", "scholar", "social", "clip_origin",
]
RefreshableChannelKind = Literal["rss", "atom", "arxiv", "github_release", "openalex"]
StreamTrackV2 = Literal[
    "trusted_primary",
    "breaking_cross_source",
    "learning_course",
    "exploration_counterexample",
]
InteractionActionV2 = Literal[
    "save", "unsave", "annotate", "boost", "mute", "skip", "follow", "unfollow"
]


class SourceChannelV2Model(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    entityId: str
    entityName: str
    channelKind: ChannelKindV2
    sourceRole: str
    url: str
    canonicalUrl: str
    channelStatus: ChannelStatusV2
    captureMode: str
    verificationStatus: Literal["verified_identity", "unverified", "snapshot_only"]
    etag: str | None = None
    lastModified: str | None = None
    lastCheckedAt: str | None = None
    lastError: str | None = None
    note: str | None = None
    documentCount: int = 0


class SourcesV2Response(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schemaVersion: str
    channels: list[SourceChannelV2Model]
    counts: dict[str, int]


class RefreshV2Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channelIds: list[str] | None = Field(default=None, max_length=30)
    kinds: list[RefreshableChannelKind] | None = Field(default=None, max_length=10)
    maxPerChannel: int = Field(default=5, ge=1, le=20)


class RevisedVersionNotice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documentId: str
    canonicalUrl: str
    title: str
    fromVersion: int
    toVersion: int
    versionId: str
    diffSummary: str


class ChannelRefreshResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channelId: str
    channelKind: str
    status: Literal["ok", "not_modified", "rate_limited", "blocked", "skipped", "error"]
    channelStatus: ChannelStatusV2
    fetched: int = 0
    revised: int = 0
    unchanged: int = 0
    proposalsCreated: int = 0
    error: str | None = None


class RefreshReceiptV2(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runId: str
    checkedAt: str
    newDocuments: int
    updatedVersions: list[RevisedVersionNotice]
    skippedUnchanged: int
    proposalsCreated: int
    channelResults: list[ChannelRefreshResult]


class ClipIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: HttpUrl
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120_000)]
    platform: Literal["zhihu", "x", "wechat", "web", "other"] = "other"
    author: str | None = Field(default=None, max_length=160)
    tags: list[str] = Field(default_factory=list, max_length=20)


class ExtractedPublicLinkModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    kind: str
    alreadyInLibrary: bool


class MentionedEntityModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entityId: str
    name: str
    matchReason: str


class ClipIngestReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    documentId: str
    canonicalUrl: str
    versionId: str
    versionNum: int
    dedupStatus: Literal["created", "revised", "unchanged"]
    diffSummary: str | None = None
    privacyScope: Literal["private"] = "private"
    externalModelAllowed: Literal[False] = False
    extractedPublicLinks: list[ExtractedPublicLinkModel]
    mentionedEntities: list[MentionedEntityModel]


class InteractionV2Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: InteractionActionV2
    documentId: str | None = Field(default=None, max_length=120)
    versionId: str | None = Field(default=None, max_length=160)
    entityId: str | None = Field(default=None, max_length=120)
    snapshotId: str | None = Field(default=None, max_length=120)
    context: dict[str, Any] = Field(default_factory=dict)


class InteractionV2Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    interactionId: str
    action: InteractionActionV2
    documentId: str | None = None
    versionId: str | None = None
    entityId: str | None = None
    createdAt: str
    totalInteractions: int
    rerankerReadyThreshold: int
    rerankerReady: bool


class PassageAnchorV2Request(BaseModel):
    model_config = ConfigDict(extra="forbid")
    versionId: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    contentSha256: Annotated[str, StringConstraints(strip_whitespace=True, min_length=64, max_length=64)]
    blockId: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    startUtf16: int = Field(ge=0)
    endUtf16: int = Field(gt=0)
    quoteText: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]
    note: str | None = Field(default=None, max_length=4000)
