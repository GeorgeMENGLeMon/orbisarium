"""以学校原始封面和节设置排版Markdown。正文走Pandoc，不另写一份Word正文。"""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import shutil
import argparse
import json
import re
import os
import sys
import zipfile
import ast
import math
import statistics
import tokenize
from io import StringIO

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from lxml import etree
from docx.shared import Cm, Pt, RGBColor
from docx.text.paragraph import Paragraph

BASE = Path(__file__).resolve().parent
GUIDE = BASE.parents[2] / "guidelines"
DEFAULT_TEMPLATE = BASE / "report-template.docx" if (BASE / "report-template.docx").is_file() else GUIDE / "report-template.docx"
DEFAULT_SOURCE = BASE.parent / "Orbisarium团队项目报告.md"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE if DEFAULT_SOURCE.is_file() else BASE/"报告校样.md")
parser.add_argument("--outdir", type=Path, default=BASE)
parser.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE, help="学校原始Word封面模板路径")
parser.add_argument("--date", default="2026年12月6日", help="团队稿封面报告日期（仅 --team-wps 生效）")
parser.add_argument("--team-wps", action="store_true", help="生成团队DOCX，由WPS更新目录并导出PDF，不启动Word")
parser.add_argument("--office-vectors", type=Path, help="使用印刷插图脚本生成的矢量副本；未指定时采用高分辨率PNG")
parser.add_argument("--preview-pdf", action="store_true", help="用LibreOffice导出PDF，将实际页码写入Word可更新目录的缓存（需PyMuPDF）")
args=parser.parse_args()
if args.preview_pdf and not args.team_wps:
    parser.error("--preview-pdf 需与 --team-wps 同用")
args.outdir.mkdir(parents=True, exist_ok=True)
SRC=args.source.resolve(strict=True)
TEMPLATE=args.template.resolve(strict=True)
OUT=args.outdir.resolve(strict=True)/(SRC.stem+".docx")
LATIN, SONG, HEI = "Times New Roman", "SimSun", "SimHei"


def elem(tag, **attrs):
    e = OxmlElement("w:" + tag)
    for k, v in attrs.items():
        e.set(qn("w:" + k), str(v))
    return e


def set_prop(parent, tag, **attrs):
    old = parent.find(qn("w:" + tag))
    if old is not None:
        parent.remove(old)
    parent.append(elem(tag, **attrs))


def face(part, east, pt, bold=False):
    part.font.name = LATIN
    part.font.size = Pt(pt)
    part.font.bold = bold
    part.font.color.rgb = RGBColor.from_string("111111")
    rp = part._element.get_or_add_rPr()
    fs = rp.rFonts
    for a in list(fs.attrib):
        del fs.attrib[a]
    for k,v in (("eastAsia",east),("ascii",LATIN),("hAnsi",LATIN),("cs",LATIN)):
        fs.set(qn("w:"+k), v)
    set_prop(rp,"w",val=100)
    set_prop(rp,"spacing",val=0)


def spacing(ppr):
    for tag in ("autoSpaceDE", "autoSpaceDN", "snapToGrid"):
        set_prop(ppr,tag,val=0)


def insert_field(p, code):
    r1 = p.add_run()
    r1._r.append(elem("fldChar", fldCharType="begin"))
    r2 = p.add_run()
    instr = elem("instrText")
    instr.set("{http://www.w3.org/XML/1998/namespace}space","preserve")
    instr.text = " "+code+" "
    r2._r.append(instr)
    r3 = p.add_run()
    r3._r.append(elem("fldChar", fldCharType="separate"))
    r4 = p.add_run()
    r4._r.append(elem("fldChar", fldCharType="end"))


def get_style(name):
    return doc.styles[name] if name in doc.styles else doc.styles.add_style(name,WD_STYLE_TYPE.PARAGRAPH)


def figcap(p):
    p.style = get_style("Course Caption")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = False
    p.paragraph_format.keep_together = True
    for r in p.runs:
        face(r, HEI, 12, True)


doc = Document(TEMPLATE)
# Preserve the school's actual cover (including its artwork), headers and page geometry.
prelim = deepcopy(doc.sections[1]._sectPr)
end = doc._element.body.sectPr
section_end = doc.paragraphs[29]._p
for node in list(section_end.itersiblings()):
    if node is not end:
        doc._element.body.remove(node)
values = {8:"Orbisarium多源研究观测台",14:"数据科学2402班",15:"智能软件研究小组",
          16:"U2023******",17:"蒙志侨",18:"U2024******",19:"李思远",
          20:"U2024******",21:"李嘉",22:"U2024******",23:"王博文",
          24:"冯琪",25:"2026年12月6日（校样）"}
if args.team_wps:
    values.update({8:"Orbisarium：主动研究伙伴",14:"数据科学2401班、2402班",15:"智能软件研究小组",25:args.date})
for idx, value in values.items():
    p=doc.paragraphs[idx]
    r=p.runs[-1]
    r.text="　"+value+"　"
    r.underline=True
    if idx != 8:
        face(r,SONG,14)
# Keep cover line heights independent of body-style changes.
for p in doc.paragraphs:
    pf=p.paragraph_format
    pf.space_after=Pt(0)
    pf.space_before=Pt(0)
    pf.line_spacing=1
    pf.first_line_indent=Pt(0)

