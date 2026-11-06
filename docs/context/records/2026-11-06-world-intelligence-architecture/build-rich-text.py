"""Reproduce the document-only component presentation; never imports product data."""
from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path

from bs4 import BeautifulSoup
from markdown_it import MarkdownIt

HERE = Path(__file__).resolve().parent
LAYOUT = json.loads((HERE / 'rich-layout.json').read_text())
ICON_DATA = json.loads((HERE / 'rich-icons.json').read_text())
MD = MarkdownIt('commonmark', {'html': True}).enable('table')
escape = html.escape


def icon(name: str) -> str:
    nodes = ''.join('<' + tag + ' ' + ' '.join(
        f'{key}="{escape(str(value), quote=True)}"' for key, value in attrs.items())
        + '></' + tag + '>' for tag, attrs in ICON_DATA['icons'][name])
    return '<svg class="icon" data-icon="' + name + '" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + nodes + '</svg>'


def fragment(markup: str):
    return BeautifulSoup(markup, 'html.parser').find()


def card(title: str, description: str, icon_name: str, css: str = '') -> str:
    return f'<section class="rich-card {css}"><div class="card-heading"><span class="icon-tile">{icon(icon_name)}</span><h4>{title}</h4></div><p>{description}</p></section>'


def graph_svg() -> str:
    graph = LAYOUT['graph']
    mmd = (HERE / graph['semanticSource']).read_text()
    source_edges = re.findall(r'^\s*(\w+)(?:\("[^"]+"\))? --> (\w+)', mmd, re.M)
    assert sorted(source_edges) == sorted((e['from'], e['to']) for e in graph['edges'])
    source_nodes = dict(re.findall(r'(\w+)\("([^"]+)"\)', mmd))
    assert source_nodes == {n['id']: n['label'] for n in graph['nodes']}
    edges = ''.join(f'<path class="edge" data-from="{e["from"]}" data-to="{e["to"]}" d="{e["path"]}" marker-end="url(#data-arrow)"></path>' for e in graph['edges'])
    nodes = ''.join(f'<g class="graph-node" data-node="{n["id"]}"><rect class="node-box" x="{n["x"]}" y="{n["y"]}" width="{n["w"]}" height="{n["h"]}" rx="32"></rect><text x="{n["x"] + n["w"] / 2:g}" y="{n["y"] + n["h"] / 2:g}" text-anchor="middle" dominant-baseline="middle">{escape(n["label"])}</text></g>' for n in graph['nodes'])
    return f'<svg class="data-graph" role="img" aria-label="核心数据关系：14 个节点、17 条有向连接，依据提供的原图复原" viewBox="0 0 {graph["width"]} {graph["height"]}" xmlns="http://www.w3.org/2000/svg"><defs><marker id="data-arrow" markerWidth="10" markerHeight="10" refX="8" refY="5" orient="auto" markerUnits="userSpaceOnUse"><path class="arrow-head" d="M2 1 L8 5 L2 9"></path></marker></defs>{edges}{nodes}</svg>'


def replace_math(markdown: str) -> str:
    def display(match):
        tex = match.group(1)
        assert tex == r'U(a) \approx \mathbb E[\text{决策或认知改进}\mid a] -\lambda\,\operatorname{Cost}(a) -\mu\,\operatorname{Risk}(a)'
        return '<div class="math-display"><math xmlns="http://www.w3.org/1998/Math/MathML" display="block"><semantics><mrow><mi>U</mi><mo>(</mo><mi>a</mi><mo>)</mo><mo>≈</mo><mi mathvariant="double-struck">E</mi><mo>[</mo><mtext>决策或认知改进</mtext><mo>∣</mo><mi>a</mi><mo>]</mo><mo>−</mo><mi>λ</mi><mspace width="0.167em"/><mi mathvariant="normal">Cost</mi><mo>(</mo><mi>a</mi><mo>)</mo><mo>−</mo><mi>μ</mi><mspace width="0.167em"/><mi mathvariant="normal">Risk</mi><mo>(</mo><mi>a</mi><mo>)</mo></mrow><annotation encoding="application/x-tex">' + escape(tex) + '</annotation></semantics></math></div>'
    markdown = re.sub(r'\$\$\n([\s\S]*?)\n\$\$', display, markdown)
    return markdown.replace('$a$', '<math xmlns="http://www.w3.org/1998/Math/MathML"><mi>a</mi></math>')


