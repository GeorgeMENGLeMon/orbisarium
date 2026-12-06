"""以学校原始封面和节设置排版Markdown。正文走Pandoc，不另写一份Word正文。"""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import shutil
import argparse
import re
import os
import zipfile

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
parser.add_argument("--date", default="2026年12月7日", help="团队稿封面报告日期（仅 --team-wps 生效）")
parser.add_argument("--team-wps", action="store_true", help="生成团队DOCX，由WPS更新目录并导出PDF，不启动Word")
parser.add_argument("--office-vectors", type=Path, help="使用印刷插图脚本生成的矢量副本；未指定时采用高分辨率PNG")
args=parser.parse_args()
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


doc = Document(TEMPLATE)
# Preserve the school's actual cover (including its artwork), headers and page geometry.
prelim = deepcopy(doc.sections[1]._sectPr)
end = doc._element.body.sectPr
section_end = doc.paragraphs[29]._p
for node in list(section_end.itersiblings()):
    if node is not end:
        doc._element.body.remove(node)
values = {8:"Orbisarium多源研究观测台",14:"数据科学2402班",15:"智能软件研究小组",
          16:"U202312140",17:"蒙志侨",18:"U202410035",19:"李思远",
          20:"U202414631",21:"李嘉",22:"U202414609",23:"王博文",
          24:"冯琪",25:"2026年12月7日（校样）"}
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
set_prop(n_ppr,"spacing",before=0,after=0,line=440,lineRule="atLeast")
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
    s.paragraph_format.line_spacing=Pt(18) if args.team_wps else 1.5
    if args.team_wps:
        spacing(s._element.get_or_add_pPr())
for name,east,pt in [("Course Caption",HEI,12),("Course Table",SONG,10.5)]:
    s=get_style(name)
    s.base_style=normal
    face(s,east,pt)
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
        content=template.paragraphs[i].text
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
    for side, val in (("top", 100), ("bottom", 100), ("left", 160), ("right", 120)):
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
        for old_tag in ("pStyle", "ind", "spacing"):
            old = ppr.find(qn("w:" + old_tag))
            if old is not None:
                ppr.remove(old)
        ppr.append(elem("ind", left=0, firstLine=0))
        ppr.append(elem("spacing", before=0, after=0, line=276, lineRule="auto"))
        spacing(ppr)
        for r in cp.iter(qn("w:r")):
            rpr = r.find(qn("w:rPr"))
            if rpr is None:
                rpr = elem("rPr")
                r.insert(0, rpr)
            rs = rpr.find(qn("w:rStyle"))
            sid = rs.get(qn("w:val")) if rs is not None else ""
            if rs is not None:
                rpr.remove(rs)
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