if args.team_wps:
    # Align all cover metadata rows uniformly across WPS, Word, and LibreOffice.
    meta_rows = [
        (13, "课程名称：", "软件工程"),
        (14, "专业班级：", values[14]),
        (15, "组　　名：", values[15]),
        (24, "指导教师：", values[24]),
        (25, "报告日期：", values[25]),
    ]
    for idx, lbl, val in meta_rows:
        p=doc.paragraphs[idx]
        p.clear()
        pr=p._p.get_or_add_pPr()
        for el in pr.xpath("./w:ind|./w:tabs|./w:rPr"):
            pr.remove(el)
        f=p.paragraph_format
        f.left_indent=Cm(3.18)
        f.first_line_indent=Pt(0)
        f.space_before=Pt(4 if idx==24 else 2)
        f.space_after=Pt(2)
        for stop in (6.15,12.6):
            f.tab_stops.add_tab_stop(Cm(stop))
        r_lbl=p.add_run(lbl+"\t")
        face(r_lbl,SONG,14,True)
        r_val=p.add_run(" "+val+"\t\u00a0")
        face(r_val,SONG,14,False)
        r_val.underline=True
    # Match the course example: one underlined ID row followed by one name row.
    for idx in range(16,24):
        p=doc.paragraphs[idx]
        p.clear()
        pr=p._p.get_or_add_pPr()
        for el in pr.xpath("./w:ind|./w:tabs|./w:rPr"):
            pr.remove(el)
        f=p.paragraph_format
        f.left_indent=Cm(3.18)
        f.first_line_indent=Pt(0)
        f.space_before=Pt(3 if idx%2==0 else 0)
        f.space_after=Pt(1)
        for stop in (6.15,7.9,12.6):
            f.tab_stops.add_tab_stop(Cm(stop))
        label=p.add_run(("同组成员：" if idx==16 else "")+"\t")
        face(label,SONG,14,True)
        for content, bold in [(("学号：" if idx%2==0 else "姓名：")+"\t", True),
                              (values[idx]+"\t\u00a0",False)]:
            run=p.add_run(content)
            face(run,SONG,14,bold)
            run.underline=True

normal=get_style("Normal")
face(normal,SONG,12)
n=normal.paragraph_format
n.space_after=Pt(0)
n.space_before=Pt(0)
n.first_line_indent=Pt(24)
n.widow_control=True
n_ppr=normal._element.get_or_add_pPr()
set_prop(n_ppr,"spacing",before=0,after=0,line=360,lineRule="auto")
spacing(n_ppr)
for lvl,pt in [(1,18),(2,14),(3,12)]:
    s=get_style(f"Heading {lvl}")
    face(s,HEI,pt,True)
    f=s.paragraph_format
    f.first_line_indent=Pt(0)
    f.space_before=Pt(10 if lvl>1 else 0)
    f.space_after=Pt(6)
    f.line_spacing=1.5
    f.keep_with_next=True
    f.keep_together=True
    f.alignment=WD_ALIGN_PARAGRAPH.CENTER if lvl==1 else WD_ALIGN_PARAGRAPH.LEFT
    spacing(s._element.get_or_add_pPr())
for level in (1,2,3):
    toc_name=("toc " if args.team_wps else "TOC ")+str(level)
    s=next((style for style in doc.styles if style.name.lower()==toc_name.lower()),None) if args.team_wps else None
    if s is None: s=get_style(toc_name)
    face(s,SONG,12,level==1)
    s.paragraph_format.first_line_indent=Pt(0)
    s.paragraph_format.space_after=Pt(2 if args.team_wps else 4)
    s.paragraph_format.left_indent=Pt(14*(level-1))
    s.paragraph_format.line_spacing=Pt(22) if args.team_wps else 1.5
    if args.team_wps:
        spacing(s._element.get_or_add_pPr())
for name,east,pt,is_bold in [("Course Caption",HEI,12,True),("Course Table",SONG,10.5,False)]:
    s=get_style(name)
    s.base_style=normal
    face(s,east,pt,is_bold)
    f=s.paragraph_format
    f.first_line_indent=Pt(0)
    f.space_before=Pt(4)
    f.space_after=Pt(4)
    f.line_spacing=1.25

doc.add_paragraph("任务书","Heading 1")
if args.team_wps:
    # Preserve the task sheet as supplied by the school, not an editorial preface.
    template=Document(TEMPLATE)
    for i in range(32,43):
        content=template.paragraphs[i].text.replace("掌软件工程","掌握软件工程")
        if i in (32,36):
            heading=doc.add_paragraph()
            heading.paragraph_format.space_before=Pt(8)
            heading.paragraph_format.first_line_indent=Pt(0)
            heading.paragraph_format.keep_with_next=True
            face(heading.add_run(content.split("（")[0]),HEI,14,True)
        else:
            doc.add_paragraph(content)
else:
    doc.add_paragraph("本组选择Orbisarium多源研究观测台作为课程项目。读者关注的人物和问题往往涉及不同来源：实验室发布介绍了什么工作，论文写明了哪些条件，后续报道又补充了什么。我们希望读者既能看见这些材料的联系，也能回到各自的出处核查。")
    doc.add_paragraph("本次报告范围","Heading 2")
    doc.add_paragraph("课程报告先讨论原文核查和研究笺。需求部分说明读者为什么需要保存出处；设计部分说明材料换版后如何处理旧阅读位置。以下是团队项目报告的版式校样。")
s=get_style("Course TOC Title")
s.base_style=get_style("Heading 1")
set_prop(s._element.get_or_add_pPr(),"outlineLvl",val=9)
p=doc.add_paragraph("目　录",s)
p.paragraph_format.page_break_before=True
toc_sdt=elem("sdt")
toc_sdt_pr=elem("sdtPr")
toc_docpart=elem("docPartObj")
toc_docpart.append(elem("docPartGallery",val="Table of Contents"))
toc_docpart.append(elem("docPartUnique"))
toc_sdt_pr.append(toc_docpart)
toc_sdt.append(toc_sdt_pr)
toc_content=elem("sdtContent")
toc_p_el=elem("p")
toc_sdt.append(toc_content)
toc_content.append(toc_p_el)
end.addprevious(toc_sdt)
insert_field(Paragraph(toc_p_el,doc._body),r'TOC \o "1-2" \h \z \u' if args.team_wps else r'TOC \o "1-3" \h \z \u')
separator=doc.add_paragraph()
if args.team_wps:
    separator.paragraph_format.space_before=Pt(0)
    separator.paragraph_format.space_after=Pt(0)
    separator.paragraph_format.line_spacing=Pt(2)
