import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from datetime import datetime, timedelta, time as clock_time, timezone

import aiohttp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "server"))
os.environ.setdefault("DASHHUB_DATA", tempfile.mkdtemp())
from dashhub import i18n  # noqa: E402

i18n.set_language("en")
spec = importlib.util.spec_from_file_location("markets_plugin", HERE / "plugin.py")
markets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(markets)
markets.GAP = 0

BTC = {"id": "bitcoin", "name": "Bitcoin", "symbol": "btc", "current_price": 97000.5, "price_change_percentage_24h": -1.25,
       "sparkline_in_7d": {"price": list(range(1, 169))}}
ETH = {"id": "ethereum", "name": "Ethereum", "symbol": "eth", "current_price": 3500, "price_change_percentage_24h": 2.5, "sparkline_in_7d": None}
AAPL = {"symbol": "AAPL", "name": "Apple Inc", "currency": "USD", "close": "230.10", "percent_change": "0.84", "is_market_open": False}
SERIES = {"meta": {"symbol": "AAPL"}, "status": "ok",
          "values": [{"datetime": "2026-12-17 15:30:00", "close": "230.10"}, {"datetime": "2026-12-17 14:30:00", "close": "229.00"}]}


class Response:
    def __init__(self, body=None, status=200):
        self.body, self.status = body, status

    async def __aenter__(self):
        if isinstance(self.body, Exception):
            raise self.body
        return self

    async def __aexit__(self, *_):
        return False

    def raise_for_status(self):
        if self.status >= 400:
            raise aiohttp.ClientResponseError(None, (), status=self.status)

    async def json(self, content_type=None):
        return self.body


class Http:
    def __init__(self):
        self.calls, self.routes = [], {}

    def get(self, url, params=None, headers=None, allow_redirects=False):
        self.calls.append((url, dict(params or {}), dict(headers or {}), time.monotonic()))
        answer = self.routes.get(url)
        return answer(params or {}) if callable(answer) else answer or Response(aiohttp.ClientConnectionError("offline"))


class Host:
    def __init__(self):
        self.state, self.data, self.http = {}, Path(tempfile.mkdtemp()), Http()
        self.deck = {"pages": [{"widgets": []}]}

    def set_state(self, key, value):
        self.state[key] = json.loads(json.dumps(value))


class Req:
    def __init__(self, **query):
        self.query = query


def watch(*values):
    return {"type": "markets.watch", "assets": [{"value": v, "label": v} for v in values]}


def pure():
    assert markets.parse("crypto:bitcoin") == ("crypto", "bitcoin", "crypto_bitcoin")
    assert markets.parse("crypto:usd-coin")[2] == "crypto_usd-coin"
    assert markets.parse("stock:BRK.B") == ("stock", "BRK.B", "stock_brk-b")
    for bad in ("crypto:Bitcoin", "crypto:", "crypto:../x", "stock:aapl", "stock:-X", "fiat:usd", "", None, "stock:" + "A" * 21):
        assert markets.parse(bad) is None, bad
    chart = markets.hours([1, 2, None, 4], 3600 * 10)
    assert [p["price"] for p in chart] == [1, 2, 4] and len(chart[0]["time"]) == 5
    assert markets.number("1.5") == 1.5 and markets.number(None) is None and markets.number("x") is None


