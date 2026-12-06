from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def _load_detail_module():
    script = Path(__file__).resolve().parents[1] / "scripts" / "zhihu_detail_collect.py"
    spec = importlib.util.spec_from_file_location("zhihu_detail_collect", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_playwright_payload_normalizes_detail_fields() -> None:
    module = _load_detail_module()
    payload = {
        "title": "测试标题 - 知乎",
        "bodyText": "这是一段正文，包含 AI research 和学习路径。",
        "bodySelector": ".RichContent-inner",
        "url": "https://www.zhihu.com/question/1/answer/2",
        "links": [
            {"text": "知乎内部链接", "href": "https://www.zhihu.com/people/a"},
            {"text": "论文", "href": "https://arxiv.org/abs/2401.00001"},
        ],
        "images": [{"src": "https://pic.example/1.png", "alt": "配图"}],
        "diagnostics": {
            "pageTextLength": 200,
            "primaryTextLength": 100,
            "needsLogin": False,
            "captchaLikely": False,
            "selectedRegionCount": 3,
        },
    }

    detail = module.detail_from_playwright_payload(payload, "fallback", "author")

    assert detail["title"] == "测试标题 - 知乎"
    assert "AI research" in detail["content_text"]
    assert detail["outbound_links"] == ["https://arxiv.org/abs/2401.00001"]
    assert detail["zhihu_links"] == ["https://www.zhihu.com/people/a"]
    assert detail["browser_metadata"]["body_selector"] == ".RichContent-inner"
    assert detail["browser_metadata"]["needs_login"] is False
    assert detail["browser_metadata"]["blocked_by_verification"] is False


def test_playwright_payload_detects_zhihu_verification_page() -> None:
    module = _load_detail_module()
    payload = {
        "title": "进入知乎",
        "bodyText": "正在加载，请稍后重试",
        "url": "https://www.zhihu.com/account/unhuman?next=https%3A%2F%2Fwww.zhihu.com%2F",
        "diagnostics": {
            "pageTextLength": 54,
            "primaryTextLength": 54,
            "needsLogin": True,
            "captchaLikely": True,
        },
    }

    detail = module.detail_from_playwright_payload(payload, "fallback", "author")

    assert detail["browser_metadata"]["blocked_by_verification"] is True


def test_playwright_fetcher_reports_missing_node_dependency(tmp_path: Path) -> None:
    module = _load_detail_module()
    missing_repo_root = tmp_path / "repo"
    missing_repo_root.mkdir()

    try:
        module.ensure_playwright_ready(missing_repo_root)
    except RuntimeError as exc:
        assert "npm install" in str(exc)
    else:
        raise AssertionError("expected missing playwright-core to raise")