separator._p.get_or_add_pPr().append(prelim)
set_prop(end,"pgNumType",fmt="decimal",start=1)

def strip_run_bold(p_el):
    for rpr in p_el.iter(qn("w:rPr")):
        for tag in ("w:b", "w:bCs"):
            el = rpr.find(qn(tag))
            if el is not None:
                rpr.remove(el)


def format_citations(node_el):
    """Convert Pandoc citation markers 〔N〕 to standard academic half-width [N]."""
    for hl in node_el.iter(qn("w:hyperlink")):
        anchor = hl.get(qn("w:anchor")) or ""
        if not anchor.startswith("ref-"):
            continue
        for r in hl.iter(qn("w:r")):
            for t in r.iter(qn("w:t")):
                if t.text:
                    t.text = re.sub(r"〔(\d+)〕", r"[\1]", t.text)
            rpr = r.find(qn("w:rPr"))
            if rpr is None:
                rpr = elem("rPr")
                r.insert(0, rpr)
            rs = rpr.find(qn("w:rStyle"))
            if rs is not None:
                rpr.remove(rs)
            set_prop(rpr, "rFonts", ascii=LATIN, hAnsi=LATIN, cs=LATIN, eastAsia=SONG)
            set_prop(rpr, "color", val="111111")
            set_prop(rpr, "u", val="none")
            set_prop(rpr, "vertAlign", val="superscript")
    for bms in node_el.iter(qn("w:bookmarkStart")):
        if (bms.get(qn("w:name")) or "").startswith("ref-"):
            sib = bms.getnext()
            while sib is not None and sib.tag != qn("w:bookmarkEnd"):
                if sib.tag == qn("w:r"):
                    for t in sib.iter(qn("w:t")):
                        if t.text:
                            t.text = re.sub(r"〔(\d+)〕", r"[\1]", t.text)
                sib = sib.getnext()


def build_code_card(code_paras, tok_styles):
    tbl = elem("tbl")
    tblPr = elem("tblPr")
    tblPr.append(elem("tblW", w=8278, type="dxa"))
    tblPr.append(elem("tblLayout", type="fixed"))
    borders = elem("tblBorders")
    for loc, sz, col in (("top", 4, "CBD5E1"), ("bottom", 4, "CBD5E1"),
                         ("right", 4, "CBD5E1"), ("left", 20, "387FC1"),
                         ("insideH", 0, "auto"), ("insideV", 0, "auto")):
        borders.append(elem(loc, val="single" if sz else "nil", sz=sz, color=col))
    tblPr.append(borders)
    cellMar = elem("tblCellMar")
    for side, val in (("top", 20), ("bottom", 20), ("left", 120), ("right", 80)):
        cellMar.append(elem(side, w=val, type="dxa"))
    tblPr.append(cellMar)
    tbl.append(tblPr)
    grid = elem("tblGrid")
    grid.append(elem("gridCol", w=8278))
    tbl.append(grid)
    tr = elem("tr")
    trPr = elem("trPr")
    trPr.append(elem("cantSplit"))
    tr.append(trPr)
    tc = elem("tc")
    tcPr = elem("tcPr")
    tcPr.append(elem("tcW", w=8278, type="dxa"))
    tcPr.append(elem("shd", val="clear", color="auto", fill="F8FAFC"))
    tc.append(tcPr)
    for cp in code_paras:
        ppr = cp.find(qn("w:pPr"))
        if ppr is None:
            ppr = elem("pPr")
            cp.insert(0, ppr)
        for old_tag in ("ind", "spacing"):
            old = ppr.find(qn("w:" + old_tag))
            if old is not None:
                ppr.remove(old)
        ppr.append(elem("ind", left=0, firstLine=0))
        ppr.append(elem("spacing", before=0, after=0, line=196, lineRule="exact"))
        spacing(ppr)
        for r in cp.iter(qn("w:r")):
            rpr = r.find(qn("w:rPr"))
            if rpr is None:
                rpr = elem("rPr")
                r.insert(0, rpr)
            rs = rpr.find(qn("w:rStyle"))
            sid = rs.get(qn("w:val")) if rs is not None else ""
            col, is_bold, is_italic = tok_styles.get(sid, ("1E293B", False, False))
            set_prop(rpr, "rFonts", ascii="Consolas", hAnsi="Consolas", cs="Consolas", eastAsia=SONG)
            set_prop(rpr, "sz", val=18)
            set_prop(rpr, "szCs", val=18)
            set_prop(rpr, "color", val=col or "1E293B")
            for old_bi in ("b", "bCs", "i", "iCs"):
                old = rpr.find(qn("w:" + old_bi))
                if old is not None:
                    rpr.remove(old)
            if is_bold:
                rpr.append(elem("b"))
            if is_italic:
                rpr.append(elem("i"))
        tc.append(cp)
    tr.append(tc)
    tbl.append(tr)
    return tbl


# Associate print dimensions with the artwork, so inserting a figure does not
# transfer a dense UML figure's height limit to an unrelated screenshot.
FIGURE_HEIGHT_CM = {
    "team-event-chain": 5.05,
    "team-showcase-04-system-design": 7.7,
    "team-showcase-03-data-flow": 7.15,
    "team-showcase-05-agent-cloud": 7.9,
    "team-write-sequence": 7.85,
    "team-latest-reader-source": 8.9,
    "team-latest-reader-context": 8.9,
    "team-flash-panel": 9.95,
    "team-uml-usecase": 10.7,
    "team-budget-fail-closed": 7.2,
    "team-uml-class": 11.0,
    "team-version-passage": 9.1,
    "team-uml-state": 9.2,
    "team-local-cloud-tracks": 8.3,
    "team-cloud-collaboration": 8.3,
    "team-product-flywheel": 8.0,
    "team-edge-memory-graph": 8.05,
    "team-launch-topology": 8.6,
    "team-blind-evidence-audit": 6.45,
}


