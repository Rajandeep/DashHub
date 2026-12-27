import asyncio
import re
import time
from datetime import datetime, timedelta, time as clock_time, timezone
from zoneinfo import ZoneInfo
from urllib.parse import quote

import aiohttp
from aiohttp import web

from dashhub.api import Plugin, field, preset

COINGECKO = "https://api.coingecko.com/api/v3"
TWELVE = "https://api.twelvedata.com"
ALPACA = "https://data.alpaca.markets/v2"
ALPACA_PAPER = "https://paper-api.alpaca.markets/v2"
ALPACA_LIVE = "https://api.alpaca.markets/v2"
NEW_YORK = ZoneInfo("America/New_York")
ALPACA_INTERVAL = 60
HEADERS = {"User-Agent": "DashHub markets", "Accept": "application/json"}
EVERY = {"crypto": 120, "stock": 900}
CLOSED_EVERY = 3600
SOURCES = {"crypto": "CoinGecko", "stock": "Twelve Data"}
# The keyless CoinGecko API allows a few calls a minute and Twelve Data's free plan 8: space them out, and back off on a 429.
GAP = 2.5
BACKOFF = 300
SEARCH_KEEP = 600
CURRENCIES = ("usd", "eur", "gbp", "chf", "jpy", "cad", "aud", "cny", "inr", "krw", "brl")
COIN = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
TICKER = re.compile(r"[A-Z0-9][A-Z0-9./-]{0,19}")
BITCOIN = {"value": "crypto:bitcoin", "label": "Bitcoin (BTC)"}
ETHER = {"value": "crypto:ethereum", "label": "Ethereum (ETH)"}


class Busy(Exception):
    pass


def parse(value):
    kind, _, ident = str(value or "").partition(":")
    if (kind == "crypto" and COIN.fullmatch(ident)) or (kind == "stock" and TICKER.fullmatch(ident)):
        return kind, ident, f"{kind}_{re.sub(r'[^a-z0-9-]', '-', ident.lower())}"
    return None


def number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def hours(prices, end):
    return [{"time": time.strftime("%H:%M", time.localtime(end - 3600 * (len(prices) - 1 - i))), "price": p}
            for i, p in enumerate(prices) if isinstance(p, (int, float))]


def change_percent(price, base):
    return round((price / base - 1) * 100, 2) if price is not None and base else None


def stock_session(at, calendar):
    opened, closed = calendar[at.date()]
    clock = at.time()
    return "overnight" if clock < clock_time(4) or clock >= clock_time(21) else "pre" if clock < opened else "regular" if clock < closed else "post"


def alpaca_asset(symbol, name, rows, calendar, delayed, updated, latest=None, latest_sip=None):
    points = []
    for row in rows:
        try:
            at = datetime.fromisoformat(row["t"]).astimezone(NEW_YORK)
            price = number(row["c"])
            if price is None or not 0 < price < float("inf") or at.date() not in calendar:
                continue
            points.append((at, price, stock_session(at, calendar)))
        except (KeyError, TypeError, ValueError):
            continue
    points.sort(key=lambda p: p[0])
    feed = "sip"
    exact = False
    for trade, source in ((latest_sip, "sip"), (latest, "iex")):
        if not trade:
            continue
        try:
            at = datetime.fromisoformat(trade["t"]).astimezone(NEW_YORK)
            price = number(trade["p"])
            last = points[-1][0] if points else None
            if source == "iex" and last is not None and not exact:
                last += timedelta(minutes=5)
            if (price is not None and 0 < price < float("inf")
                    and at.date() in calendar and (last is None or at >= last)):
                points.append((at, price, stock_session(at, calendar)))
                feed, exact = source, True
        except (KeyError, TypeError, ValueError):
            pass
    if not points:
        return None
    at, price, session = points[-1]
    closes = {stamp.date(): close for stamp, close, phase in points if phase == "regular"}
    previous = [day for day in closes if day < at.date()]
    previous_close = closes[max(previous)] if previous else None
    regular_price = closes.get(at.date())
    if session == "pre" or session == "overnight" and at.time() < clock_time(4):
        regular_price = previous_close
    # Wait for consolidated closing data before calculating the after-hours change.
    if delayed and feed == "iex" and session == "post":
        closed = datetime.combine(at.date(), calendar[at.date()][1], NEW_YORK)
        if updated < closed.timestamp() + 15 * 60 + 10:
            regular_price = None
    return {"value": f"stock:{symbol}", "kind": "stock", "name": name, "symbol": symbol,
            "price": price, "change": change_percent(price, previous_close), "currency": "USD",
            "regular_price": regular_price, "extended_change": change_percent(price, regular_price) if session != "regular" else None,
            "session": session, "delayed": delayed and feed == "sip", "feed": feed, "quote_exact": exact,
            "quote_time": (at if exact else at + timedelta(minutes=5)).timestamp(), "updated": updated,
            "chart": [{"time": stamp.strftime("%H:%M"), "price": close} for stamp, close, _ in points if stamp.date() == at.date()]}


