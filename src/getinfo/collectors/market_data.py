from __future__ import annotations

import csv
import io
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any

from getinfo.collectors.common import (
    fetch_json,
    fetch_url_text,
    insert_raw_normalized_event,
    record_source_markdown_artifact,
    source_raw,
    trim_text,
)
from getinfo.utils import append_jsonl, load_data, utc_now

YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
STOOQ_CSV_URL = "https://stooq.com/q/l/"
COINGECKO_SIMPLE_URL = "https://api.coingecko.com/api/v3/simple/price"
COINGECKO_IDS = {"BTC-USD": "bitcoin", "ETH-USD": "ethereum"}
STOOQ_SYMBOLS = {
    "^GSPC": "^spx",
    "^IXIC": "^ixic",
    "^SOX": "^sox",
    "NVDA": "nvda.us",
    "AMD": "amd.us",
    "MSFT": "msft.us",
    "GOOGL": "goog.us",
    "META": "meta.us",
    "AMZN": "amzn.us",
    "ORCL": "orcl.us",
    "AVGO": "avgo.us",
    "TSM": "tsm.us",
    "ASML": "asml.us",
}


def _symbol_groups(path: Path) -> list[dict[str, Any]]:
    data = load_data(path)
    return data.get("groups", [])


def _chart_url(symbol: str) -> str:
    encoded = urllib.parse.quote(symbol, safe="")
    return YAHOO_CHART_URL.format(symbol=encoded) + "?interval=1d&range=1d"


def _fetch_yahoo_chart(symbol: str) -> dict[str, Any]:
    payload = fetch_json(_chart_url(symbol))
    result = payload.get("chart", {}).get("result", [])
    if not result:
        raise ValueError(f"No chart result for {symbol}")
    meta = result[0].get("meta", {})
    price = meta.get("regularMarketPrice")
    previous = meta.get("chartPreviousClose") or meta.get("previousClose")
    change_percent = None
    if price is not None and previous not in (None, 0):
        change_percent = ((price - previous) / previous) * 100
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": change_percent,
        "currency": meta.get("currency"),
        "market_time": meta.get("regularMarketTime"),
        "source": "yahoo_chart",
        "raw": payload,
    }


def _fetch_stooq(symbol: str) -> dict[str, Any]:
    stooq_symbol = STOOQ_SYMBOLS.get(symbol)
    if not stooq_symbol:
        raise ValueError(f"No stooq symbol mapping for {symbol}")
    text = fetch_url_text(
        f"{STOOQ_CSV_URL}?{urllib.parse.urlencode({'s': stooq_symbol, 'i': 'd'})}"
    )
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or len(rows) < 2:
        raise ValueError(f"No stooq rows for {symbol}")
    header = rows[0]
    values = rows[1]
    data = dict(zip(header, values))
    open_price = float(data["Open"])
    close_price = float(data["Close"])
    change_percent = ((close_price - open_price) / open_price) * 100 if open_price else None
    return {
        "symbol": symbol,
        "price": close_price,
        "change_percent": change_percent,
        "currency": "USD",
        "market_time": data.get("Date"),
        "source": "stooq",
        "raw": data,
    }


def _fetch_coingecko(symbol: str) -> dict[str, Any]:
    coin_id = COINGECKO_IDS[symbol]
    payload = fetch_json(
        f"{COINGECKO_SIMPLE_URL}?{urllib.parse.urlencode({'ids': coin_id, 'vs_currencies': 'usd', 'include_24hr_change': 'true'})}"
    )
    data = payload.get(coin_id)
    if not isinstance(data, dict):
        raise ValueError(f"No CoinGecko result for {symbol}")
    return {
        "symbol": symbol,
        "price": data.get("usd"),
        "change_percent": data.get("usd_24h_change"),
        "currency": "USD",
        "market_time": None,
        "source": "coingecko",
        "raw": payload,
    }


def _fetch_quote(symbol: str) -> dict[str, Any]:
    if symbol in COINGECKO_IDS:
        try:
            return _fetch_coingecko(symbol)
        except Exception:
            pass
    try:
        return _fetch_yahoo_chart(symbol)
    except Exception:
        return _fetch_stooq(symbol)