async def main():
    pure()
    host = Host()
    http = host.http
    plugin = markets.Markets(host, HERE)
    plugin.config = {"currency": "usd", "stock_key": ""}
    await plugin.start()
    state = lambda: host.state["markets"]  # noqa: E731
    assert state()["assets"] == {} and state()["stocks_need_key"] and state()["currency"] == "usd"

    await plugin.poll()
    assert http.calls == []

    coins = markets.COINGECKO + "/coins/markets"
    http.routes[coins] = lambda p: Response([c for c in (BTC, ETH, {"id": "../evil"}) if c["id"] in p["ids"].split(",") or c["id"] == "../evil"])
    host.deck["pages"][0]["widgets"] = [watch("crypto:bitcoin", "stock:AAPL", "nonsense"), {"type": "button"}]
    await plugin.poll()
    assert len(http.calls) == 1 and http.calls[0][1]["ids"] == "bitcoin" and http.calls[0][1]["vs_currency"] == "usd"
    assert http.calls[0][1]["sparkline"] == "true" and "Authorization" not in http.calls[0][2]
    btc = state()["assets"]["crypto_bitcoin"]
    assert btc["price"] == 97000.5 and btc["change"] == -1.25 and btc["symbol"] == "BTC" and btc["currency"] == "USD"
    assert btc["value"] == "crypto:bitcoin" and [p["price"] for p in btc["chart"]] == list(range(144, 169))
    assert list(state()["assets"]) == ["crypto_bitcoin"] and state()["problem"] is None

    await plugin.poll()
    assert len(http.calls) == 1
    host.deck["pages"][0]["widgets"].append(watch("crypto:ethereum"))
    await plugin.poll()
    assert len(http.calls) == 2 and http.calls[1][1]["ids"] == "bitcoin,ethereum"
    assert state()["assets"]["crypto_ethereum"]["chart"] == []

    host.deck["pages"][0]["widgets"].pop()
    plugin.config["currency"] = "eur"
    await plugin.configure()
    await plugin.poll()
    assert http.calls[-1][1]["vs_currency"] == "eur" and state()["assets"]["crypto_bitcoin"]["currency"] == "EUR"
    assert "crypto_ethereum" not in state()["assets"] and state()["currency"] == "eur"

    plugin.due["crypto"] = 0
    http.routes[coins] = Response(status=429)
    await plugin.poll()
    assert "slow down" in state()["problem"] and plugin.paused["crypto"] > time.time()
    calls = len(http.calls)
    await plugin.poll()
    assert len(http.calls) == calls and state()["assets"]["crypto_bitcoin"]["price"] == 97000.5
    plugin.paused["crypto"] = 0
    http.routes[coins] = Response(aiohttp.ClientConnectionError("down"))
    await plugin.poll()
    assert "CoinGecko isn't answering" in state()["problem"] and plugin.status() == state()["problem"]
    http.routes[coins] = lambda p: Response([BTC])

    plugin.config["stock_key"] = "secret-key"
    await plugin.configure()
    http.routes[markets.TWELVE + "/quote"] = Response(AAPL)
    http.routes[markets.TWELVE + "/time_series"] = Response(SERIES)
    await plugin.poll()
    quote = [c for c in http.calls if c[0].endswith("/quote")][-1]
    assert quote[1] == {"symbol": "AAPL"} and quote[2]["Authorization"] == "apikey secret-key"
    assert all("secret-key" not in json.dumps(c[1]) for c in http.calls)
    aapl = state()["assets"]["stock_aapl"]
    assert aapl["price"] == 230.1 and aapl["change"] == 0.84 and aapl["currency"] == "USD" and not state()["stocks_need_key"]
    assert [p["price"] for p in aapl["chart"]] == [229.0, 230.1] and aapl["chart"][0]["time"] == "14:30"
    assert plugin.due["stock"] > time.time() + 3000 and "secret-key" not in json.dumps(host.state)

    host.deck["pages"][0]["widgets"] = [watch("stock:AAPL", "stock:MSFT")]
    open_now = {**AAPL, "is_market_open": True}
    http.routes[markets.TWELVE + "/quote"] = Response({"AAPL": open_now, "MSFT": {"status": "error", "code": 404}})
    http.routes[markets.TWELVE + "/time_series"] = Response({"AAPL": SERIES, "MSFT": {"status": "error"}})
    await plugin.poll()
    assert [c for c in http.calls if c[0].endswith("/quote")][-1][1] == {"symbol": "AAPL,MSFT"}
    assert list(state()["assets"]) == ["stock_aapl"] and plugin.due["stock"] < time.time() + 1000

    plugin.due["stock"] = 0
    http.routes[markets.TWELVE + "/quote"] = Response({"status": "error", "code": 401, "message": "bad key"})
    await plugin.poll()
    assert "refused the API key" in state()["problem"] and plugin.due["stock"] > time.time()

    http.routes[markets.COINGECKO + "/search"] = Response({"coins": [{"id": "bitcoin", "name": "Bitcoin", "symbol": "btc"},
                                                                     {"id": "Bad Id", "name": "x", "symbol": "x"}]})
    http.routes[markets.TWELVE + "/symbol_search"] = Response({"data": [
        {"symbol": "AAPL", "instrument_name": "Apple Inc", "exchange": "NASDAQ"},
        {"symbol": "AAPL", "instrument_name": "Apple Inc", "exchange": "BMV"},
        {"symbol": "-x", "instrument_name": "Bad"}]})
    found = json.loads((await plugin._search(Req(q="ap"))).text)
    assert [f["value"] for f in found] == ["crypto:bitcoin", "stock:AAPL"]
    assert found[0]["label"] == "Bitcoin (BTC)" and found[1]["label"] == "Apple Inc (AAPL · NASDAQ)" and found[1]["group"] == "Stocks"
    calls = len(http.calls)
    assert json.loads((await plugin._search(Req(q="AP"))).text) == found and len(http.calls) == calls
    assert json.loads((await plugin._search(Req(q=" "))).text) == [] and len(http.calls) == calls
    plugin.config["stock_key"] = ""
    http.routes[markets.COINGECKO + "/search"] = Response(aiohttp.ClientConnectionError("down"))
    assert json.loads((await plugin._search(Req(q="eth"))).text) == []
    assert not any(c[0].endswith("/symbol_search") for c in http.calls[calls:])

    markets.GAP = 0.05
    plugin.last["crypto"] = 0
    http.routes[markets.COINGECKO + "/search"] = Response({"coins": []})
    await asyncio.gather(plugin._search(Req(q="one")), plugin._search(Req(q="two")))
    first, second = http.calls[-2][3], http.calls[-1][3]
    assert second - first >= 0.045
    print("markets: ok")


