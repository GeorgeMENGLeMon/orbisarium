"""List candidates from the reference library's public feeds. Python standard library."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


def entries(xml):
    root = ET.fromstring(xml)
    if root.tag == 'rss':
        items = root.findall('./channel/item')
    elif root.tag == '{http://www.w3.org/2005/Atom}feed':
        items = root.findall('{*}entry')
    else:
        raise ValueError('Expected RSS or Atom')
    results = {}
    for item in items:
        for link in item.findall('{*}link'):
            url = (link.get('href') or link.text or '').strip()
            if link.get('rel', 'alternate') == 'alternate' and urlparse(url).scheme in ('http', 'https'):
                title = (item.findtext('{*}title') or '').strip()
                if title:
                    results[url] = {'title': title, 'url': url}
                break
    if not results:
        raise ValueError('No readable entries; check the source manually')
    return list(results.values())


def scan(source):
    request = Request(source['feed'], headers={'User-Agent': 'VisualAuthoring/1.0'})
    try:
        with urlopen(request, timeout=15) as response:
            body = response.read(4_000_001)
        if len(body) > 4_000_000:
            raise ValueError('Feed exceeds read limit')
        return {**source, 'items': entries(body)}
    except (ValueError, OSError, ET.ParseError) as error:
        return {**source, 'error': str(error)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--since', type=Path, help='Previous JSON report. Output marks previously unseen URLs.')
    args = parser.parse_args()
    previous = set()
    if args.since:
        old = json.loads(args.since.read_text())
        if old.get('format') != 'visual-authoring-feed-1':
            parser.error('Expected a previous report from this tool')
        previous.update(old['seen'])
    sources = json.loads((ROOT / 'examples/reference-feeds.json').read_text())
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(scan, sources))
    seen = previous.copy()
    for source in results:
        for item in source.get('items', []):
            item['new'] = item['url'] not in previous
            seen.add(item['url'])
    print(json.dumps({'format': 'visual-authoring-feed-1', 'sources': results, 'seen': sorted(seen)},
                     ensure_ascii=False, indent=2))
    return int(any('error' in source for source in results))


if __name__ == '__main__':
    raise SystemExit(main())
