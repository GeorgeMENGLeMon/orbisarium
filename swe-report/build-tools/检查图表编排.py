"""核对报告图题、表题、节末正文与相邻图表的分析段，并检查PDF实际排版。"""
import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

CAPTION = re.compile(r"([图表])(\d+)-(\d+)　(.+)")
FIGURE = re.compile(r"!\[([^\]]+)\]\(([^)]+)\)")


def paragraph_length(text):
    text = re.sub(r"<sup>.*?</sup>", "", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return len(re.sub(r"[\s`*_]", "", text))


def inspect_source(path):
    source = path.read_text(encoding="utf-8")
    body, appendix = re.split(r"^# 附录[^\n]*$", source, maxsplit=1, flags=re.M)
    appendix_b = re.split(r"^## 附录B[^\n]*$", appendix, maxsplit=1, flags=re.M)[1]
    appendix_b = re.split(r"^## 参考资料", appendix_b, maxsplit=1, flags=re.M)[0]
    registered = Counter(re.findall(r"《(图\d+-\d+　[^》]+)》", appendix_b))
    blocks = [b.strip() for b in re.split(r"\n\s*\n", body) if b.strip()]
    captions, ends, spacing, issues = [], [], [], []
    section, previous, last = "", "", ""
    prose = []
    i = 0
    while i < len(blocks):
        block = blocks[i]
        i += 1
        if block.startswith("#"):
            if last == "media":
                ends.append([section, previous])
            section, last = block.partition(" ")[2], "heading"
            continue
        if block.startswith("!["):
            lines = block.splitlines()
            match = FIGURE.fullmatch(lines[0])
            if not match:
                raise ValueError(f"无法解析图片：{lines[0]}")
            caption, filename = match.groups()
            if not (path.parent / filename).is_file():
                issues.append(f"找不到图片 {filename}")
            actual = "\n".join(lines[1:]) if len(lines) > 1 else blocks[i]
            if len(lines) == 1:
                i += 1
            if actual != caption:
                issues.append(f"图题与替代文本不同：{caption}")
        elif block.startswith("Table: "):
            first, *rows = block.splitlines()
            caption = first.removeprefix("Table: ")
            if not rows and i < len(blocks) and blocks[i].startswith("|"):
                rows = blocks[i].splitlines()
                i += 1
            if not rows or not all(r.startswith("|") for r in rows):
                issues.append(f"表题未紧接表格：{caption}")
        else:
            last = "text"
            if not block.startswith(("|", "```", "$$", ">", "-", "*")):
                prose.append(paragraph_length(block))
            continue
        match = CAPTION.fullmatch(caption)
        if not match:
            raise ValueError(f"非法图表题：{caption}")
        tag = caption.split("　")[0]
        if len(match[4]) > 24:
            issues.append(f"标题超过24字符：{caption}")
        if previous:
            spacing.append({"前": previous, "后": tag, "最长正文段字数": max(prose, default=0)})
        captions.append(caption)
        previous, last, prose = tag, "media", []
    if last == "media":
        ends.append([section, previous])
    counts = defaultdict(list)
    for c in captions:
        match = CAPTION.fullmatch(c)
        counts[match[1] + match[2]].append(int(match[3]))
        if c.startswith("图") and registered[c] != 1:
            issues.append(f"附录B完整题名登记次数 {registered[c]}：{c}")
    for extra in registered.keys() - set(captions):
        issues.append(f"附录B登记了正文没有的图题：{extra}")
    for group, numbers in counts.items():
        if numbers != list(range(1, len(numbers) + 1)):
            issues.append(f"{group} 断号、乱序或重号：{numbers}")
    return captions, {"节尾图表": ends, "间距不足": [s for s in spacing if s["最长正文段字数"] < 120],
                      "图表间隔": spacing, "源文件异常": issues}


def normalized(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))