async def alpaca_case():
    markets.GAP = 0
    host = Host()
    plugin = markets.Markets(host, HERE)
    plugin.config = {"stock_provider": "alpaca", "alpaca_key": "test-id", "alpaca_secret": "test-secret", "alpaca_feed": "delayed"}
    await plugin.start()
    host.deck["pages"][0]["widgets"] = [watch("stock:AAPL", "stock:MSFT")]
    day = datetime.now(timezone.utc).astimezone(markets.NEW_YORK).date() - timedelta(days=1)
    previous = day - timedelta(days=1)
    def bar(date, hour, minute, price):
        return {"t": datetime.combine(date, clock_time(hour, minute), markets.NEW_YORK).isoformat(), "c": price}
    calendar = [{"date": d.isoformat(), "open": "09:30", "close": "16:00"} for d in (previous, day)]
    host.http.routes[markets.ALPACA_PAPER + "/calendar"] = Response(calendar)
    rows = [bar(previous, 15, 55, 100), bar(day, 9, 30, 105), bar(day, 15, 55, 110), bar(day, 17, 0, 112)]
    host.http.routes[markets.ALPACA + "/stocks/bars"] = Response({"bars": {"AAPL": rows, "MSFT": rows}})
    await plugin.poll()
    current = host.state["markets"]
    assert current["stock_provider"] == "alpaca" and not current["stocks_need_key"] and current["problem"] is None
    stock = current["assets"]["stock_aapl"]
    assert stock["price"] == 112 and stock["regular_price"] == 110 and stock["session"] == "post"
    assert stock["change"] == 12 and stock["extended_change"] == 1.82 and stock["delayed"]
    assert stock["chart"][-1]["price"] == 112 and len(stock["chart"]) == 3
    call = [c for c in host.http.calls if c[0].endswith("/stocks/bars")][-1]
    assert call[1]["symbols"] == "AAPL,MSFT" and call[1]["feed"] == "sip" and call[2]["APCA-API-KEY-ID"] == "test-id"
    assert datetime.fromisoformat(call[1]["end"]) < datetime.now(timezone.utc) - timedelta(minutes=15)
    assert "test-secret" not in json.dumps(current) and "test-secret" not in json.dumps(call[1])
    schedule = {previous: (clock_time(9, 30), clock_time(16)), day: (clock_time(9, 30), clock_time(13))}
    before = markets.alpaca_asset("AAPL", "Apple", [rows[0], bar(day, 8, 0, 102)], schedule, True, time.time())
    assert before["session"] == "pre" and before["extended_change"] == 2 and before["regular_price"] == 100
    early = markets.alpaca_asset("AAPL", "Apple", [rows[0], bar(day, 12, 55, 110), bar(day, 14, 0, 112)], schedule, True, time.time())
    assert early["session"] == "post" and early["extended_change"] == 1.82
    plugin.config["alpaca_feed"] = "auto"
    await plugin.configure()
    recent_rows = rows[:-1] + [bar(day, 16, 40, 112)]
    host.http.routes[markets.ALPACA + "/stocks/bars"] = Response({"bars": {"AAPL": recent_rows, "MSFT": recent_rows}})
    latest = {"t": datetime.combine(day, clock_time(16, 55), markets.NEW_YORK).isoformat(), "p": 114}
    stale = {"t": datetime.combine(day, clock_time(16, 30), markets.NEW_YORK).isoformat(), "p": 111}
    sip = {"t": datetime.combine(day, clock_time(16, 46), markets.NEW_YORK).isoformat(), "p": 113}
    host.http.routes[markets.ALPACA + "/stocks/trades/latest"] = lambda p: Response(
        {"trades": {"AAPL": latest, "MSFT": stale}} if p["feed"] == "iex"
        else {"trades": {"AAPL": sip, "MSFT": sip}})
    await plugin.poll()
    stock = host.state["markets"]["assets"]["stock_aapl"]
    assert stock["price"] == 114 and stock["feed"] == "iex" and not stock["delayed"]
    assert stock["regular_price"] == 110 and stock["extended_change"] == 3.64
    assert stock["quote_time"] == datetime.fromisoformat(latest["t"]).timestamp()
    msft = host.state["markets"]["assets"]["stock_msft"]
    assert msft["price"] == 113 and msft["quote_exact"] and msft["delayed"]
    assert msft["quote_time"] == datetime.fromisoformat(sip["t"]).timestamp()
    host.http.routes[markets.ALPACA_PAPER + "/assets/AAPL"] = Response({"class": "us_equity", "symbol": "AAPL", "name": "Apple Inc."})
    found = json.loads((await plugin._search(Req(q="aapl"))).text)
    assert found[0]["value"] == "stock:AAPL" and found[0]["label"] == "Apple Inc. (AAPL)"
    print("Alpaca extended-hours quotes, early closes, delayed SIP, search and secret handling: ok")


