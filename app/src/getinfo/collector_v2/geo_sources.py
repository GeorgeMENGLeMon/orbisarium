"""Curated public discovery endpoints. Listings are snapshots, never layoff evidence."""

from __future__ import annotations

import html
import json
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .adapters.rss_atom import parse_rss_or_atom

# category / publisher / adapter / public URL
SOURCES = [
    ("招募页", "Berkeley · Hanchen Li", "notice", "https://hanchenli.github.io/collaborations/"),
    ("招募页", "CUHK Shenzhen · S4 Lab", "notice", "https://mincyu.github.io/group/"),
    (
        "招募页",
        "HKUST Guangzhou · DIGAI",
        "notice",
        "https://yangmenglinsite.github.io/recruitment_en/",
    ),
    (
        "招募页",
        "UCL · Gatsby",
        "notice",
        "https://www.ucl.ac.uk/life-sciences/gatsby/study-and-work/vacancies",
    ),
    (
        "招募页",
        "POSTECH · Research Visit",
        "notice",
        "https://ir.postech.ac.kr/ir/in/research-visit.do",
    ),
    (
        "岗位",
        "Anthropic",
        "greenhouse",
        "https://boards-api.greenhouse.io/v1/boards/anthropic/jobs?content=true",
    ),
    ("岗位", "OpenAI", "ashby", "https://api.ashbyhq.com/posting-api/job-board/openai"),
    (
        "岗位",
        "Thinking Machines",
        "ashby",
        "https://api.ashbyhq.com/posting-api/job-board/thinkingmachines",
    ),
    ("研究", "Berkeley BAIR", "feed", "https://bair.berkeley.edu/blog/feed.xml"),
    ("研究", "MIT", "feed", "https://news.mit.edu/rss/topic/artificial-intelligence2"),
    ("研究", "METR", "feed", "https://metr.org/feed.xml"),
    ("实验室", "Thinking Machines", "index", "https://thinkingmachines.ai/blog/"),
    ("实验室", "Anthropic", "index", "https://www.anthropic.com/engineering"),
    ("实验室", "OpenAI", "feed", "https://openai.com/news/rss.xml"),
    ("实验室", "Google Research", "feed", "https://research.google/blog/rss/"),
    ("实验室", "Microsoft Research", "feed", "https://www.microsoft.com/en-us/research/feed/"),
    ("产业", "NVIDIA", "feed", "https://blogs.nvidia.com/feed/"),
    ("产业", "NVIDIA Developer", "feed", "https://developer.nvidia.com/blog/feed/"),
    ("产业", "Microsoft", "feed", "https://blogs.microsoft.com/feed/"),
    ("市场", "SemiAnalysis", "feed", "https://www.semianalysis.com/feed"),
    ("市场", "Goldman Sachs", "index", "https://www.goldmansachs.com/insights"),
    *(
        ("论文", f"arXiv cs.{field}", "feed", f"https://rss.arxiv.org/rss/cs.{field}")
        for field in ("DC", "SE", "AI", "LG", "RO", "CV", "AR", "CL", "HC")
    ),
    *(
        ("财报", name, "sec", f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json")
        for name, cik in [
            ("Microsoft", 789019),
            ("NVIDIA", 1045810),
            ("Alphabet", 1652044),
            ("Meta", 1326801),
            ("Amazon", 1018724),
            ("Apple", 320193),
            ("AMD", 2488),
        ]
    ),
]


def date_label(value):
    if not value:
        return ""
    try:
        return datetime.fromisoformat(value).date().isoformat()
    except ValueError:
        try:
            return parsedate_to_datetime(value).date().isoformat()
        except (TypeError, ValueError):
            return ""


def financials(data):
    # Keep the period and unit of each fact. YTD cash flow is not quarterly capex.
    filings = {}
    for metric in (
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "Revenues",
        "OperatingIncomeLoss",
        "NetIncomeLoss",
        "PaymentsToAcquirePropertyPlantAndEquipment",
        "NetCashProvidedByUsedInOperatingActivities",
        "ResearchAndDevelopmentExpense",
    ):
        for r in data["facts"]["us-gaap"].get(metric, {}).get("units", {}).get("USD", []):
            if r["form"] not in ("10-Q", "10-K") or "start" not in r:
                continue
            key = (r["filed"], r["accn"], r["form"])
            filings.setdefault(key, []).append((r["end"], r["start"], metric, r["val"]))
    for filed, acc, form in sorted(filings, reverse=True)[:8]:
        facts = filings[filed, acc, form]
        end = max(f[0] for f in facts)
        lines = [
            f"{start} – {stop} | {name} | USD {val:,}"
            for stop, start, name, val in sorted(facts)
            if stop == end
        ]
        url = f"https://www.sec.gov/Archives/edgar/data/{int(data['cik'])}/{acc.replace('-', '')}/{acc}-index.htm"
        yield acc, url, f"{data['entityName']} · {form} · {end}", "\n".join(lines), filed


def entries(source, payload):
    _category, publisher, kind, url = source
    if kind == "feed":
        for item in parse_rss_or_atom(payload, max_items=80):
            yield item.url, item.url, item.title, item.body or item.title, item.published_at
    elif kind == "notice":
        page = BeautifulSoup(payload, "html.parser")
        for node in page.select("nav,footer,script,style,noscript"):
            node.decompose()
        body = (page.find("main") or page).get_text(" ", strip=True)
        if len(body) < 150 or any(
            w in body.lower() for w in ("access denied", "just a moment", "verify you are human")
        ):
            raise ValueError("Missing notice")
        yield url, url, publisher + " · 资格与当期名额待核", body, None
    elif kind == "index":
        page = BeautifulSoup(payload, "html.parser")
        for a in page.select("a[href]"):
            path = a["href"]
            if not path.startswith(("/blog/", "/research/", "/engineering/", "/insights/")):
                continue
            title = a.get_text(" ", strip=True)
            if len(title) > 27 and path.count("/") >= (3 if publisher == "Goldman Sachs" else 2):
                href = urljoin(url, path)
                yield href, href, title[:180], title, None
    elif kind == "sec":
        yield from financials(json.loads(payload))
    else:
        for job in json.loads(payload)["jobs"]:
            if kind == "ashby":
                if not job.get("isListed", True):
                    continue
                location, body = job["location"], job["descriptionPlain"]
                link, published = job["jobUrl"], job.get("publishedAt")
                key = job["id"]
            else:
                location = job["location"]["name"]
                body = BeautifulSoup(html.unescape(job["content"]), "html.parser").get_text(
                    " ", strip=True
                )
                link, published = job["absolute_url"], job.get("first_published")
                key = job.get("requisition_id") or job.get("internal_job_id") or job["id"]
            yield str(key), link, job["title"], f"{job['title']} · {location}\n{body}", published


def parse(source, payload):
    results = {}
    today = datetime.now(UTC).date().isoformat()
    for key, link, title, body, date in entries(source, payload):
        if not title or not link or urlsplit(link).scheme not in {"http", "https"}:
            raise ValueError("Missing title or invalid URL")
        published = date_label(date)
        if published > today:
            continue
        results.setdefault(key, (link, title, body, published))
    if not results:
        raise ValueError("No usable records")
    return results
