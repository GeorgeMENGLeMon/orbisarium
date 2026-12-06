"""Generate the offline reference museum from its editorial catalog (standard library)."""
from pathlib import Path
from html import escape
import json

ROOT = Path(__file__).resolve().parent
MEDIA = ROOT / "reference-media"


def link(label, url, **attrs):
    properties = "".join(f' {escape(k)}="{escape(v, quote=True)}"' for k, v in attrs.items())
    target = ' target="_blank" rel="noopener"' if not url.startswith("#") else ""
    return f'<a href="{escape(url, quote=True)}"{target}{properties}>{escape(label)}</a>'


def card(work, credits):
    ident = escape(work["id"])
    preview = ""
    credit = credits.get(work.get("image"), {})
    if "image" in work:
        file = "reference-media/" + work["image"]
        preview = f'<a class="preview" href="{file}" target="_blank" rel="noopener"><img loading="lazy" src="{file}" alt="{escape(credit.get("alt",work["title"]))}"></a>'
    elif ident in {"justfont","banner","composer"}:
        # Captions of observed states. Never impersonate a creator's interface or typeface.
        excerpt = {"justfont":"同一段中文　18 px → 20 px","banner":"Start drive → About → 公路","composer":"相邻两稿　←　→"}[ident]
        preview = f'<a class="sample {ident}" href="{escape(work["url"], quote=True)}" target="_blank" rel="noopener"><span>观看线索</span>{excerpt}</a>'
    extra = [link(m["label"],m["url"]) for m in work.get("more",[])]
    local = ""
    if work.get("localWork"):
        local = f'<a hidden data-studyos="{escape(work["localWork"])}" target="_blank" rel="noopener">{escape(work.get("localLabel","打开本机讲解图"))}</a>'
    if work.get("patternCatalog"):
        extra.append('<a hidden data-studyos="Presentation_Patterns/index.html" target="_blank" rel="noopener">对读本机 56 项排版与结构练习</a>')
    inline_preview = ""
    if work.get("remoteImages"):
        images = " ".join(work["remoteImages"])
        inline_preview = f'<details class="online" data-images="{escape(images, quote=True)}"><summary>在馆内看作者原图（联网）</summary><div aria-live="polite"></div></details>'
    credit_line = ""
    if credit:
        credit_line = f'<p class="credit">{escape(credit["credit"])} · {link(credit["rights"],credit["rightsUrl"])}。{escape(credit["change"])}</p>'
    detail = "".join(f'<p>{escape(work[k])}</p>' for k in ("why","limit") if work.get(k))
    evidence = escape(work.get("evidence","原站作品及公开说明。操作提示供读者复查。"))
    label = work.get("openLabel") or ("打开可编辑图" if work["url"].endswith(".svg") else "打开本地练习" if work["kind"]=="验证夹具" else "打开作品")
    return f'''<article id="{ident}" class="work">{preview}<div class="body">
<p class="meta">{escape(work["kind"])} · {escape(work["by"])}</p>
<h3>{link(work["title"],work["url"])}</h3><p class="action">{escape(work["state"])}</p>
<div class="open">{link(label+" ↗",work["url"])}{local}</div>
{inline_preview}<details><summary>观看依据与延伸</summary>{detail}<p class="evidence">{evidence}</p>{credit_line}<div class="related">{"".join(extra)}</div></details>
<details class="notes"><summary>记下我的取舍</summary><label>喜欢哪一处，放在哪种任务里？<textarea data-note="{ident}" rows="2"></textarea></label><small aria-live="polite"></small></details></div></article>'''


