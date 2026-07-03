from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import requests


COMMON_TICKERS = {
    "AAPL",
    "AMD",
    "AMZN",
    "ARM",
    "AVGO",
    "BTC",
    "COIN",
    "ETH",
    "GOOG",
    "GOOGL",
    "META",
    "MSFT",
    "MSTR",
    "NFLX",
    "NVDA",
    "ORCL",
    "PLTR",
    "SMCI",
    "TSLA",
    "TSM",
}

FALSE_POSITIVES = {
    "AI",
    "API",
    "CEO",
    "CFO",
    "ECB",
    "ETF",
    "EU",
    "FED",
    "FT",
    "GDP",
    "IPO",
    "LLM",
    "M&A",
    "NYT",
    "PE",
    "SEC",
    "USA",
    "USD",
    "WSJ",
}

YAHOO_SYMBOLS = {
    "BTC": "BTC-USD",
    "ETH": "ETH-USD",
}


@dataclass(frozen=True)
class MarketTape:
    ticker: str
    yahoo_symbol: str
    name: str
    currency: str
    price: float
    previous_close: float
    change: float
    change_pct: float
    closes: list[float]
    as_of: str
    provider: str = "Yahoo Finance"


def detect_ticker(text: str) -> str:
    forced = os.getenv("CRONISPHERE_TICKER", "").strip().upper().lstrip("$")
    if forced:
        return forced

    dollar_matches = re.findall(r"(?<!\w)\$([A-Z]{1,5})(?!\w)", text)
    for match in dollar_matches:
        if match not in FALSE_POSITIVES:
            return match

    tokens = re.findall(r"(?<![A-Za-z])([A-Z]{2,5})(?![A-Za-z])", text)
    for token in tokens:
        if token in COMMON_TICKERS and token not in FALSE_POSITIVES:
            return token

    return ""


def fetch_market_tape(ticker: str, range_value: str = "1mo", interval: str = "1d") -> MarketTape | None:
    ticker = ticker.strip().upper().lstrip("$")
    if not ticker:
        return None

    yahoo_symbol = YAHOO_SYMBOLS.get(ticker, ticker)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}"
    params = {"range": range_value, "interval": interval}
    headers = {"User-Agent": "Mozilla/5.0 CronisphereNews/1.0"}

    try:
        response = requests.get(url, params=params, headers=headers, timeout=(5, 20))
        response.raise_for_status()
        payload = response.json()
        result = ((payload.get("chart") or {}).get("result") or [None])[0]
        if not result:
            return None
        meta: dict[str, Any] = result.get("meta") or {}
        quote = (((result.get("indicators") or {}).get("quote") or [{}])[0]) or {}
        closes = [float(value) for value in quote.get("close") or [] if value is not None]
        if len(closes) < 2:
            return None

        price = float(meta.get("regularMarketPrice") or closes[-1])
        previous_close = float(closes[-2])
        change = price - previous_close
        change_pct = (change / previous_close * 100) if previous_close else 0.0
        timestamp = int(meta.get("regularMarketTime") or datetime.now(timezone.utc).timestamp())
        as_of = datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
        return MarketTape(
            ticker=ticker,
            yahoo_symbol=yahoo_symbol,
            name=str(meta.get("shortName") or meta.get("longName") or ticker),
            currency=str(meta.get("currency") or "USD"),
            price=price,
            previous_close=previous_close,
            change=change,
            change_pct=change_pct,
            closes=closes,
            as_of=as_of,
        )
    except Exception:
        return None