readme = (HERE / 'README.md').read_text()
body = readme.split('<!-- preserved-source-body:start -->', 1)[1].split('<!-- preserved-source-body:end -->', 1)[0]
soup = BeautifulSoup(MD.render(replace_math(body)), 'html.parser')
expected_paragraphs = [p.get_text(' ', strip=True) for p in soup.find_all('p') if p.get_text(' ', strip=True) != 'image']
expected_code = [p.get_text() for p in soup.select('pre code') if 'language-mermaid' not in p.get('class', [])]

# Only the supplied text, not an external page, is interpreted as document markup.
for tag in soup.find_all(['script', 'iframe', 'object', 'embed']):
    tag.decompose()
for tag in soup.find_all():
    for attr in list(tag.attrs):
        if attr.lower().startswith('on'):
            del tag[attr]

component_counts = {'architectureMaps': 0, 'orchestrationMaps': 0, 'deploymentCards': 0,
                    'kernelIconRows': 0, 'verticalFlows': 0, 'scenarioSteps': 0, 'milestoneSteps': 0}

for table in list(soup.find_all('table')):
    headers = [t.get_text(strip=True) for t in table.find_all('th')]
    rows = [[cell.decode_contents() for cell in row.find_all('td')] for row in table.select('tbody tr')]
    if headers[0] == '架构参与者与基础能力':
        assert len(rows) == 7
        top = card(*rows[0], 'Monitor') + card(*rows[1], 'Bot')
        kernel = card(*rows[2], 'BrainCircuit', css='kernel-center')
        extras = ''.join(card(*row, name) for row, name in zip(rows[3:], ['Radar', 'Wrench', 'Database', 'Workflow']))
        table.replace_with(fragment(f'<div class="architecture-map" data-component="architecture-map"><div class="participant-grid">{top}</div><div class="shared-connector" aria-hidden="true"></div>{kernel}<div class="capability-grid">{extras}</div></div>'))
        component_counts['architectureMaps'] += 1
    elif headers[0] == '角色':
        assert len(rows) == 7
        leads = card(*rows[0], 'Workflow') + card(*rows[1], 'BrainCircuit')
        specialists = ''.join(card(*row, name) for row, name in zip(rows[2:6], ['SearchCheck', 'Network', 'Lightbulb', 'ShieldCheck']))
        shared = f'<div class="shared-state">{icon("Database")}<div><h4>{rows[6][0]}</h4><p>{rows[6][1]}</p></div></div>'
        table.replace_with(fragment(f'<div class="orchestration-map" data-component="orchestration-map"><div class="role-leads">{leads}</div><div class="specialist-grid">{specialists}</div>{shared}</div>'))
        component_counts['orchestrationMaps'] += 1
    elif headers[0] == '运行位置':
        cards = ''.join(card(*row, name) for row, name in zip(rows, ['Monitor', 'BrainCircuit', 'Laptop', 'Cloud']))
        table.replace_with(fragment(f'<div class="deployment-grid" data-component="deployment-grid">{cards}</div>'))
        component_counts['deploymentCards'] += len(rows)
    elif headers[0] == '里程碑':
        items = ''.join(f'<li><span class="step-marker" aria-hidden="true">{i:02d}</span><div class="step-copy"><h4>{row[0]}</h4><p>{row[1]}</p><span class="priority">{headers[2]}：{row[2]}</span></div></li>' for i, row in enumerate(rows, 1))
        table.replace_with(fragment(f'<ol class="vertical-flow milestones" data-component="milestones" aria-label="原稿建议的六个里程碑，不是已完成进度">{items}</ol>'))
        component_counts['milestoneSteps'] += len(rows)

duties = ['Research State Manager', 'Inquiry Policy', 'Evidence & Belief Revision',
          'Authorization & Execution Contracts', 'Feedback & Evaluation']