def compare_view(works):
    variants = [(label, "reference-media/" + works[ident]["image"]) for ident, label in [
        ("cachesmith", "作者 Figure 6"),
        ("cs-faithful", "StudyOS · 原配色复现候选"),
        ("cs-redraw", "StudyOS · 经典论文色改绘"),
    ]]
    panels = []
    for side, (title, image) in zip(("左图", "右图"), variants[:2]):
        options = "".join(f'<option value="{src}" {"selected" if src == image else ""}>{label}</option>'
                          for label, src in variants)
        picker = f'<label class="version-picker">{side}版本 <select aria-label="{side}版本">{options}</select></label>'
        panels.append(f'''<div class="pane"><h3>{title}</h3>{picker}<label>缩放 <input type="range" min="100" max="300" value="100" step="25" aria-label="{side}缩放"><output>100%</output></label><div class="pan" tabindex="0"><img src="{image}" alt="{title}"></div>{link("打开完整图 ↗",image)}</div>''')
    return '<details id="pair"><summary>实际对照 · CacheSmith Figure 6</summary><p>左右可分别选择作者原图、原配色复现或经典论文色改绘。先在相同栏宽找 Scheduler，再独立放大，核对请求身份、编号和反馈端。</p><div class="panes">' + "".join(panels) + '</div></details>'


def render():
    data = json.loads((ROOT/"reference-library.json").read_text())
    credits = {x["file"]: x for x in json.loads((MEDIA/"credits.json").read_text())["local"]}
    works = {w["id"]:w for w in data["works"]}
    sections, nav = [], []
    for group in data["collections"]:
        nav.append(link(group["title"],"#"+group["id"]))
        rows = []
        for s in group["scenes"]:
            targets = " · ".join(link(works[k]["title"],"#"+k) for k in s["works"])
            rows.append(f'<div id="{s["id"]}" class="scenario"><h3>{link(s["title"],"#"+s["id"])}</h3><p>{escape(s["question"])}</p><p class="guidance">{escape(s["guidance"])}</p><p class="matches">{targets}</p></div>')
        sections.append(f'<section id="{group["id"]}" class="family"><h2>{group["title"]}</h2><div class="scenes">{"".join(rows)}</div></section>')
    order = list(dict.fromkeys(data["featured"]+list(works)))
    cards = "".join(card(works[k],credits) for k in order)
    catalog = json.dumps({"groups":{g["id"]:[s["id"] for s in g["scenes"]] for g in data["collections"]},"scenes":{s["id"]:s["works"] for g in data["collections"] for s in g["scenes"]},"featured":data["featured"]},ensure_ascii=False)
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>设计参考馆 · Visual Authoring</title><link rel="stylesheet" href="reference-library.css">
<script>if(['case','font'].some(k=>new URLSearchParams(location.search).has(k)))location.replace('fixtures.html'+location.search+location.hash)</script></head>
<body><main><header><div class="mast"><span>Visual Authoring</span><a href="#discover">发现来源</a></div>
<h1>设计参考馆</h1><p class="intro">从一件作品开始逛，也可以带着读者要解决的问题，比较不同作者的选择。</p>
<nav aria-label="参考馆入口">{link("精选","#featured")}{"".join(nav)}{link("全部作品","#all")}{link("同题对读","#compare")}</nav></header>
<form id="lookup" hidden><label for="find">查找作品或作者</label><input type="search" id="find" placeholder="如 Transformer、justfont"></form>
<div id="families">{"".join(sections)}</div>
{compare_view(works)}
<section id="collection"><h2 id="selection" aria-live="polite">作品</h2><div class="grid">{cards}</div></section>
<div id="editorial">{data["editorial"]["compare"]}{data["editorial"]["discover"]}
<p class="routes">{link("独立网站互荐","https://webring.xxiivv.com/")} · {link("英国教育部服务设计史","https://design-histories.education.gov.uk/")} · {link("the html review 年刊","https://thehtml.review/archive")}</p></div>
<footer><a href="fixtures.html">8 项本地实现练习</a><a hidden data-studyos="Presentation_Patterns/index.html" target="_blank" rel="noopener">StudyOS · 56 项排版与结构练习</a><a href="reference-media/credits.json">预览来源与署名</a><a href="#featured">回到精选</a></footer>
</main><script type="application/json" id="routes">{catalog}</script><script src="reference-library.js"></script></body></html>'''


if __name__ == "__main__":
    (ROOT/"index.html").write_text(render()+"\n")