def format_appendix_code(source):
    """Use implicit Python continuation only, then prove syntax-tree equivalence."""
    start=re.search(r"^#{1,2} (?:附录[ 　]*)?A[ 　．.]",source,re.M)
    if start is None:
        return source
    def wrap_block(match):
        block=match[1]
        tree=ast.dump(ast.parse(block))
        while True:
            lines=block.splitlines()
            row=next((i for i,line in enumerate(lines,1) if len(line)>74),None)
            if row is None:
                break
            line=lines[row-1]
            depth=0
            cuts=[]
            for tok in tokenize.generate_tokens(StringIO(block).readline):
                if tok.start[0]>row:
                    break
                if tok.type!=tokenize.OP:
                    continue
                if tok.string in ("(", "[", "{"):
                    depth+=1
                elif tok.string in (")", "]", "}"):
                    depth-=1
                if tok.start[0]==row and depth and tok.string in (",","(","[","+","-","*","/"):
                    if len(line)-len(line.lstrip())+4 < tok.end[1] <= 74:
                        cuts.append(tok.end[1])
            if not cuts:
                raise ValueError(f"附录代码第{row}行不能安全自动折行：{line}")
            col=cuts[-1]
            indent=len(line)-len(line.lstrip())+4
            lines[row-1:row]=[line[:col].rstrip()," "*indent+line[col:].lstrip()]
            block="\n".join(lines)
        if ast.dump(ast.parse(block))!=tree:
            raise ValueError("附录代码折行改变了语法树")
        return "```python\n"+block+"\n```"
    return source[:start.start()]+re.sub(r"^```python\n(.*?)\n```",wrap_block,source[start.start():],flags=re.S|re.M)


def merge_numbering(target, imported):
    """Import native multilevel list definitions with unique IDs, including start overrides."""
    part=imported.part.numbering_part
    src=part.element
    if RT.NUMBERING not in {r.reltype for r in target.part.rels.values()}:
        target.part.relate_to(part,RT.NUMBERING)
        return {n.get(qn("w:numId")):n.get(qn("w:numId")) for n in src.findall(qn("w:num"))}
    dst=target.part.numbering_part.element
    next_abs=max((int(n.get(qn("w:abstractNumId"))) for n in dst.findall(qn("w:abstractNum"))),default=-1)+1
    next_num=max((int(n.get(qn("w:numId"))) for n in dst.findall(qn("w:num"))),default=0)+1
    abstract_map={}
    for item in src.findall(qn("w:abstractNum")):
        copy=deepcopy(item)
        old=copy.get(qn("w:abstractNumId"))
        abstract_map[old]=str(next_abs)
        copy.set(qn("w:abstractNumId"),str(next_abs))
        first=dst.find(qn("w:num"))
        if first is None:
            dst.append(copy)
        else:
            first.addprevious(copy)
        next_abs+=1
    result={}
    for item in src.findall(qn("w:num")):
        old=item.get(qn("w:numId"))
        copy=deepcopy(item)
        copy.set(qn("w:numId"),str(next_num))
        ref=copy.find(qn("w:abstractNumId"))
        ref.set(qn("w:val"),abstract_map[ref.get(qn("w:val"))])
        dst.append(copy)
        result[old]=str(next_num)
        next_num+=1
    return result


def column_widths(table):
    """Fit the 14.6 cm grid to identifier length and average cell content in each column."""
    data=[[c.text for c in row.cells] for row in table.rows]
    # Targeted widths for key 3-column tables to prevent single-character orphan wraps.
    fixed_3col = {
        "用例编号与名称": (5.26, 5.54, 3.80),
        "需求编号与类别": (4.86, 5.44, 4.30),
        "模块域": (3.55, 5.00, 6.05),
        "所属核心表": (3.65, 6.45, 4.50),
        "谁交给谁": (4.15, 5.40, 5.05),
        "用例编号与对应模块": (5.65, 4.45, 4.50),
        "缺陷现象": (3.70, 4.45, 6.45),
    }
    if len(data[0])==3 and data[0][0].strip() in fixed_3col:
        return [Cm(x) for x in fixed_3col[data[0][0].strip()]]
    weights=[]
    for column in zip(*data):
        longest=max((len(t) for text in column for t in re.findall(r"[A-Za-z0-9_./:{}-]+",text)),default=0)
        mean=statistics.mean(min(110,len(t)) for t in column)
        weights.append(1.0+0.52*math.sqrt(mean)+0.10*min(48,longest))
    if len(weights)==3 and "关键数据项" in data[0][1]:
        # A dense SQL signature occupies many short tokens; a long identifier
        # alone underestimates this column compared with plain-language prose.
        weights=[score*factor for score,factor in zip(weights,(0.85,1.4,0.86))]
    widths=[14.6*w/sum(weights) for w in weights]
    return [Cm(x) for x in widths]


