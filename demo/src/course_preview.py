"""Isolated synthetic course preview over the existing Orbisarium reading core."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re

from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from getinfo.application.research import ResearchApplication
from getinfo.workbench.app import create_workbench_app
from getinfo.workbench.ingest import Article


BASE = Path(__file__).resolve().parents[1]
PACKET = BASE / "docs/context/ui-grounded-fixtures/model-v0.1/design-handoff/design-handoff.json"
MODE = {"format": "orbisarium-course.v1", "dataMode": "synthetic"}


def create_course_app(root: Path, assets: Path | None = None):
    root = Path(root).expanduser().resolve()
    private_root = (Path.home() / ".local/share/getinformation").resolve()
    if root.is_relative_to(private_root):
        raise ValueError("Course state must stay outside the private product runtime")
    if not PACKET.is_file():
        raise ValueError("Course fixture packet unavailable; use an editable source-checkout installation")
    if assets is not None:
        assets = Path(assets).expanduser().resolve()
        if not (assets / "index.html").is_file():
            raise ValueError("Frontend build required: npm --prefix webui run build:course")
    marker = root / ".orbisarium-course.json"
    if root.exists() and any(root.iterdir()):
        if not marker.is_file() or json.loads(marker.read_text()) != MODE:
            raise ValueError("Use an empty directory or this course preview's own state directory")
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not marker.exists():
        marker.write_text(json.dumps(MODE) + "\n")

    research_root = root / "research/synthetic"
    if not (research_root / "data/slice.sqlite").is_file():
        prepared = ResearchApplication.prepare_export(research_root, json.loads(PACKET.read_text()), "synthetic")
        prepared.close()
    app = create_workbench_app(root / "workbench", start_worker=False,
        session_cookie_name="orbisarium_course_session", research_services={
        "synthetic": lambda: ResearchApplication.connect(research_root, "synthetic"),
    })
    store = app.state.workbench
    store.import_library(records=[
        {"id": "course_researcher_lin", "name": "Lin · 合成示例", "kind": "researcher",
         "identity_url": "https://example.invalid/course/lin", "status": "candidate",
         "topics": ["Research methods", "AI systems"],
         "why": "用于演示人物目录与本地阅读；不表示已实现持续关注或身份核验。",
         "channels": {}, "open_questions": "合成人物；没有启用真实来源观察。"},
        {"id": "course_lab_a", "name": "Lab A · 合成示例", "kind": "lab",
         "identity_url": "https://example.invalid/course/lab-a", "status": "candidate",
         "topics": ["AI systems"], "channels": {}},
    ])
    articles = [
        ("researcher", "关注研究员：从目录到原文", """这是一份合成示例，用于验证本地阅读、目录导航与批注，不是真实研究员动态。Lin 和 Lab A 均为虚构对象，链接使用保留示例域名。

## 先区分对象与材料

人物档案回答我们正在了解谁，文章保存某个来源在某个版本中说了什么。一位研究员可以关联多份材料，同一份材料也可能涉及多位研究员与机构。名称相同不足以确认身份，目录中的候选身份需要保留不确定性。

## 阅读时保留上下文

先从 Stream 选择本文，再打开人物档案或 Library 中的目录。返回文章后可以继续阅读。在段落内选择文字，可以添加高亮和笔记。收藏和批注由真正的本地后端与 SQLite 保存，重启同一个课程状态目录后仍可读取。

## 当前实现与后续需求

本次代码提供人物目录、材料阅读、来源检查和版本绑定批注。点击目录、搜索人物或打开文章，并不等于创建了关注订阅。独立关注关系、观察计划、跨来源动态归并和主动提醒仍需要按需求继续实现与测试。

## 下一步讨论

如果用户说希望持续了解某人的工作，应继续确认希望覆盖的来源、允许的检查频率、重要变化的含义，以及来源失败时如何告知用户。这些答案会影响后续的调度、存储与验收设计。
"""),
        ("conditions", "联合深挖：先核对适用条件", """这是一份合成示例，展示研究阅读需要保留哪些问题；没有调用模型，也没有产生真实实验结果。

## 一个有限的问题

假设你看到一篇方法论文、一份代码发布和另一机构的评测，想知道它们是否适用于自己的任务。应先确认三份材料的模型、硬件、输入长度和测量口径，记录能直接比较与暂时不能比较的部分。

## 证据与判断

论文中的一段话可以成为某个条件判断的依据，但保存了引文并不代表判断已经成立。代码发布不等于已在你的机器上复现，转载也不能自动算作新的独立证据。解释需要分别陈述已知、限制、反证与未解问题。

## 让调查可以接续

把未解问题记为笔记，并保留准确材料版本。以后测试环境准备完成时，即使没有新文章，也可能值得重新评估旧方案。这一完整研究闭环属于后续需求，本次预览只展示已经接入的本地阅读与证据界面。
"""),
        ("versions", "版本与批注：保留当时的依据", """这是一份合成示例，用于解释现有版本存储与批注规则。所有文章都是本地生成的教学材料，没有获取外部网页或私人资料。

## 稳定的原文定位

批注关联文章版本、正文摘要、段落和文字范围。文章内容变化后，旧批注仍属于原先版本；系统需要提示重新核对，避免把相似文字误认为同一依据。当前阅读位置与收藏是不同状态，版本变化时可以重置位置并保留收藏。

## 怎样检验

先收藏本文，在一个段落内添加笔记，然后刷新页面。再停止并重新启动同一个课程状态目录，检查收藏和笔记是否保留。对应自动测试还会保存新版本，验证旧批注进入待核对状态。

## 怎样理解缺失

来源检查可能没有可用的已验证判断。这时界面应显示缺口，不补造证据。来源不可用、尚未检查与确认没有变化分别表示不同情况；完整持续观察功能还没有包含在本次课程切片中。
"""),
    ]
    entities = [{"id": "course_researcher_lin", "name": "Lin · 合成示例", "kind": "person"},
                {"id": "course_lab_a", "name": "Lab A · 合成示例", "kind": "lab"}]
    for slug, title, body in articles:
        store.save_article(Article("https://example.invalid/course/" + slug, title, body,
            body.encode(), "text/markdown", source_label="Synthetic course materials"),
            entities=entities, origin="course_demo", captured_at="2026-01-01T00:00:00Z")

    @app.middleware("http")
    async def course_boundary(request, call_next):
        path = request.url.path.rstrip("/")
        allowed_annotation = bool(re.fullmatch(r"/api/v1/workbench/events/[^/]+/annotations", path))
        if request.method == "POST" and path.startswith("/api/") and not allowed_annotation:
            return JSONResponse({"error": {"code": "course_capability_disabled",
                "message": "Course preview: live acquisition and native execution are disabled."}}, status_code=403)
        return await call_next(request)

    @app.get("/api/course/status")
    def status():
        return {**MODE, "liveAcquisition": False, "nativeExecution": False,
                "automaticScheduling": False, "persistentReading": True}

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    if assets is not None:
        app.mount("/", StaticFiles(directory=assets, html=True), name="course-ui")
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state", type=Path, default=BASE / ".runtime")
    parser.add_argument("--assets", type=Path, default=BASE / "webui/dist")
    parser.add_argument("--port", type=int, default=5193)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Choose an unprivileged port between 1024 and 65535")
    import uvicorn
    uvicorn.run(create_course_app(args.state, args.assets), host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