with TemporaryDirectory() as tmp:
    path=Path(tmp)/"body.docx"
    # Pandoc discards raw HTML tags in DOCX; use unambiguous temporary tokens converted to [N] in OOXML.
    source=SRC.read_text(encoding="utf-8")
    source=re.sub(r'<sup>\[(\d+)\]\(#ref-\1\)</sup>',r'^[〔\1〕](#ref-\1)^',source)
    source=re.sub(r'<a id="ref-(\d+)"></a>(?:\[\1\]|〔\1〕)\s*',r'[〔\1〕]{#ref-\1} ',source)
    subprocess.run(["pandoc","-f","markdown-implicit_figures","--highlight-style=kate","-o",str(path)],input=source, text=True,cwd=SRC.parent,check=True)
    body=Document(path)
    num_fmt={}
    num_start={}
    with zipfile.ZipFile(path) as bz:
        if "word/numbering.xml" in bz.namelist():
            nroot=etree.fromstring(bz.read("word/numbering.xml"))
            abs_fmt={}
            abs_start={}
            for an in nroot.findall(qn("w:abstractNum")):
                aid=an.get(qn("w:abstractNumId"))
                lvl0=an.find(qn("w:lvl"))
                if aid is not None and lvl0 is not None:
                    nf=lvl0.find(qn("w:numFmt"))
                    st_el=lvl0.find(qn("w:start"))
                    if nf is not None:
                        abs_fmt[aid]=nf.get(qn("w:val"))
                    if st_el is not None and (st_el.get(qn("w:val")) or "").isdigit():
                        abs_start[aid]=int(st_el.get(qn("w:val")))
            for nm in nroot.findall(qn("w:num")):
                nid=nm.get(qn("w:numId"))
                aid_el=nm.find(qn("w:abstractNumId"))
                if nid is not None and aid_el is not None:
                    aid=aid_el.get(qn("w:val"))
                    num_fmt[nid]=abs_fmt.get(aid,"bullet")
                    start_val=abs_start.get(aid,1)
                    lov=nm.find(qn("w:lvlOverride"))
                    if lov is not None:
                        so=lov.find(qn("w:startOverride"))
                        if so is not None and (so.get(qn("w:val")) or "").isdigit():
                            start_val=int(so.get(qn("w:val")))
                    num_start[nid]=start_val
    list_counters={}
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

    def flush_code():
        if not pending_code:
            return
        card=build_code_card(list(pending_code),tok_styles)
        pending_code.clear()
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
                pf.space_before=Pt(8)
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
                scale=min(Cm(14.3)/w,Cm(9.6)/h,1)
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
                    cp_p.paragraph_format.space_after=Pt(10)
            elif node.getprevious() is not None and node.getprevious().xpath(".//wp:inline/wp:docPr[@descr]") and p.text==node.getprevious().xpath(".//wp:inline/wp:docPr")[0].get("descr"):
                figcap(p)
                p.paragraph_format.space_after=Pt(10)
            elif name=="TableCaption" or p.text.startswith("表2-1") or (args.team_wps and p.text.startswith("表") and p.text[1:2].isdigit()):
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
                    num_pr.getparent().remove(num_pr)
                    if num_fmt.get(nid)=="decimal":
                        if nid not in list_counters:
                            list_counters[nid]=num_start.get(nid,1)
                        else:
                            list_counters[nid]+=1
                        marker=f"{list_counters[nid]}. "
                    else:
                        marker="•  "
                    mr=elem("r")
                    mrpr=elem("rPr")
                    set_prop(mrpr,"rFonts",ascii=LATIN,hAnsi=LATIN,cs=LATIN,eastAsia=SONG)
                    set_prop(mrpr,"color",val="111111")
                    mr.append(mrpr)
                    mt=elem("t")
                    mt.set("{http://www.w3.org/XML/1998/namespace}space","preserve")
                    mt.text=marker
                    mr.append(mt)
                    ppr_el=copy.find(qn("w:pPr"))
                    copy.insert(1 if ppr_el is not None else 0,mr)
                    p.paragraph_format.left_indent=Pt(24)
                    p.paragraph_format.first_line_indent=Pt(-18)
                elif in_refs and p.text.strip().startswith(("[", "〔")):
                    p.paragraph_format.left_indent=Pt(24)
                    p.paragraph_format.first_line_indent=Pt(-24)
                    p.paragraph_format.line_spacing=1.25
                    p.paragraph_format.space_after=Pt(2)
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
                        set_prop(rpr,"color",val="111111")
                        set_prop(rpr,"sz",val=21)
                        set_prop(rpr,"szCs",val=21)
                        set_prop(rpr,"u",val="none")
                if not in_refs and any(len(tok)>=24 for tok in re.findall(r"[A-Za-z0-9_./:{}-]+",p.text)):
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
            Paragraph(following,doc._body).paragraph_format.space_before=Pt(8)
        continue
    following=t._tbl.getnext()
    if following is not None and following.tag==qn("w:p"):
        Paragraph(following,doc._body).paragraph_format.space_before=Pt(18)
    t.autofit=False
    total_chars=sum(len(c.text) for r in t.rows for c in r.cells)
    dense=len(t.rows)>6 or total_chars>700
    props=t._tbl.tblPr
    edge=elem("tblBorders")
    for loc in ("top","bottom","insideH","left","right","insideV"):
        if loc in ("top","bottom"):
            edge.append(elem(loc,val="single",sz=10,color="333333"))
        elif loc=="insideH" and dense:
            edge.append(elem(loc,val="single",sz=2,color="DCDCDC"))
        else:
            edge.append(elem(loc,val="nil",sz=0,color="auto"))
    props.append(edge)
    ncols=len(t.columns)
    if ncols==3:
        max_c0=max((len(tok) for r in t.rows[1:] for tok in re.findall(r"[A-Za-z0-9_./:{}-]+",r.cells[0].text)),default=0)
        widths=[Cm(x) for x in ((4.7,5.3,4.6) if max_c0>=20 else (3.6,6.0,5.0))]
    else:
        widths=[Cm(14.6/ncols)]*ncols
    compact=args.team_wps and len(t.rows)<=6 and total_chars<=500
    for i,col in enumerate(t.columns):
        col.width=widths[i]
    for ix,row in enumerate(t.rows):
        pr=row._tr.get_or_add_trPr()
        pr.append(elem("cantSplit"))
        if ix==0: pr.append(elem("tblHeader"))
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
                if compact:
                    p.paragraph_format.keep_with_next=ix<len(t.rows)-1
                for r in p.runs: face(r,SONG,10.5,ix==0)
for i,sec in enumerate(doc.sections):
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
