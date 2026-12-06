"""将课程SVG的字体、标记箭头和曲线转为Office能稳定导出的路径。

用法：python3 生成印刷插图.py 报告项目目录 空的输出目录 [--browser Chrome路径]
需要Chrome和PyMuPDF；输出只供生成校样.py --office-vectors临时使用，不替换可编辑原图。
"""
import argparse
from copy import deepcopy
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

import pymupdf

SVG = "http://www.w3.org/2000/svg"
XLINK = "http://www.w3.org/1999/xlink"
ET.register_namespace("", SVG)
ET.register_namespace("xlink", XLINK)


def office_paths(page):
    svg = ET.fromstring(page.get_svg_image(text_as_path=True))
    defs = {el.get("id"): el for el in svg.iter() if el.get("id")}
    for parent in svg.iter():
        for i, el in enumerate(list(parent)):
            if el.tag != f"{{{SVG}}}use":
                continue
            key = el.attrib[f"{{{XLINK}}}href"].removeprefix("#")
            clone = deepcopy(defs[key])
            clone.attrib.pop("id", None)
            group = ET.Element(f"{{{SVG}}}g", {k:v for k,v in el.attrib.items() if k in ("fill","stroke","opacity","transform","clip-path")})
            group.append(clone)
            parent.remove(el)
            parent.insert(i, group)
    return ET.tostring(svg, encoding="utf-8")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path);p.add_argument("output",type=Path)
    p.add_argument("--browser",default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    if any(args.output.iterdir()):
        p.error("请使用空的输出目录")
    with TemporaryDirectory(prefix="course-svg-") as tmp:
        d=Path(tmp)
        for folder in ("requirements-media","design-media"):
            for f in sorted((args.root/folder).glob("team-*.svg")):
                raw=f.read_bytes(); svg=ET.fromstring(raw)
                inlined = False
                for el in svg.iter():
                    for k,v in list(el.attrib.items()):
                        if k in ("href",f"{{{XLINK}}}href") and not v.startswith(("#","data:image/")):
                            local_ref = (f.parent / v).resolve()
                            if local_ref.is_file() and local_ref.parent == f.parent.resolve():
                                import base64
                                mime = "image/png" if local_ref.suffix.lower()==".png" else "image/jpeg"
                                el.set(k, f"data:{mime};base64," + base64.b64encode(local_ref.read_bytes()).decode("ascii"))
                                inlined = True
                            else:
                                raise ValueError(f"图像必须自包含：{f.name} ({v})")
                render_svg = ET.tostring(svg, encoding="unicode") if inlined else raw.decode()
                _,_,w,h=svg.attrib["viewBox"].split()
                html=d/(f.stem+".html"); pdf=d/(f.stem+".pdf")
                html.write_text(f'<meta charset="utf-8"><style>@page{{size:{w}px {h}px;margin:0}}html,body{{margin:0}}svg{{display:block}}</style>'+render_svg)
                chrome_cmd = [args.browser,"--headless","--no-first-run","--disable-extensions","--disable-background-networking",
                    "--no-pdf-header-footer","--user-data-dir="+str(d/"chrome"),"--print-to-pdf="+str(pdf)]
                if os.name == "posix" and Path("/proc").is_dir():
                    chrome_cmd.insert(1, "--no-sandbox")
                subprocess.run([*chrome_cmd, html.as_uri()],
                    stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,check=True,timeout=45)
                with pymupdf.open(pdf) as doc:
                    if len(doc)!=1: raise ValueError(f"插图跨页：{f.name}")
                    output=args.output/(f.stem+"-"+sha256(raw).hexdigest()[:16]+".svg")
                    output.write_bytes(office_paths(doc[0]))


if __name__=="__main__":
    main()