icons = ['Database', 'Waypoints', 'Network', 'ShieldCheck', 'ChartNoAxesCombined']
container = soup.new_tag('div', attrs={'class':'kernel-duties', 'data-component':'kernel-duties'})
for i, (title, name) in enumerate(zip(duties, icons), 1):
    heading = next(h for h in soup.find_all('h3') if h.get_text(strip=True) == f'{i}. {title}')
    description = heading.find_next_sibling('p')
    assert description is not None
    if i == 1:
        heading.insert_before(container)
    row = fragment(f'<section class="kernel-duty"><span class="icon-tile">{icon(name)}</span><div class="duty-copy"></div></section>')
    rule = description.find_next_sibling()
    if rule is not None and rule.name == 'hr':
        rule.decompose()
    row.select_one('.duty-copy').append(heading.extract())
    row.select_one('.duty-copy').append(description.extract())
    container.append(row)
    component_counts['kernelIconRows'] += 1

for pre in list(soup.find_all('pre')):
    code = pre.find('code')
    if 'language-mermaid' in code.get('class', []):
        figure = fragment('<figure class="graph-frame" data-component="data-graph"><div class="graph-bar"><span>14 nodes · 17 connections</span><button class="icon-button" id="expand-graph" type="button" aria-label="Expand relationship diagram" data-label="Expand diagram">' + icon('Expand') + '</button></div><div class="graph-scroll">' + graph_svg() + '</div></figure>')
        pre.replace_with(figure)
        continue
    raw = code.get_text()
    if '▼' in raw or '↓' in raw:
        groups, current = [], []
        for line in raw.splitlines():
            if re.fullmatch(r'[\s│]*[▼↓][\s│]*', line):
                if current:
                    groups.append(current)
                    current = []
            elif line.strip() and not re.fullmatch(r'[\s│]+', line):
                current.append(line.strip())
        if current:
            groups.append(current)
        assert len(groups) >= 5
        flow = fragment('<div class="source-flow"><ol class="vertical-flow" data-component="source-flow">' + ''.join(
            f'<li><span class="step-marker" aria-hidden="true">{i:02d}</span><div class="step-copy"><h4>{escape(parts[0])}</h4>'
            + (f'<p>{escape(chr(10).join(parts[1:]))}</p>' if len(parts) > 1 else '') + '</div></li>'
            for i, parts in enumerate(groups, 1)) + '</ol><details class="flow-reference"><summary>文本流程原稿</summary></details></div>')
        pre.replace_with(flow)
        flow.find('details').append(pre)
        component_counts['verticalFlows'] += 1

for ol in list(soup.find_all('ol')):
    if ol.get('class'):
        continue
    lis = ol.find_all('li', recursive=False)
    if not lis or not lis[0].get_text(strip=True).startswith('Observation Worker'):
        continue
    ol['class'] = ['vertical-flow', 'scenario-steps']
    ol['data-component'] = 'scenario-steps'
    for i, li in enumerate(lis, 1):
        first = li.find('p', recursive=False)
        assert first is not None
        title = first.decode_contents()
        first.decompose()
        copy = soup.new_tag('div', attrs={'class':'step-copy'})
        heading = fragment('<h4>' + title + '</h4>')
        copy.append(heading)
        for child in list(li.contents):
            copy.append(child.extract())
        li.append(fragment(f'<span class="step-marker" aria-hidden="true">{i:02d}</span>'))
        li.append(copy)
        component_counts['scenarioSteps'] += 1

for i, pre in enumerate(list(soup.find_all('pre')), 1):
    code = pre.find('code')
    code['id'] = f'code-{i:02d}'
    language = next((x[9:] for x in code.get('class', []) if x.startswith('language-')), 'text')
    label = {'text':'Plain text', 'python':'Python'}.get(language, language)
    panel = fragment('<div class="code-panel"><div class="code-bar">' + icon('CodeXml')
                     + f'<span class="code-label">{escape(label)}</span><button class="icon-button" type="button" aria-label="Copy code" data-label="Copy code" data-copy="{code["id"]}">'
                     + icon('Copy') + '</button></div></div>')
    pre.replace_with(panel)
    panel.append(pre)

for table in list(soup.find_all('table')):
    wrapper = soup.new_tag('div', attrs={'class':'table-scroll'})
    table.replace_with(wrapper)
    wrapper.append(table)

