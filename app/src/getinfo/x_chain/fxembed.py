from __future__ import annotations

from typing import Any


def extract_article_markdown(payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize a small FxEmbed/FxTwitter-like JSON payload into markdown.

    The real service has multiple shapes; this function intentionally supports a conservative
    fixture-friendly subset and keeps the raw payload available to callers for provenance.
    """

    tweet = payload.get("tweet") or payload.get("post") or payload
    author = tweet.get("author") or {}
    article = tweet.get("article") or {}
    blocks = article.get("blocks") or tweet.get("blocks") or []
    title = article.get("title") or tweet.get("text", "X post").split("\n", 1)[0]
    lines = [f"# {title}", ""]
    for block in blocks:
        if isinstance(block, str):
            lines.append(block)
            lines.append("")
        elif block.get("type") in {"paragraph", "text"}:
            lines.append(block.get("text", ""))
            lines.append("")
        elif block.get("type") == "heading":
            lines.append(f"## {block.get('text', '')}")
            lines.append("")
    markdown = "\n".join(lines).strip() + "\n"
    return {
        "title": title,
        "author_handle": author.get("screen_name") or author.get("handle"),
        "url": tweet.get("url"),
        "markdown": markdown,
        "provenance": {
            "collector": "fxembed",
            "tweet_id": tweet.get("id") or tweet.get("id_str"),
            "raw_shape": "tweet.article.blocks" if article else "tweet.blocks",
        },
    }