def inspect_team_proof(source_path, pdf_path, captions):
    """Check the Chinese course template against the actual glyph runs in its print PDF."""
    import pymupdf
    expected = {normalized(c): c.split("　")[0] for c in captions}
    caption_pages, fonts, sizes, header_offsets, title_offsets = {}, set(), set(), [], []
    errors = []
    counts = Counter(c[0] for c in captions)
    if counts != {"图": 46, "表": 21}:
        errors.append(f"交课定稿应为46图、21表，实际为 {dict(counts)}")
    occurrences = []
    flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
    with pymupdf.open(pdf_path) as pdf:
        appendix = next((p for level, title, p in pdf.get_toc()
                         if level == 1 and title.startswith("附录")), None)
        if appendix is None:
            errors.append("未找到附录书签")
            appendix = len(pdf) + 1
        for n, page in enumerate(pdf, 1):
            headers, body = [], []
            for block in page.get_text("dict", flags=flags)["blocks"]:
                for line in block.get("lines", []):
                    spans = [s for s in line["spans"] if s["text"].strip()]
                    value = normalized("".join(s["text"] for s in spans))
                    x0, y0, x1, _ = line["bbox"]
                    offset = abs((x0 + x1 - page.rect.width) / 2)
                    faces = {s["font"] for s in spans}
                    if y0 < 65 and value == "华中科技大学计算机科学与技术学院软工项目报告":
                        headers.append(offset)
                        if faces != {"NotoSerifCJKsc-Regular"} or offset > 1:
                            errors.append(f"P{n} 页眉：{faces}，偏移 {offset:.3f} pt")
                    if n < appendix and 65 <= y0 < page.rect.height - 65:
                        body.append(value)
                        if value in expected:
                            tag = expected[value]
                            caption_pages[tag] = n
                            title_offsets.append(offset)
                            fonts.update(faces)
                            points = {s["size"] for s in spans}
                            sizes.update(points)
                            if faces != {"NotoSansCJKsc-Bold", "LiberationSerif-Bold"} or points != {12}:
                                errors.append(f"P{n} {tag}：{faces}，{points} pt")
            if len(headers) != 1:
                errors.append(f"P{n} 匹配到 {len(headers)} 个页眉")
            header_offsets.extend(headers)
            occurrences.extend((m[0], n) for m in re.finditer("如下[图表]所示", "".join(body)))

    # Link each generic reference to the next numbered exhibit of the requested kind in the source.
    body_source = source_path.read_text(encoding="utf-8").split("# 附录", 1)[0]
    targets = []
    for match in re.finditer("如下([图表])所示", body_source):
        target = re.search(r"^(?:Table: )?(" + match[1] + r"\d+-\d+)　", body_source[match.end():], re.M)
        targets.append((match[0], target[1] if target else ""))
    if len(targets) != len(occurrences):
        errors.append(f"源稿 {len(targets)} 个指示语，逐页匹配 {len(occurrences)} 个")
    for (phrase, target), (rendered, n) in zip(targets, occurrences):
        if phrase != rendered or caption_pages.get(target) != n:
            errors.append(f"P{n} {rendered} 对应 {target}（P{caption_pages.get(target)}）")
    print(f"题注 {len(title_offsets)} 个，{sorted(fonts)}，{sorted(sizes)} pt，最大中心偏差 {max(title_offsets, default=0):.3f} pt")
    print(f"页眉 {len(header_offsets)} 个，最大中心偏差 {max(header_offsets, default=0):.3f} pt；核对图表指示语 {len(targets)} 处")
    return {"交课字体页眉及指示语异常": errors}