def linux_print_copy(source, target):
    """Use installed, named CJK faces in the temporary PDF input only."""
    fonts={"SimSun":"Noto Serif CJK SC","宋体":"Noto Serif CJK SC",
           "华文中宋":"Noto Serif CJK SC","STZhongsong":"Noto Serif CJK SC",
           "SimHei":"Noto Sans CJK SC","黑体":"Noto Sans CJK SC",
           "Times New Roman":"Liberation Serif","Consolas":"Liberation Mono"}
    with zipfile.ZipFile(source) as src, zipfile.ZipFile(target,"w",zipfile.ZIP_DEFLATED) as dst:
        for item in src.infolist():
            blob=src.read(item)
            if item.filename.startswith("word/") and item.filename.endswith(".xml"):
                tree=etree.fromstring(blob)
                for rfonts in tree.iter(qn("w:rFonts")):
                    for key,value in rfonts.attrib.items():
                        if value in fonts:
                            rfonts.set(key,fonts[value])
                # Writer bases "auto" leading on the very tall fallback CJK line box.
                # Preserve the 1.5 declaration in Word and reproduce the expected
                # Chinese 12 pt body / 10.5 pt cell leading in this PDF-only copy.
                if item.filename in {"word/document.xml","word/styles.xml"}:
                    for sp in tree.iter(qn("w:spacing")):
                        if sp.getparent().tag!=qn("w:pPr") or sp.get(qn("w:lineRule"))!="auto":
                            continue
                        owner=sp.getparent().getparent()
                        if owner.tag==qn("w:style"):
                            name=owner.find(qn("w:name"))
                            style_name=name.get(qn("w:val"),"") if name is not None else ""
                            if style_name.lower()=="normal":
                                sp.set(qn("w:line"),"395");sp.set(qn("w:lineRule"),"exact")
                            elif style_name.startswith("heading"):
                                size=owner.find(".//"+qn("w:sz"))
                                if size is not None:
                                    sp.set(qn("w:line"),str(int(size.get(qn("w:val")))*16))
                                    sp.set(qn("w:lineRule"),"atLeast")
                            elif style_name in {"Course Caption","Course Table"}:
                                sp.set(qn("w:line"),"325");sp.set(qn("w:lineRule"),"atLeast")
                        elif owner.tag==qn("w:p"):
                            line=sp.get(qn("w:line"),"")
                            if line not in {"283","300"}:
                                continue
                            code=owner.find(".//"+qn("w:pStyle"))
                            is_code=code is not None and code.get(qn("w:val"))=="SourceCode"
                            sp.set(qn("w:line"),"238" if is_code else "310")
                            sp.set(qn("w:lineRule"),"atLeast")
                if item.filename=="word/document.xml":
                    for math_para in tree.iter(qn("m:oMathPara")):
                        para=math_para.getparent()
                        if para.tag==qn("w:p"):
                            pp=para.find(qn("w:pPr"))
                            if pp is None:
                                pp=elem("pPr")
                                para.insert(0,pp)
                            set_prop(pp,"spacing",line=410,lineRule="atLeast")
                blob=etree.tostring(tree,encoding="UTF-8",xml_declaration=True,standalone=True)
            dst.writestr(item,blob)


def render_with_contents(document, content, output):
    """Populate the standard TOC field without round-tripping editable OOXML through Writer."""
    import pymupdf
    office=shutil.which("soffice") or shutil.which("libreoffice")
    if not office:
        raise RuntimeError("--preview-pdf 需要LibreOffice (soffice)")
    pdf_options = {
        "UseTaggedPDF": {"type": "boolean", "value": "true"},
        "ExportBookmarks": {"type": "boolean", "value": "true"},
        "Quality": {"type": "long", "value": "95"},
        "ReduceImageResolution": {"type": "boolean", "value": "true"},
        "MaxImageResolution": {"type": "long", "value": "300"},
    }
    pdf_filter = "pdf:writer_pdf_Export:" + json.dumps(pdf_options)
    headings=[p for p in document.paragraphs if p.style.name in {"Heading 1","Heading 2"}]
    ids=[int(n.get(qn("w:id"))) for n in document._element.xpath('//w:bookmarkStart') if (n.get(qn("w:id")) or "").isdigit()]
    for n,p in enumerate(headings,max(ids,default=0)+1):
        start=elem("bookmarkStart",id=n,name=f"_OrbiH{n}")
        p._p.insert(1 if p._p.pPr is not None else 0,start)
        p._p.append(elem("bookmarkEnd",id=n))
    labels=["" for _ in headings]
    with TemporaryDirectory(prefix="orbi-print-") as dirname:
        root=Path(dirname)
        staged=root/output.name
        pdf=staged.with_suffix(".pdf")
        for attempt in range(5):
            for el in list(content):
                content.remove(el)
            for i,(p,label) in enumerate(zip(headings,labels)):
                level=int(p.style.name[-1])
                para=Paragraph(elem("p"),document._body)
                content.append(para._p)
                para.style=next(st for st in document.styles if st.name.lower()==f"toc {level}")
                pf=para.paragraph_format
                pf.keep_with_next=False
                pf.keep_together=True
                pf.page_break_before=p.text.startswith("3　")
                pp=para._p.get_or_add_pPr()
                tabs=elem("tabs");tabs.append(elem("tab",val="right",leader="dot",pos=8270))
                pp.append(tabs)
                if i==0:
                    para.add_run()._r.append(elem("fldChar",fldCharType="begin"))
                    instr=elem("instrText")
                    instr.set("{http://www.w3.org/XML/1998/namespace}space","preserve")
                    instr.text=' TOC \\o "1-2" \\h \\z \\u '
                    para.add_run()._r.append(instr)
                    para.add_run()._r.append(elem("fldChar",fldCharType="separate"))
                mark=next(x for x in p._p.findall(qn("w:bookmarkStart")) if x.get(qn("w:name"),"").startswith("_OrbiH"))
                hl=elem("hyperlink",anchor=mark.get(qn("w:name")))
                para._p.append(hl)
                r=elem("r");t=elem("t");t.text=p.text;r.append(t);hl.append(r)
                para.add_run("\t"+label)
                if i==len(headings)-1:
                    para.add_run()._r.append(elem("fldChar",fldCharType="end"))
            document.save(staged)
            preview_input=staged
            if sys.platform.startswith("linux"):
                files=root/"preview-input"
                files.mkdir(exist_ok=True)
                preview_input=files/staged.name
                linux_print_copy(staged,preview_input)
            subprocess.run([office,f"-env:UserInstallation={(root/'profile').as_uri()}","--headless","--convert-to",pdf_filter,"--outdir",str(root),str(preview_input)],check=True,stdout=subprocess.PIPE)
            with pymupdf.open(pdf) as preview:
                names={title.strip():page for lvl,title,page in preview.get_toc() if lvl<=2}
                missing=[p.text for p in headings if p.text not in names]
                if missing:
                    raise ValueError(f"PDF缺少标题书签：{missing}")
                first=next(names[p.text] for p in headings if re.match(r"^1[　 ]",p.text))
                current=["I" if p.text=="任务书" else str(names[p.text]-first+1) for p in headings]
            if current==labels:
                shutil.copyfile(staged,output)
                shutil.copyfile(pdf,output.with_suffix(".pdf"))
                return
            labels=current
        raise RuntimeError("LibreOffice目录页码未在5轮导出内稳定")


