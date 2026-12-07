"""检查WPS导出的核版PDF是否存在空目录、大空白页或过疏页面。

用法：python3 swe-report/build-tools/检查PDF版面.py 报告.pdf [--gap-cm 5.5] [--render-dir /tmp/pdf-check]
依赖：仅需 PyMuPDF（与 生成印刷插图.py 相同）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import pymupdf


PT_PER_CM = 72.0 / 2.54


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pdf", type=Path, help="WPS导出的PDF路径")
    ap.add_argument("--gap-cm", type=float, default=5.5, help="触发大空白告警的页底留白阈值(cm)")
    ap.add_argument("--render-dir", type=Path, default=None, help="可选：把告警页渲染为PNG保存至此目录")
    ap.add_argument("--json", type=Path, help="输出逐页净空、下一章起页标记及告警，供不同校样比较")
    ap.add_argument("--strict", action="store_true", help="发现空白页或非章末、非卷末的异常净空时返回非零退出码")
    args = ap.parse_args()

    doc = pymupdf.open(args.pdf)
    print(f"PDF: {args.pdf.name} | 总页数: {len(doc)}")
    flagged: list[tuple[int, str]] = []
    unexpected = []
    pages = []
    chapters = {page: title for level, title, page in doc.get_toc() if level == 1}
    if args.render_dir:
        args.render_dir.mkdir(parents=True, exist_ok=True)

    for idx, page in enumerate(doc, start=1):
        rect = page.rect
        h_pt = rect.height
        # Exclude top header (~65pt) and bottom footer (~65pt) when measuring content extent
        blocks = page.get_text("blocks")
        imgs = page.get_image_info()
        body_bottom = 0.0
        text_chars = 0
        body_lines = []
        for b in blocks:
            x0, y0, x1, y1, txt = b[0], b[1], b[2], b[3], (b[4] or "").strip()
            if not txt or y1 < 68 or y0 > h_pt - 65:
                continue
            body_bottom = max(body_bottom, y1)
            text_chars += len(txt)
            body_lines.append(txt.splitlines()[0][:36])
        for im in imgs:
            bbox = im.get("bbox")
            if bbox and bbox[3] > 68 and bbox[1] < h_pt - 65:
                body_bottom = max(body_bottom, bbox[3])

        usable_bottom = h_pt - 72.0  # ~2.54cm bottom margin
        gap_cm = max(0.0, (usable_bottom - body_bottom) / PT_PER_CM) if body_bottom > 0 else usable_bottom / PT_PER_CM

        reasons = []
        if idx > 1 and text_chars < 40 and not imgs:
            reasons.append(f"近乎空白/未更新目录(仅{text_chars}字)")
        elif idx > 3 and gap_cm >= args.gap_cm:
            reasons.append(f"页底留白约 {gap_cm:.1f} cm")
        pages.append({"PDF页": idx, "页底净空cm": round(gap_cm, 2),
                      "下一页章标题": chapters.get(idx + 1), "卷末": idx == len(doc),
                      "告警": reasons})
        if reasons:
            if (idx + 1 not in chapters and idx != len(doc)) or (text_chars < 40 and not imgs):
                unexpected.append(idx)
            preview = body_lines[0] if body_lines else "(无正文)"
            msg = f"P{idx:02d} | {'; '.join(reasons)} | 首行: {preview}"
            flagged.append((idx, msg))
            print("  [警告]", msg)
            if args.render_dir:
                pix = page.get_pixmap(dpi=140)
                pix.save(str(args.render_dir / f"p{idx:02d}.png"))

    if not flagged:
        print("全部页面未发现空白目录或超过阈值的大留白。")
    else:
        print(f"共标记 {len(flagged)} 页供WPS核查（含章末自然留白页，请结合是否章末判断）。")
    print(f"异常空白页与非章末、非卷末的净空告警：{len(unexpected)} 页 {unexpected}")
    if args.json:
        args.json.write_text(json.dumps(pages, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.strict and unexpected:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
