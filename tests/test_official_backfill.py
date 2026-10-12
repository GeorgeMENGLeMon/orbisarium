from __future__ import annotations

from datetime import date

import pytest

from getinfo.workbench.network import Response


def article(day):
    return (f'<html><head><title>Research {day}</title><meta property="article:published_time" '
            f'content="{day}"></head><article><p>{"Original research findings. "*30}</p>'
            '<img src="https://www-cdn.anthropic.com/plot.png" alt="Plot">'
            '</article></html>').encode()


def fixture_fetch(url, **kw):
    if url.endswith('/robots.txt'):
        return Response(url,b'User-agent: *\nAllow: /\n','text/plain')
    if url.endswith('sitemap.xml'):
        return Response(url,b'''<urlset><url><loc>https://www.anthropic.com/research/new</loc><lastmod>2026-09-01</lastmod></url>
        <url><loc>https://www.anthropic.com/research/old</loc><lastmod>2026-09-01</lastmod></url></urlset>''','application/xml')
    if url.rstrip('/') == 'https://www.anthropic.com/research':
        return Response(url,b'<html><a href="/research/new">New</a></html>','text/html')
    return Response(url,article('2026-09-01' if url.endswith('/new') else '2025-09-01'),'text/html')


def test_backfill_counts_publication_not_sitemap_modification(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    from getinfo.workbench.store import WorkbenchStore
    out = tmp_path/'isolated'
    receipt = run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                           fetcher=fixture_fetch,min_interval=0,image_limit=0)
    result = receipt['channels']['src_anthropic_research']
    assert result['discovered'] == 2
    assert result['stored'] == 1 and result['outside_window'] == 1
    assert result['whole_site_complete'] is False
    store = WorkbenchStore(out/'workbench')
    assert store.timeline()['total'] == 1
    assert store.timeline()['items'][0]['publishedAt'] == '2026-09-01'


def test_resume_replays_verified_payloads_without_duplicate_network_or_events(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    from getinfo.workbench.store import WorkbenchStore
    out = tmp_path/'isolated'
    run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                 fetcher=fixture_fetch,min_interval=0,image_limit=0)
    def network_forbidden(*a,**kw):
        pytest.fail('Verified resume must not refetch successful original responses')
    receipt = run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                           fetcher=network_forbidden,min_interval=0,image_limit=0,resume=True)
    assert receipt['network_fetches_this_invocation'] == 0
    assert WorkbenchStore(out/'workbench').timeline()['total'] == 1


def test_access_denial_stops_host_and_reports_unattempted_not_empty_success(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    from getinfo.workbench.network import FetchError
    def fetch(url,**kw):
        if '/research/' in url:
            raise FetchError('response_headers','HTTP 403')
        return fixture_fetch(url,**kw)
    receipt = run_backfill(tmp_path/'isolated',['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                           fetcher=fetch,min_interval=0,image_limit=0,denial_limit=1)
    result = receipt['channels']['src_anthropic_research']
    assert result['failures'] == 1 and result['not_attempted'] == 1 and result['stored'] == 0
    assert result['known_candidates_complete'] is False
    assert any(r['status']=='not_attempted_access_denial' for r in receipt['records'])


def test_backfill_refuses_unmarked_existing_directory(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    with pytest.raises(ValueError,match='existing'):
        run_backfill(tmp_path,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),fetcher=fixture_fetch)


def test_resume_refuses_tampered_payload(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    out = tmp_path/'isolated'
    run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),fetcher=fixture_fetch,min_interval=0,image_limit=0)
    next((out/'responses').glob('*.payload')).write_bytes(b'changed')
    with pytest.raises(ValueError,match='checksum'):
        run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),fetcher=fixture_fetch,resume=True)


def test_interrupted_request_can_resume_without_refetching_completed_payloads(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    out=tmp_path/'isolated'
    def interrupted(url,**kw):
        if url.endswith('/research/new'):
            raise KeyboardInterrupt()
        return fixture_fetch(url,**kw)
    with pytest.raises(KeyboardInterrupt):
        run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                     fetcher=interrupted,min_interval=0)
    calls=[]
    def resumed(url,**kw):
        calls.append(url)
        assert not url.endswith('sitemap.xml') and not url.endswith('/robots.txt')
        return fixture_fetch(url,**kw)
    receipt=run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                         fetcher=resumed,min_interval=0,resume=True)
    assert receipt['channels']['src_anthropic_research']['stored']==1
    assert 'https://www.anthropic.com/research/new' in calls