def _format_summary(quote: dict[str, Any], label: str) -> str:
    price = quote.get("price")
    change = quote.get("change_percent")
    currency = quote.get("currency") or ""
    if price is None:
        return f"{label}: market snapshot unavailable."
    if change is None:
        return f"{label}: {price} {currency}".strip()
    return f"{label}: {price} {currency} ({change:+.2f}%)".strip()


def collect_market_data(
    conn: sqlite3.Connection,
    *,
    artifact_dir: Path,
    config_path: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    conn.row_factory = sqlite3.Row
    source_row = conn.execute("SELECT * FROM sources WHERE id = 'src_market_yahoo'").fetchone()
    if not source_row:
        raise ValueError("src_market_yahoo is missing from sources-registry.yaml")
    trace_path = artifact_dir / "collector-market.jsonl"
    groups = _symbol_groups(config_path)
    if dry_run:
        append_jsonl(trace_path, {"event": "collector.dry_run", "collector": "market_data", "groups": len(groups), "at": utc_now()})
        return {"status": "pass", "collector": "market_data", "groups": len(groups), "event_count": 0}

    _raw = source_raw(conn, "src_market_yahoo")
    event_count = 0
    group_results: list[dict[str, Any]] = []
    for group in groups:
        processed = 0
        errors: list[str] = []
        for item in group.get("symbols", []):
            try:
                quote = _fetch_quote(item["symbol"])
            except Exception as exc:  # pragma: no cover - network dependent
                errors.append(f"{item['symbol']}: {exc}")
                continue
            title = item.get("label") or item["symbol"]
            summary = _format_summary(quote, title)
            normalized = {
                "title": title,
                "summary": trim_text(summary, 200),
                "section": "market_data",
                "priority": item.get("priority", "p1"),
                "commentary_source": False,
                "topic_ids": list(group.get("topic_ids", ["topic_ai_capital"])),
                "org_ids": [],
                "history": [],
                "symbol": item["symbol"],
                "group_id": group["id"],
                "quote": quote,
                "fingerprint": f"{item['symbol']}:{quote.get('market_time') or 'latest'}",
            }
            provenance = {
                "collector": "market_data",
                "group_id": group["id"],
                "source_id": "src_market_yahoo",
                "quote_source": quote["source"],
            }
            raw_payload = {"group": group, "quote": quote}
            _raw_id, normalized_id = insert_raw_normalized_event(
                conn,
                source_id="src_market_yahoo",
                url=item.get("url") or f"https://finance.yahoo.com/quote/{item['symbol']}",
                title=title,
                normalized=normalized,
                raw_payload=raw_payload,
                provenance=provenance,
                canonical_url=item.get("url") or f"https://finance.yahoo.com/quote/{item['symbol']}",
                event_key=f"{item['symbol']}:{quote.get('market_time') or 'latest'}",
            )
            quote_body = "\n".join(
                [
                    f"Symbol: {item['symbol']}",
                    f"Group: {group['id']}",
                    f"Quote source: {quote.get('source')}",
                    f"Price: {quote.get('price')} {quote.get('currency') or ''}".strip(),
                    f"Change percent: {quote.get('change_percent')}",
                    f"Market time: {quote.get('market_time')}",
                ]
            )
            record_source_markdown_artifact(
                conn,
                artifact_dir=artifact_dir,
                raw_event_id=_raw_id,
                normalized_event_id=normalized_id,
                title=title,
                source_url=item.get("url") or f"https://finance.yahoo.com/quote/{item['symbol']}",
                summary=summary,
                body=quote_body,
                raw={
                    "collector": "market_data",
                    "group_id": group["id"],
                    "quote_source": quote.get("source"),
                },
            )
            event_count += 1
            processed += 1
        status = "pass" if processed else "error"
        group_results.append({"group": group["id"], "status": status, "items": processed, "errors": errors})
        append_jsonl(trace_path, {"event": "group.completed", "group": group["id"], "items": processed, "errors": errors, "at": utc_now()})
    return {
        "status": "pass",
        "collector": "market_data",
        "groups": len(groups),
        "event_count": event_count,
        "results": group_results,
    }