with TemporaryDirectory() as tmp:
    path=Path(tmp)/"body.docx"
    # Pandoc discards raw HTML tags in DOCX; use unambiguous temporary tokens converted to [N] in OOXML.
    source=SRC.read_text(encoding="utf-8")
    source=format_appendix_code(source)
    source=re.sub(r'<sup>\[(\d+)\]\(#ref-\1\)</sup>',r'^[〔\1〕](#ref-\1)^',source)
    source=re.sub(r'<a id="ref-(\d+)"></a>(?:\[\1\]|〔\1〕)\s*',r'[〔\1〕]{#ref-\1} ',source)
    subprocess.run(["pandoc","-f","markdown-implicit_figures","--highlight-style=kate","-o",str(path)],input=source, text=True,cwd=SRC.parent,check=True)
    body=Document(path)
    # Keep Pandoc styles referenced by the four native cards and their direct run overrides.
    style_ids={s.style_id for s in doc.styles}
    for source_style in body.styles:
        if source_style.style_id not in style_ids and (source_style.style_id in {"SourceCode","VerbatimChar"} or source_style.style_id.endswith("Tok")):
            doc.styles._element.append(deepcopy(source_style._element))
    num_map=merge_numbering(doc, body)
    tok_styles={}
    for st_el in body.styles._element.findall(qn("w:style")):
        if st_el.get(qn("w:type"))!="character":
            continue
        sid=st_el.get(qn("w:styleId")) or ""
        rpr=st_el.find(qn("w:rPr"))
        if rpr is None:
            continue
        col_el=rpr.find(qn("w:color"))
        col=col_el.get(qn("w:val")) if col_el is not None else None
        b_el=rpr.find(qn("w:b"))
        is_b=b_el is not None and b_el.get(qn("w:val"),"1") not in ("0","false")
        i_el=rpr.find(qn("w:i"))
        is_i=i_el is not None and i_el.get(qn("w:val"),"1") not in ("0","false")
        tok_styles[sid]=(col,is_b,is_i)
    vectors={}
    if args.team_wps and args.office_vectors:
        for folder in ("requirements-media","design-media"):
            media_root = SRC.parent if (SRC.parent/folder).is_dir() else SRC.parent.parent
            for svg in (media_root/folder).glob("team-*.svg"):
                png=svg.with_suffix(".png")
                office=args.office_vectors/(svg.stem+"-"+sha256(svg.read_bytes()).hexdigest()[:16]+".svg")
                if png.is_file() and office.is_file():
                    vectors[sha256(png.read_bytes()).digest()]=office
    relations={}
    code_tables=set()
    pending_code=[]
    first=True
    in_refs=False
    in_code_appendix=False

    def flush_code():
        if not pending_code:
            return
        card=build_code_card(list(pending_code),tok_styles)
        pending_code.clear()
        introduction = end.getprevious()
        if introduction is not None and introduction.tag == qn("w:p"):
            intro_format = Paragraph(introduction, doc._body).paragraph_format
            intro_format.keep_together = True
            intro_format.keep_with_next = True
        end.addprevious(card)
        code_tables.add(card)

    for node in body._element.body:
        if node.tag==qn("w:sectPr"):
            continue
        copy=deepcopy(node)
        for e in copy.iter():
            for key, rel_id in list(e.attrib.items()):
                if not key.startswith("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"):
                    continue
                if rel_id not in relations:
                    rel=body.part.rels[rel_id]
                    if rel.is_external:
                        new=doc.part.relate_to(rel.target_ref,rel.reltype,is_external=True)
                    elif rel.reltype.endswith("/image"):
                        new,_=doc.part.get_or_add_image(BytesIO(rel.target_part.blob))
                    else:
                        raise ValueError("未适配的文档关系："+rel.reltype)
                    relations[rel_id]=new
                e.set(key,relations[rel_id])
        format_citations(copy)
        if copy.tag==qn("w:tbl"):
            tbl_ps=list(copy.iter(qn("w:p")))
            def _is_src(p0):
                ppr=p0.find(qn("w:pPr"))
                ps=ppr.find(qn("w:pStyle")) if ppr is not None else None
                return ps is not None and ps.get(qn("w:val"))=="SourceCode"
            if tbl_ps and all(_is_src(p0) for p0 in tbl_ps):
                pending_code.extend(tbl_ps)
                flush_code()
                continue
        if copy.tag==qn("w:p"):
            st=copy.find("w:pPr/w:pStyle",copy.nsmap)
            name=st.get(qn("w:val")) if st is not None else ""
            if name=="SourceCode":
                pending_code.append(copy)
                continue
            flush_code()
            if st is not None:
                st.getparent().remove(st)
            end.addprevious(copy)
            p=doc.paragraphs[-1]
            if name.startswith("Heading") and name[7:].isdigit():
                in_code_appendix = p.text.startswith("附录A")
                lvl=int(name[7:])
                p.style=get_style("Heading "+str(lvl))
                if p.text.strip()=="参考资料":
                    in_refs=True
                if lvl==1:
                    p.paragraph_format.page_break_before=not first
                    first=False
            elif copy.xpath(".//wp:inline"):
                pf=p.paragraph_format
                pf.first_line_indent=Pt(0)
                pf.line_spacing=1
                pf.space_before=Pt(3)
                pf.keep_with_next=True
                p.alignment=WD_ALIGN_PARAGRAPH.CENTER
                frame=copy.xpath(".//wp:inline")[0]
                if vectors:
                    blip=frame.xpath(".//a:blip")[0]
                    fallback=doc.part.related_parts[blip.get(qn("r:embed"))].blob
                    svg=vectors.get(sha256(fallback).digest())
                    if svg:
                        vector=Part(PackURI("/word/media/"+svg.name),"image/svg+xml",svg.read_bytes(),doc.part.package)
                        rid=doc.part.relate_to(vector,RT.IMAGE)
                        exts=etree.SubElement(blip,qn("a:extLst"))
                        extn=etree.SubElement(exts,qn("a:ext"),uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}")
                        ns="http://schemas.microsoft.com/office/drawing/2016/SVG/main"
                        etree.SubElement(extn,"{"+ns+"}svgBlip",nsmap={"asvg":ns}).set(qn("r:embed"),rid)
                ext=frame.xpath("./wp:extent")[0]
                w,h=(int(ext.get(k)) for k in ("cx","cy"))
                source_path = frame.xpath(".//pic:cNvPr")[0].get("descr", "")
                cap_cm = FIGURE_HEIGHT_CM.get(Path(source_path).stem, 9.4)
                scale=min(Cm(14.3)/w,Cm(cap_cm)/h)
                for el in (ext,*frame.xpath(".//a:xfrm/a:ext")):
                    el.set("cx",str(round(w*scale)))
                    el.set("cy",str(round(h*scale)))
                title=frame.xpath("./wp:docPr")[0].get("descr") or ""
                if not title:
                    raise ValueError("请在Markdown图像的方括号中填写图题")
                next_node=node.getnext()
                if next_node is None or next_node.tag!=qn("w:p") or Paragraph(next_node,body._body).text!=title:
                    cp_p=doc.add_paragraph(title)
                    figcap(cp_p)
                    cp_p.paragraph_format.space_after=Pt(5)
            elif node.getprevious() is not None and node.getprevious().xpath(".//wp:inline/wp:docPr[@descr]") and p.text==node.getprevious().xpath(".//wp:inline/wp:docPr")[0].get("descr"):
                figcap(p)
                p.paragraph_format.space_after=Pt(5)
            elif name=="TableCaption" or re.match(r"^表\d+-\d+　",p.text):
                figcap(p)
                p.paragraph_format.space_before=Pt(10)
                p.paragraph_format.space_after=Pt(4)
                p.paragraph_format.keep_with_next=True
            else:
                # Enforce formal academic body typography: never bold normal prose.
                strip_run_bold(copy)
                num_pr=copy.find("w:pPr/w:numPr",copy.nsmap)
                if num_pr is not None:
                    nid_el=num_pr.find(qn("w:numId"))
                    nid=nid_el.get(qn("w:val")) if nid_el is not None else ""
                    if nid not in num_map:
                        raise ValueError(f"找不到列表定义 {nid}")
                    nid_el.set(qn("w:val"),num_map[nid])
                    p.alignment=WD_ALIGN_PARAGRAPH.LEFT
                    p.paragraph_format.left_indent=Pt(24)
                    p.paragraph_format.first_line_indent=Pt(-17)
                elif in_refs and p.text.strip().startswith(("[", "〔")):
                    p.paragraph_format.left_indent=Pt(24)
                    p.paragraph_format.first_line_indent=Pt(-24)
                    p.paragraph_format.line_spacing=1.25
                    p.paragraph_format.space_after=Pt(1.5)
                    p.alignment=WD_ALIGN_PARAGRAPH.LEFT
                    for r_el in copy.iter(qn("w:r")):
                        rpr=r_el.find(qn("w:rPr"))
                        if rpr is None:
                            rpr=elem("rPr")
                            r_el.insert(0,rpr)
                        rs=rpr.find(qn("w:rStyle"))
                        if rs is not None:
                            rpr.remove(rs)
                        set_prop(rpr,"rFonts",ascii=LATIN,hAnsi=LATIN,cs=LATIN,eastAsia=SONG)
                        link=r_el.getparent().tag==qn("w:hyperlink")
                        set_prop(rpr,"color",val="1E3A5F" if link else "111111")
                        set_prop(rpr,"sz",val=21)
                        set_prop(rpr,"szCs",val=21)
                        set_prop(rpr,"u",val="none")
                if in_code_appendix and num_pr is not None:
                    p.paragraph_format.line_spacing=Pt(13)
                    p.paragraph_format.space_before=Pt(0)
                    p.paragraph_format.space_after=Pt(1)
                    p.paragraph_format.first_line_indent=Pt(-12)
                    p.paragraph_format.left_indent=Pt(12)
                    for run in p.runs:
                        run.font.size = Pt(10)
                # An unbroken identifier or a series of type names can stretch a
                # justified Chinese line into widely separated characters.
                long_latin = r"[A-Za-z0-9_./:{}-]{24,}|(?:[A-Za-z_][A-Za-z0-9_]*、){3}"
                if not in_refs and re.search(long_latin, p.text):
                    p.alignment=WD_ALIGN_PARAGRAPH.LEFT
        else:
            flush_code()
            end.addprevious(copy)
    flush_code()
