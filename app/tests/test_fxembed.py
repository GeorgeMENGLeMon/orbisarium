from __future__ import annotations

import json
from pathlib import Path

from getinfo.x_chain.fxembed import extract_article_markdown


def test_extract_article_markdown_from_fixture() -> None:
    payload = json.loads(Path("tests/fixtures/fxembed_article.json").read_text(encoding="utf-8"))
    result = extract_article_markdown(payload)

    assert result["title"] == "The unreasonable effectiveness of HTML"
    assert result["author_handle"] == "trq212"
    assert "Interactive artifacts" in result["markdown"]
    assert result["provenance"]["collector"] == "fxembed"
    assert result["provenance"]["tweet_id"] == "2052809885763747935"