# Retain exported source references without fetching their icon/image URLs.
for link in list(soup.find_all('a', href=True)):
    href = link['href']
    if link.get_text(strip=True) == 'image':
        link.clear()
        link.append(fragment(icon('Link')))
        link.append('原稿引用')
        link['class'] = ['source-icon-link']
        link['aria-label'] = '查看原稿引用图标链接；来源状态未在此重新核验'
    if href.startswith('https://images.openai.com/'):
        link['class'] = ['source-image-reference']
    if href.startswith(('https:', 'http:')):
        link['rel'] = ['noopener', 'noreferrer']

def normal(text: str) -> str:
    return re.sub(r'\s+', '', text)

all_text = normal(soup.get_text(' ', strip=True))
missing = [p for p in expected_paragraphs if normal(p) not in all_text]
assert not missing, missing
for code in expected_code:
    assert any(node.get_text() == code for node in soup.select('pre code')), 'Lost source code'
assert len(soup.select('.kernel-duty')) == 5
assert len(soup.select('.graph-node')) == 14
assert len(soup.select('.data-graph .edge')) == 17
assert len(soup.select('.scenario-steps > li')) == 7
assert not soup.find('img')

css = (HERE / 'rich-text.css').read_text()
js = (HERE / 'rich-text.js').read_text()
head = '''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'none'; img-src 'none'; base-uri 'none'; form-action 'none'">
<title>Orbisarium · 架构讨论</title><style>''' + css + '</style></head><body>'
meta = '<header class="document-meta"><span>2026-11-06 · 提供的架构讨论／提案，非当前能力声明</span><a href="README.md">文字与来源</a><a href="source.txt">原始导出</a></header>'
footer = '<footer class="document-footer">按所提供内容与截图重建的组件化阅读稿，不是 ChatGPT 专有组件源码。架构连接为原稿逻辑示意，未批准新的运行行为。<br><a href="restoration.json">来源复原记录</a> · <a href="rich-layout.json">展示结构与关系映射</a> · <a href="rich-text-build.json">生成版本与内容检查</a> · <a href="lucide-LICENSE">Lucide icons license</a></footer>'
dialog = '<dialog class="graph-dialog" id="graph-dialog" aria-labelledby="graph-dialog-title"><div class="dialog-bar"><span id="graph-dialog-title">核心数据关系</span><button class="icon-button" type="button" aria-label="Close diagram" data-label="Close diagram" data-close>' + icon('X') + '</button></div><div class="graph-scroll"></div></dialog>'
document = head + '<main class="document" id="architecture-discussion">' + meta + str(soup) + footer + '</main>' + dialog + '<span class="screen-reader-only" id="copy-status" role="status" aria-live="polite"></span><script>' + js + '</script></body></html>\n'
target = HERE / 'reading.html'
target.write_text(document)
inputs = ['README.md', 'source.txt', 'restoration.json', 'core-data-relations.mmd', 'rich-layout.json',
          'rich-icons.json', 'lucide-LICENSE', 'rich-text.css', 'rich-text.js', 'build-rich-text.py']
receipt = {'kind':'document_presentation_build_not_product_runtime', 'sourceAuthority':LAYOUT['authority'],
           'inputSha256':{p:hashlib.sha256((HERE / p).read_bytes()).hexdigest() for p in inputs},
           'output':'reading.html', 'outputSha256':hashlib.sha256(target.read_bytes()).hexdigest(),
           'renderer':'Python + markdown-it-py + BeautifulSoup; offline HTML/CSS/JS/MathML/inline SVG',
           'icons':{'library':ICON_DATA['library'], 'version':ICON_DATA['version'], 'license':'lucide-LICENSE'},
           'components':component_counts, 'originalParagraphsRetained':len(expected_paragraphs),
           'originalCodeBlocksRetained':len(expected_code), 'sections':len(soup.find_all('h2')),
           'graphNodes':14, 'graphEdges':17, 'networkRequestsRequired':0, 'rasterContent':0,
           'exactProprietaryChatComponents':False, 'databaseOrAppChanges':False}
(HERE / 'rich-text-build.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2) + '\n')
print(json.dumps(receipt,ensure_ascii=False,indent=2))