class Markets(Plugin):
    id = "markets"
    keywords = ["Bitcoin", "Ethereum", "CoinGecko", "Twelve Data"]
    name = "markets.name"
    description = "markets.description"
    icon = "coin"
    scope = "network"
    on_demand = True
    interval = 60
    settings = [
        field("currency", "markets.currency", kind="select", default="usd", choices=[[c, c.upper()] for c in CURRENCIES], quick=True,
              help="markets.currency_help"),
        field("stock_provider", "markets.stock_provider", kind="select", default="twelve", choices=[["twelve", "Twelve Data"], ["alpaca", "Alpaca"]], quick=True),
        field("stock_key", "markets.stock_key", kind="secret", quick=True, help="markets.stock_key_help"),
        field("alpaca_key", "markets.alpaca_key", kind="secret", help="markets.alpaca_key_help"),
        field("alpaca_secret", "markets.alpaca_secret", kind="secret", help="markets.alpaca_key_help"),
        field("alpaca_account", "markets.alpaca_account", kind="select", default="paper", choices=[["paper", "Paper"], ["live", "Live"]]),
        field("alpaca_feed", "markets.alpaca_feed", kind="select", default="auto", choices=[["auto", "Automatic IEX + delayed SIP (free)"], ["delayed", "Delayed SIP (free)"], ["live", "Real-time SIP (paid)"]]),
    ]
    widgets = [dict(type="markets.watch", may=[], label="markets.watch", icon="coin", w=4, h=2, fields=[
        field("assets", "markets.assets", kind="remote", multi=True, url="/p/markets/search?q={query}", default=[BITCOIN],
              help="markets.assets_help"),
    ])]
    presets = [preset("markets.crypto_prices", "coin", "markets.watch", w=4, h=4, assets=[BITCOIN, ETHER])]

    async def start(self):
        self.assets, self.found, self.problem = {}, {}, None
        self.calendar_day, self.calendar, self.stock_names = None, {}, {}
        self.due, self.asked = {"crypto": 0, "stock": 0}, {"crypto": (), "stock": ()}
        self.paused, self.last = {"crypto": 0, "stock": 0}, {"crypto": 0, "stock": 0}
        self.gates = {"crypto": asyncio.Lock(), "stock": asyncio.Lock()}
        self._publish()

    async def configure(self):
        self.assets, self.problem, self.found = {}, None, {}
        self.calendar_day, self.calendar, self.stock_names = None, {}, {}
        self.paused = {"crypto": 0, "stock": 0}
        self.due, self.asked = {"crypto": 0, "stock": 0}, {"crypto": (), "stock": ()}

    def status(self):
        return self.problem or self.error

    def _currency(self):
        cur = str(self.config.get("currency") or "usd").lower()
        return cur if cur in CURRENCIES else "usd"

    def _key(self):
        return str(self.config.get("stock_key") or "").strip()

    def _provider(self):
        return "alpaca" if self.config.get("stock_provider") == "alpaca" else "twelve"

    def _stock_ready(self):
        if self._provider() == "alpaca":
            return all(str(self.config.get(key) or "").strip() for key in ("alpaca_key", "alpaca_secret"))
        return bool(self._key())

    def _alpaca_base(self):
        return ALPACA_LIVE if self.config.get("alpaca_account") == "live" else ALPACA_PAPER

    def _publish(self):
        self.publish({"assets": self.assets, "currency": self._currency(), "stocks_need_key": not self._stock_ready(),
                      "stock_provider": self._provider(), "problem": self.problem})

    def _wanted(self):
        out = {}
        for w in self.deck_widgets("watch"):
            for a in w.get("assets") or []:
                found = parse(a.get("value") if isinstance(a, dict) else a)
                if found:
                    out[found[2]] = found
        return out

    async def _get(self, api, url, **params):
        if time.time() < self.paused[api]:
            raise Busy()
        async with self.gates[api]:
            wait = self.last[api] + GAP - time.monotonic()
            if wait > 0:
                await asyncio.sleep(wait)
            self.last[api] = time.monotonic()
            auth = {}
            if api == "stock" and url.startswith(TWELVE + "/"):
                auth = {"Authorization": f"apikey {self._key()}"}
            elif api == "stock" and any(url.startswith(base + "/") for base in (ALPACA, ALPACA_PAPER, ALPACA_LIVE)):
                auth = {"APCA-API-KEY-ID": str(self.config.get("alpaca_key") or "").strip(),
                        "APCA-API-SECRET-KEY": str(self.config.get("alpaca_secret") or "").strip()}
            elif api == "stock":
                raise ValueError("Unknown stock service")
            async with self.http.get(url, params=params, headers={**HEADERS, **auth}, allow_redirects=False) as r:
                if r.status == 429:
                    self.paused[api] = time.time() + BACKOFF
                    raise Busy()
                if api == "stock" and r.status in (401, 403):
                    raise PermissionError()
                r.raise_for_status()
                data = await r.json(content_type=None)
        if isinstance(data, dict) and data.get("status") == "error":
            if data.get("code") == 429:
                self.paused[api] = time.time() + BACKOFF
                raise Busy()
            raise PermissionError() if data.get("code") in (401, 403) else ValueError()
        return data

    async def poll(self):
        wanted, now = self._wanted(), time.time()
        stock_fetch = self._alpaca_stocks if self._provider() == "alpaca" else self._stocks
        for kind, fetch in (("crypto", self._crypto), ("stock", stock_fetch)):
            ids = tuple(sorted(i for k, i, _ in wanted.values() if k == kind))
            if not ids or (now < self.due[kind] and ids == self.asked[kind]) or (kind == "stock" and not self._stock_ready()):
                continue
            try:
                wait = await fetch(ids)
                self.problem = None
                self.due[kind], self.asked[kind] = now + (wait or EVERY[kind]), ids
            except Busy:
                self.problem = self.t("markets.slow_down")
            except PermissionError:
                self.problem = self.t("markets.alpaca_key_refused" if self._provider() == "alpaca" else "markets.key_refused")
                self.due[kind], self.asked[kind] = now + EVERY[kind], ids
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError, AttributeError):
                self.problem = self.t("markets.unreachable", name="Alpaca" if kind == "stock" and self._provider() == "alpaca" else SOURCES[kind])
        self.assets = {k: v for k, v in self.assets.items() if k in wanted}
        self._publish()

    async def _crypto(self, ids):
        cur = self._currency()
        rows = await self._get("crypto", f"{COINGECKO}/coins/markets", vs_currency=cur, ids=",".join(ids), sparkline="true",
                               price_change_percentage="24h")
        now = time.time()
        for c in rows:
            found = parse(f"crypto:{c.get('id')}")
            if not found:
                continue
            prices = ((c.get("sparkline_in_7d") or {}).get("price") or [])[-25:]
            self.assets[found[2]] = {"value": f"crypto:{c['id']}", "kind": "crypto", "name": str(c.get("name") or c["id"]),
                                     "symbol": str(c.get("symbol") or "").upper(), "price": number(c.get("current_price")),
                                     "change": number(c.get("price_change_percentage_24h")), "currency": cur.upper(),
                                     "chart": hours(prices, now), "updated": now}

    async def _stocks(self, symbols):
        joined = ",".join(symbols)
        quotes = await self._get("stock", f"{TWELVE}/quote", symbol=joined)
        series = await self._get("stock", f"{TWELVE}/time_series", symbol=joined, interval="1h", outputsize="24")
        if len(symbols) == 1:
            quotes, series = {symbols[0]: quotes}, {symbols[0]: series}
        now = time.time()
        for symbol in symbols:
            q, s = quotes.get(symbol) or {}, series.get(symbol) or {}
            if q.get("status") == "error" or number(q.get("close")) is None:
                continue
            closes = [number(v.get("close")) for v in reversed(s.get("values") or []) if isinstance(v, dict)]
            chart = [{"time": str(v.get("datetime", ""))[11:16], "price": c} for v, c in zip(reversed(s.get("values") or []), closes) if c is not None]
            self.assets[parse(f"stock:{symbol}")[2]] = {
                "value": f"stock:{symbol}", "kind": "stock", "name": str(q.get("name") or symbol), "symbol": symbol,
                "price": number(q.get("close")), "change": number(q.get("percent_change")), "currency": str(q.get("currency") or "").upper(),
                "chart": chart, "open": bool(q.get("is_market_open")), "updated": now}
        return None if any(self.assets.get(parse(f"stock:{s}")[2], {}).get("open") for s in symbols) else CLOSED_EVERY

    async def _alpaca_calendar(self, day):
        if self.calendar_day != day:
            rows = await self._get("stock", self._alpaca_base() + "/calendar", start=(day - timedelta(days=12)).isoformat(), end=day.isoformat())
            if not isinstance(rows, list):
                raise ValueError("Market calendar")
            calendar = {}
            for row in rows:
                if not isinstance(row, dict):
                    continue
                calendar[datetime.fromisoformat(row["date"]).date()] = (clock_time.fromisoformat(row["open"]), clock_time.fromisoformat(row["close"]))
            self.calendar_day, self.calendar = day, calendar
        return self.calendar

    async def _alpaca_stocks(self, symbols):
        feed = self.config.get("alpaca_feed") or "auto"
        delayed = feed != "live"
        now = datetime.now(timezone.utc)
        # Use completed five-minute bars. Free SIP history is at least 15 minutes delayed.
        cutoff = now - timedelta(minutes=15 if delayed else 0, seconds=10)
        end = cutoff.replace(minute=cutoff.minute // 5 * 5, second=0, microsecond=0) - timedelta(minutes=5)
        calendar = await self._alpaca_calendar(now.astimezone(NEW_YORK).date())
        days = sorted(calendar)[-3:]
        if not days:
            raise ValueError("Market calendar is empty")
        start = datetime.combine(days[0], clock_time(4), NEW_YORK).astimezone(timezone.utc)
        params = {"symbols": ",".join(symbols), "feed": "sip", "timeframe": "5Min", "start": start.isoformat(),
                  "end": end.isoformat(), "limit": "10000", "adjustment": "split"}
        bars = {symbol: [] for symbol in symbols}
        token = None
        while True:
            reply = await self._get("stock", ALPACA + "/stocks/bars", **params, **({"page_token": token} if token else {}))
            if not isinstance(reply, dict) or not isinstance(reply.get("bars"), dict):
                raise ValueError("Stock bars")
            for symbol, rows in reply["bars"].items():
                if symbol in bars and isinstance(rows, list):
                    bars[symbol].extend(rows)
            token = reply.get("next_page_token")
            if not token:
                break
        trades = await self._latest_trades(symbols, "iex") if feed == "auto" else {}
        sip = await self._latest_trades(symbols, "delayed_sip" if delayed else "sip")
        for symbol, rows in bars.items():
            value = alpaca_asset(symbol, self.stock_names.get(symbol, symbol), rows, calendar, delayed, now.timestamp(), trades.get(symbol), sip.get(symbol))
            if value is not None:
                self.assets[parse(f"stock:{symbol}")[2]] = value
        return ALPACA_INTERVAL

    async def _latest_trades(self, symbols, feed):
        try:
            reply = await self._get("stock", ALPACA + "/stocks/trades/latest", symbols=",".join(symbols), feed=feed)
            if isinstance(reply.get("trades"), dict):
                return reply["trades"]
        except (Busy, aiohttp.ClientError, asyncio.TimeoutError, ValueError, PermissionError, AttributeError):
            pass
        return {}

    def routes(self):
        return [("GET", "search", self._search)]

    async def _search(self, req):
        q = req.query.get("q", "").strip()[:40]
        if not q:
            return web.json_response([])
        cache = (q.lower(), self._provider(), self._stock_ready())
        hit = self.found.get(cache)
        if hit and time.time() - hit[0] < SEARCH_KEEP:
            return web.json_response(hit[1])
        out = []
        try:
            coins = (await self._get("crypto", f"{COINGECKO}/search", query=q)).get("coins") or []
            out += [{"value": f"crypto:{c['id']}", "label": f"{c.get('name') or c['id']} ({str(c.get('symbol') or '').upper()})",
                     "icon": "coin", "group": self.t("markets.crypto")} for c in coins[:10] if parse(f"crypto:{c.get('id')}")]
        except (Busy, aiohttp.ClientError, asyncio.TimeoutError, ValueError, PermissionError, AttributeError):
            pass
        if self._stock_ready() and self._provider() == "alpaca":
            symbol = q.upper()
            if TICKER.fullmatch(symbol):
                try:
                    asset = await self._get("stock", self._alpaca_base() + f"/assets/{quote(symbol, safe='')}")
                    if isinstance(asset, dict) and asset.get("class") == "us_equity" and asset.get("symbol") == symbol:
                        name = str(asset.get("name") or symbol)
                        self.stock_names[symbol] = name
                        out.insert(0, {"value": f"stock:{symbol}", "label": f"{name} ({symbol})", "icon": "chart", "group": self.t("markets.stocks")})
                except (Busy, aiohttp.ClientError, asyncio.TimeoutError, ValueError, PermissionError, AttributeError):
                    pass
        elif self._stock_ready():
            try:
                rows = (await self._get("stock", f"{TWELVE}/symbol_search", symbol=q, outputsize="20")).get("data") or []
                seen = set()
                for x in rows:
                    symbol = str(x.get("symbol") or "")
                    if TICKER.fullmatch(symbol) and symbol not in seen and len(seen) < 10:
                        seen.add(symbol)
                        out.append({"value": f"stock:{symbol}", "label": f"{x.get('instrument_name') or symbol} ({' · '.join(filter(None, (symbol, x.get('exchange'))))})",
                                    "icon": "chart", "group": self.t("markets.stocks")})
            except (Busy, aiohttp.ClientError, asyncio.TimeoutError, ValueError, PermissionError, AttributeError):
                pass
        if out:
            self.found[cache] = (time.time(), out)
            while len(self.found) > 200:
                self.found.pop(next(iter(self.found)))
        return web.json_response(out)