# Keep compact course tables together; long tables retain a repeating header.
for t in doc.tables:
    if t._tbl in code_tables:
        following=t._tbl.getnext()
        if following is not None and following.tag==qn("w:p"):
            Paragraph(following,doc._body).paragraph_format.space_before=Pt(3)
        continue
    following=t._tbl.getnext()
    if following is not None and following.tag==qn("w:p"):
        Paragraph(following,doc._body).paragraph_format.space_before=Pt(5)
    t.autofit=False
    total_chars=sum(len(c.text) for r in t.rows for c in r.cells)
    dense=len(t.rows)>6 or total_chars>700
    props=t._tbl.tblPr
    edge=elem("tblBorders")
    for loc in ("top","bottom","insideH","left","right","insideV"):
        if loc in ("top","bottom"):
            edge.append(elem(loc,val="single",sz=12,color="333333"))
        elif loc=="insideH" and dense:
            edge.append(elem(loc,val="single",sz=2,color="E2E8F0"))
        else:
            edge.append(elem(loc,val="nil",sz=0,color="auto"))
    props.append(edge)
    ncols=len(t.columns)
    widths=column_widths(t)
    set_prop(props,"tblW",type="dxa",w=round(sum(widths)/635))
    # Keeping all rows chained forces complete tables onto a new page. Pair the first
    # data row with its header, and the last two data rows to avoid isolated continuations.
    for i,col in enumerate(t.columns):
        col.width=widths[i]
    header = t.cell(0, 0).text
    row_padding = Pt(1) if header == "异常场景" else Pt(2)
    # Keep the final requirement rows with the chapter's closing paragraph.
    closes_requirements = header == "需求编号与类别"
    for ix,row in enumerate(t.rows):
        pr=row._tr.get_or_add_trPr()
        pr.append(elem("cantSplit"))
        if ix==0: set_prop(pr,"tblHeader",val=1)
        for j,c in enumerate(row.cells):
            c.width=widths[j]
            if ix==0:
                tcPr=c._tc.get_or_add_tcPr()
                b=elem("tcBorders")
                b.append(elem("bottom",val="single",sz=6,color="555555"))
                tcPr.append(b)
                tcPr.append(elem("shd",val="clear",color="auto",fill="F5F7FA"))
            for p in c.paragraphs:
                p.style=get_style("Course Table")
                p.paragraph_format.keep_with_next = (
                    ix in (0, len(t.rows) - 2)
                    or (closes_requirements and ix >= len(t.rows) - 3)
                )
                p.paragraph_format.space_before=row_padding
                p.paragraph_format.space_after=row_padding
                p.paragraph_format.line_spacing=1.18
                p.alignment=WD_ALIGN_PARAGRAPH.LEFT
                for r in p.runs: face(r,SONG,10.5,ix==0)