def inspect_pdf(path, captions):
    import pymupdf
    expected = {normalized(c): c for c in captions}
    found = Counter()
    faults, positions, detached = [], [], []
    with pymupdf.open(path) as pdf:
        stop = next((p - 1 for level, heading, p in pdf.get_toc()
                     if level == 1 and heading.startswith("附录")), len(pdf))
        for i in range(stop):
            page = pdf[i]
            image_boxes = [image["bbox"] for image in page.get_image_info()]
            flags = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES
            for block in page.get_text("dict", flags=flags)["blocks"]:
                for line in block.get("lines", []):
                    spans = line["spans"]
                    text = normalized("".join(s["text"] for s in spans))
                    if text not in expected:
                        continue
                    caption = expected[text]
                    found[caption] += 1
                    left, top, right, _ = line["bbox"]
                    deviation = abs((left + right - page.rect.width) / 2)
                    if deviation > 2 or any(abs(s["size"] - 12) > 0.2 for s in spans):
                        faults.append(f"P{i+1} 字号或居中有偏差：{caption}")
                    if caption.startswith("图") and not any(
                        box[2] - box[0] > 60 and -2 <= top - box[3] <= 8 * 72 / 25.4
                        for box in image_boxes
                    ):
                        detached.append(f"P{i+1} 图题上方8 mm以内没有同页图片：{caption}")
                    positions.append({"编号": caption.split("　")[0], "题名": caption, "PDF页": i+1,
                                      "纵坐标pt": round(top, 2), "中心偏差pt": round(deviation, 2)})
    missing = [c for c in captions if found[c] != 1]
    return {"未唯一单行排出": missing, "字号居中异常": faults,
            "图与题脱离": detached, "图表落页": positions}


def inspect_contents(docx, pdf_path):
    """Compare the editable TOC cache with the actual printed footer at each PDF outline target."""
    import pymupdf
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    with ZipFile(docx) as archive:
        document = ElementTree.fromstring(archive.read("word/document.xml"))
    entries = []
    for paragraph in document.findall(".//w:sdtContent/w:p", ns):
        link = paragraph.find("w:hyperlink", ns)
        if link is None:
            continue
        title = "".join(el.text or "" for el in link.findall(".//w:t", ns))
        label = "".join(el.text or "" for el in paragraph.findall("w:r/w:t", ns))
        entries.append((normalized(title), label))
    expected = []
    with pymupdf.open(pdf_path) as pdf:
        for level, title, page_number in pdf.get_toc():
            if level > 2:
                continue
            page = pdf[page_number - 1]
            footer = page.get_textbox((0, page.rect.height - 68, page.rect.width, page.rect.height))
            expected.append((normalized(title), footer.strip()))
    problems = []
    if not entries or not expected or len(entries) != len(expected):
        problems.append(f"Word目录缓存有{len(entries)}项，PDF两级书签有{len(expected)}项")
    for cached, printed in zip(entries, expected):
        if cached != printed:
            problems.append(f"目录缓存{cached}与PDF标题及页脚{printed}不同")
    return {"已读目录项": entries, "目录页码异常": problems}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--docx", type=Path, help="与PDF一并提供，逐项目录核对实际印刷页码")
    parser.add_argument("--json", type=Path)
    parser.add_argument("--team-print", action="store_true", help="额外核对交课 PDF 指定字体、页眉及跨页图表指示语")
    args = parser.parse_args()
    if args.team_print and not args.pdf:
        parser.error("--team-print 需要同时提供 --pdf")
    if args.docx and not args.pdf:
        parser.error("--docx 需要同时提供 --pdf")
    captions, result = inspect_source(args.source)
    if args.pdf:
        result.update(inspect_pdf(args.pdf, captions))
    if args.docx:
        result.update(inspect_contents(args.docx, args.pdf))
    if args.team_print:
        result.update(inspect_team_proof(args.source, args.pdf, captions))
    for key, value in result.items():
        print(f"{key}：{len(value)}")
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    errors = ("节尾图表", "间距不足", "源文件异常", "未唯一单行排出", "字号居中异常", "图与题脱离", "目录页码异常", "交课字体页眉及指示语异常")
    return int(any(result.get(k) for k in errors))


if __name__ == "__main__":
    raise SystemExit(main())