def test_claude_articles_include_official_linked_developer_blog_index(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    def fetch(url,**kw):
        if url.endswith('/robots.txt'):
            return fixture_fetch(url,**kw)
        if url.endswith('sitemap.xml'):
            return Response(url,b'<urlset/>','application/xml')
        if url=='https://claude.com/resources/articles':
            return Response(url,b'<html><a href="https://claude.dev/blog/first">First</a></html>','text/html')
        if url=='https://claude.dev/':
            return Response(url,b'<html><a href="/blog/second">Second</a></html>','text/html')
        return Response(url,article('2026-09-01'),'text/html')
    receipt = run_backfill(tmp_path/'isolated',['src_claude_articles'],date(2026,7,9),date(2026,10,9),
                           fetcher=fetch,min_interval=0)
    assert receipt['channels']['src_claude_articles']['stored']==2
    assert {r['candidate']['url'] for r in receipt['records']}=={
        'https://claude.dev/blog/first','https://claude.dev/blog/second'}


def test_image_sample_budget_applies_to_each_channel(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    from PIL import Image
    import io
    blob=io.BytesIO()
    Image.new('RGB',(5,5)).save(blob,format='PNG')
    def fetch(url,**kw):
        if url.endswith('.png'):
            return Response(url,blob.getvalue(),'image/png')
        if url.endswith('sitemap.xml'):
            return Response(url,b'''<urlset><url><loc>https://www.anthropic.com/research/new</loc></url>
            <url><loc>https://www.anthropic.com/engineering/new</loc></url></urlset>''','application/xml')
        if '/engineering/' in url:
            return Response(url,article('2026-09-01'),'text/html')
        if url.rstrip('/')=='https://www.anthropic.com/engineering':
            return Response(url,b'<html/>','text/html')
        return fixture_fetch(url,**kw)
    receipt=run_backfill(tmp_path/'isolated',['src_anthropic_research','src_anthropic_engineering'],
                         date(2026,7,9),date(2026,10,9),fetcher=fetch,min_interval=0,image_limit=1)
    assert receipt['summary']['images_downloaded']==2


def test_octet_stream_real_bitmap_is_validated_not_rejected_by_header_alone(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    from PIL import Image
    import io
    blob=io.BytesIO()
    Image.new('RGB',(5,5)).save(blob,format='WEBP')
    def fetch(url,**kw):
        return Response(url,blob.getvalue(),'application/octet-stream') if url.endswith('.png') else fixture_fetch(url,**kw)
    receipt=run_backfill(tmp_path/'isolated',['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                         fetcher=fetch,min_interval=0,image_limit=1)
    assert receipt['summary']['images_downloaded']==1
    image=next(r for r in receipt['records'] if r['status']=='stored')['images'][0]
    assert image['validated_mime_type']=='image/webp'


def test_saved_version_preserves_original_capture_receipt_time(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    from getinfo.workbench.store import WorkbenchStore
    out=tmp_path/'isolated'
    receipt=run_backfill(out,['src_anthropic_research'],date(2026,7,9),date(2026,10,9),
                         fetcher=fixture_fetch,min_interval=0)
    record=next(r for r in receipt['records'] if r['status']=='stored')
    reader=WorkbenchStore(out/'workbench').reader(record['event_id'])
    assert reader['capturedAt']==record['captured_at']


def test_openai_discovers_explicit_research_sitemap_not_customer_channels(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    def fetch(url,**kw):
        if url.endswith('/robots.txt'):
            return fixture_fetch(url,**kw)
        if url=='https://openai.com/news/rss.xml':
            return Response(url,b'<rss><channel/></rss>','application/xml')
        if url=='https://openai.com/sitemap.xml/research/':
            return Response(url,b'<urlset><url><loc>https://openai.com/index/new-paper</loc></url></urlset>','application/xml')
        if '/sitemap.xml/' in url:
            assert not any(word in url for word in ('customer','brand-stories'))
            return Response(url,b'<urlset/>','application/xml')
        if url=='https://openai.com/research/index/':
            return Response(url,b'<html/>','text/html')
        return Response(url,article('2026-09-01'),'text/html')
    receipt=run_backfill(tmp_path/'isolated',['src_openai_research'],date(2026,7,9),date(2026,10,9),
                         fetcher=fetch,min_interval=0)
    assert receipt['channels']['src_openai_research']['stored']==1
    assert receipt['records'][0]['candidate']['url']=='https://openai.com/index/new-paper'


def test_explicit_engineering_classics_include_known_old_index_dates(tmp_path):
    from getinfo.collectors.official_backfill import run_backfill
    def fetch(url,**kw):
        if url.endswith('/robots.txt'):
            return fixture_fetch(url,**kw)
        if url.endswith('sitemap.xml'):
            return Response(url,b'<urlset/>','application/xml')
        if url=='https://www.anthropic.com/engineering':
            return Response(url,b'<html><article><time datetime="2025-01-01"></time>'
                            b'<a href="/engineering/old">Old guide</a></article></html>','text/html')
        return Response(url,article('2025-01-01'),'text/html')
    receipt=run_backfill(tmp_path/'isolated',['src_anthropic_engineering'],date(2026,7,9),date(2026,10,9),
                         fetcher=fetch,min_interval=0,include_engineering_classics=True)
    assert receipt['channels']['src_anthropic_engineering']['stored']==1
    assert receipt['records'][0]['scope']=='classic_outside_window'