# Apply code styling after table typography, including code nested in hyperlinks.
for rs in doc._element.xpath('//w:rPr/w:rStyle[@w:val="VerbatimChar"]'):
    rp=rs.getparent()
    set_prop(rp,"rFonts",ascii="Consolas",hAnsi="Consolas",cs="Consolas",eastAsia=SONG)
    set_prop(rp,"sz",val=21)
    set_prop(rp,"szCs",val=21)
    set_prop(rp,"color",val="1E293B")
# Clear Normal's 24pt first-line indent from headers so every page header sits truly centered.
for st in doc.styles:
    if st.type == WD_STYLE_TYPE.PARAGRAPH and (st.style_id == "8" or st.name.lower() == "header"):
        st.paragraph_format.first_line_indent = Pt(0)
        st.paragraph_format.left_indent = Pt(0)
        st.paragraph_format.right_indent = Pt(0)
        st.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
for i,sec in enumerate(doc.sections):
    for hp in sec.header.paragraphs:
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        hp.paragraph_format.first_line_indent = Pt(0)
        hp.paragraph_format.left_indent = Pt(0)
        hp.paragraph_format.right_indent = Pt(0)
    sec.footer.is_linked_to_previous=False
    foot=sec.footer
    for node in list(foot._element): foot._element.remove(node)
    p=foot.add_paragraph()
    p.alignment=WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.first_line_indent=Pt(0)
    if i: insert_field(p,"PAGE")
    grid=sec._sectPr.find(qn("w:docGrid"))
    if grid is not None and i: sec._sectPr.remove(grid)
# Avoid inheriting suggested edits or sample authors from the school template.
doc.core_properties.author="Orbisarium课程项目组"
doc.core_properties.last_modified_by="Orbisarium课程项目组"
doc.core_properties.title="Orbisarium课程报告排版校样"
set_prop(doc.settings._element,"updateFields",val="true")
if args.team_wps:
    if OUT.exists():
        raise SystemExit("输出目录已有同名DOCX。请使用空目录，避免覆盖组员填写的学号或审阅。")
    doc.core_properties.title="Orbisarium：主动研究伙伴"
    if args.preview_pdf:
        render_with_contents(doc, toc_content, OUT)
    else:
        doc.save(OUT)
    print(OUT)
    raise SystemExit(0)
# Isolate native Word I/O from other open documents and the user's source directory.
word_tmp=Path.home()/"Library/Containers/com.microsoft.Word/Data/tmp"
with TemporaryDirectory(prefix="orbi-se-",dir=word_tmp) as tmp:
    temp=Path(tmp)
    staging=temp/(temp.name+".docx")
    pdf=staging.with_suffix(".pdf")
    doc.save(staging)
    subprocess.run(["open","-a","Microsoft Word",str(staging)],check=True)
    subprocess.run(["osascript",str(BASE/"Word定稿.applescript"),str(staging),staging.name,str(pdf)],check=True)
    if not pdf.is_file() or pdf.stat().st_size<1000:
        raise RuntimeError("Word未生成有效PDF；保留原校样")
    for src,dest in ((staging,OUT),(pdf,OUT.with_suffix(".pdf"))):
        draft=dest.with_name("."+dest.name+".new")
        shutil.copyfile(src,draft)
        os.replace(draft,dest)
print(OUT,OUT.with_suffix(".pdf"),sep="\n")
