from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any


PUBLIC_SOURCE_WORD_LIMIT = 25


@dataclass(frozen=True)
class SourceReadingPolicy:
    privacy_scope: str
    private_full_text_reading: bool
    source_complete: bool
    expected_segment_count: int | None

    @property
    def allows_private_full_text(self) -> bool:
        return self.privacy_scope.startswith("private") and self.private_full_text_reading


def _quotes(dossier: dict[str, Any]) -> list[dict[str, Any]]:
    bundle = dossier.get("evidence_quotes")
    raw_quotes = bundle.get("quotes") if isinstance(bundle, dict) else None
    if not isinstance(raw_quotes, list):
        return []
    return [quote for quote in raw_quotes if isinstance(quote, dict)]


def source_reading_policy(dossier: dict[str, Any]) -> SourceReadingPolicy:
    quotes = _quotes(dossier)
    raw_policy = dossier.get("source_reading_policy")
    policy = raw_policy if isinstance(raw_policy, dict) else {}
    if isinstance(raw_policy, dict) and "expected_segment_count" not in policy:
        expected = None
    else:
        try:
            expected = int(policy.get("expected_segment_count", len(quotes)))
        except (TypeError, ValueError):
            expected = None
        if expected is not None:
            expected = max(len(quotes), expected, 0)
    return SourceReadingPolicy(
        privacy_scope=str(policy.get("privacy_scope") or "public").strip().lower(),
        private_full_text_reading=policy.get("private_full_text_reading") is True,
        source_complete=policy.get("source_complete", True) is True,
        expected_segment_count=expected,
    )


def validate_source_reading(dossier: dict[str, Any]) -> list[str]:
    bundle = dossier.get("evidence_quotes")
    raw_quotes = bundle.get("quotes") if isinstance(bundle, dict) else None
    if not isinstance(raw_quotes, list) or not raw_quotes:
        return ["evidence_quotes:missing_quotes"]

    gaps: list[str] = []
    total_words = 0
    for index, quote in enumerate(raw_quotes):
        if not isinstance(quote, dict):
            gaps.append(f"evidence_quotes[{index}]:invalid_item")
            continue
        total_words += len(str(quote.get("quote") or "").split())
        for field in (
            "quote",
            "thread_role",
            "translation_zh",
            "context_zh",
            "locator",
            "canonical_source_url",
            "evidence_id",
        ):
            if not str(quote.get(field) or "").strip():
                gaps.append(f"evidence_quotes[{index}]:missing_{field}")

    policy = source_reading_policy(dossier)
    if total_words > PUBLIC_SOURCE_WORD_LIMIT and not policy.allows_private_full_text:
        gaps.append("evidence_quotes:source_word_limit_exceeded")
    return sorted(set(gaps))


def source_reading_manifest(dossier: dict[str, Any]) -> dict[str, Any]:
    quotes = _quotes(dossier)
    policy = source_reading_policy(dossier)
    captured = len(quotes)
    missing = (
        max(0, policy.expected_segment_count - captured)
        if policy.expected_segment_count is not None
        else None
    )
    complete = policy.source_complete and missing in {0, None}
    diagnostics = validate_source_reading(dossier)
    repair_request = None
    if not complete:
        repair_request = {
            "task_type": "source_reading.repair",
            "missing_segment_count": missing,
            "requirements": [
                "retrieve exact source text",
                "preserve canonical URL and locator",
                "translate each verified segment into Chinese",
                "never reconstruct wording from a summary or model memory",
            ],
        }
    return {
        "status": "complete" if complete and not diagnostics else "partial",
        "privacy_scope": policy.privacy_scope,
        "private_full_text_reading": policy.allows_private_full_text,
        "source_complete": complete,
        "captured_segment_count": captured,
        "expected_segment_count": policy.expected_segment_count,
        "missing_segment_count": missing,
        "evidence_ids": [
            str(quote.get("evidence_id") or "").strip()
            for quote in quotes
            if str(quote.get("evidence_id") or "").strip()
        ],
        "diagnostics": diagnostics,
        "repair_request": repair_request,
    }