async def studio_case():
    folder = HERE.parent / "marketstudio"
    spec = importlib.util.spec_from_file_location("marketstudio_plugin", folder / "plugin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    host = Host()
    native = markets.Markets(host, HERE)
    host.plugins = {"markets": native}
    host.kick = lambda plugin_id: None
    studio = module.MarketStudio(host, folder)
    host.deck["pages"][0]["widgets"] = [
        watch("stock:AAPL"),
        {**watch("stock:AAPL", "stock:MSFT"), "type": "marketstudio.watch"},
        {"type": "stack", "children": [{**watch("crypto:bitcoin"), "type": "marketstudio.watch"}]},
    ]
    await native.start()
    assert set(native._wanted()) == {"stock_aapl"}
    await studio.start()
    assert set(native._wanted()) == {"stock_aapl", "stock_msft", "crypto_bitcoin"}
    original = i18n.translate_widget(native.widgets[0], HERE / "locales")
    assert studio.widgets == [{**original, "type": "marketstudio.watch"}]
    assert studio.presets[0]["widget"]["type"] == "marketstudio.watch"
    await studio.stop()
    assert set(native._wanted()) == {"stock_aapl"}
    print("Market Studio inherits native fields and shares polling: ok")


asyncio.run(main())
asyncio.run(alpaca_case())
asyncio.run(studio_case())