def source_reading_translation_items(dossier: dict[str, Any]) -> list[dict[str, str]]:
    items: list[dict[str, str]] = []
    for quote in _quotes(dossier):
        if str(quote.get("translation_zh") or "").strip() and str(
            quote.get("context_zh") or ""
        ).strip():
            continue
        items.append(
            {
                "evidence_id": str(quote.get("evidence_id") or "").strip(),
                "thread_role": str(quote.get("thread_role") or "").strip(),
                "source_text": str(quote.get("quote") or "").strip(),
                "locator": str(quote.get("locator") or "").strip(),
                "canonical_source_url": str(
                    quote.get("canonical_source_url") or ""
                ).strip(),
            }
        )
    return items


def apply_source_reading_translations(
    dossier: dict[str, Any],
    payload: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    merged = deepcopy(dossier)
    bundle = merged.get("evidence_quotes")
    quotes = bundle.get("quotes") if isinstance(bundle, dict) else None
    if not isinstance(quotes, list):
        return merged, ["evidence_quotes:missing_quotes"]

    translations = payload.get("translations")
    if not isinstance(translations, list):
        return merged, ["translation_payload:missing_translations"]
    by_id = {
        str(item.get("evidence_id") or "").strip(): item
        for item in translations
        if isinstance(item, dict) and str(item.get("evidence_id") or "").strip()
    }
    known_ids = {
        str(quote.get("evidence_id") or "").strip()
        for quote in quotes
        if isinstance(quote, dict)
    }
    diagnostics = [
        f"translation_payload:unknown_evidence_id:{evidence_id}"
        for evidence_id in sorted(set(by_id) - known_ids)
    ]
    for index, quote in enumerate(quotes):
        if not isinstance(quote, dict):
            continue
        evidence_id = str(quote.get("evidence_id") or "").strip()
        translation = by_id.get(evidence_id)
        if translation is None:
            if not str(quote.get("translation_zh") or "").strip():
                diagnostics.append(f"evidence_quotes[{index}]:translation_not_returned")
            continue
        for field in ("translation_zh", "context_zh", "language_notes_zh"):
            value = str(translation.get(field) or "").strip()
            if value:
                quote[field] = value
        if not str(quote.get("translation_zh") or "").strip():
            diagnostics.append(f"evidence_quotes[{index}]:translation_not_returned")
        if not str(quote.get("context_zh") or "").strip():
            diagnostics.append(f"evidence_quotes[{index}]:context_not_returned")
    return merged, sorted(set(diagnostics))


def render_source_reading_markdown(dossier: dict[str, Any]) -> str:
    quotes = _quotes(dossier)
    if not quotes:
        return ""

    manifest = source_reading_manifest(dossier)
    captured = manifest["captured_segment_count"]
    expected = manifest["expected_segment_count"]
    missing = manifest["missing_segment_count"]
    if expected is None:
        lines = [f"精读覆盖：{captured} 个已核验段落；原文总段数待核验。", ""]
    else:
        lines = [f"精读覆盖：{captured}/{expected} 个已核验段落。", ""]
    if manifest["status"] != "complete":
        gap_text = (
            f"尚缺 {missing} 个原文段落"
            if isinstance(missing, int) and missing > 0
            else "原文完整性仍待核验"
        )
        lines.extend(
            [
                f"> **原文仍需补抓。** {gap_text}；不会根据摘要或模型记忆补写。",
                "",
            ]
        )

    role_labels = {
        "main_post": "主帖",
        "main_source": "主来源",
        "author_followup": "作者跟帖",
        "reply": "回复",
        "quoted_source": "引文",
    }
    for index, quote in enumerate(quotes, start=1):
        quote_text = str(quote.get("quote") or "").strip().replace("\n", " ")
        if not quote_text:
            continue
        role = str(quote.get("thread_role") or "main_source").strip()
        role_label = role_labels.get(role, "来源原句")
        locator = str(quote.get("locator") or "原文定位").strip()
        source_url = str(quote.get("canonical_source_url") or "").strip()
        translation = str(quote.get("translation_zh") or "").strip()
        context = str(quote.get("context_zh") or "").strip()
        language_notes = str(quote.get("language_notes_zh") or "").strip()
        source_label = f"[{locator}]({source_url})" if source_url else locator
        lines.extend(
            [
                f"##### {index:02d} · {role_label} · {source_label}",
                "",
                quote_text,
                "",
            ]
        )
        if translation:
            lines.extend(["###### 中文翻译", "", f"> {translation}", ""])
        if context:
            lines.extend(["###### 语境解释", "", context, ""])
        if language_notes:
            lines.extend(["###### 英语阅读提示", "", language_notes, ""])
    return "\n".join(lines).strip()
