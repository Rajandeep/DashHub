"""Read-only ESPN football data and native DashHub match widgets."""

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web
from dashhub.api import Plugin, field

BASE = "https://site.api.espn.com/apis/site/v2/sports/soccer"
TABLE = "https://site.api.espn.com/apis/v2/sports/soccer"
LEAGUES = {"eng.1": "Premier League", "esp.1": "La Liga", "uefa.champions": "Champions League"}
IDS = re.compile(r"\d{1,20}\Z")
COLOR = re.compile(r"[0-9a-fA-F]{6}\Z")
STAT_NAMES = {"possessionPct": "Possession", "totalShots": "Shots", "shotsOnTarget": "Shots on target", "wonCorners": "Corners", "foulsCommitted": "Fouls", "yellowCards": "Yellow cards", "redCards": "Red cards", "totalPasses": "Passes", "accuratePasses": "Accurate passes", "saves": "Saves", "expectedGoals": "Expected goals"}


def parse_date(raw):
    try:
        value = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return value.astimezone(timezone.utc) if value.tzinfo else None
    except ValueError:
        return None


def iso_now():
    return datetime.now(timezone.utc).isoformat()


def team(raw, competitor=None):
    competitor = competitor or {}
    ident = str(raw.get("id", ""))
    color = str(raw.get("color", ""))
    score = competitor.get("score")
    penalties = competitor.get("shootoutScore")
    return {"id": ident, "name": str(raw.get("displayName") or raw.get("name") or "Team")[:100],
            "abbr": str(raw.get("abbreviation") or "TBD")[:8],
            "logo": f"https://a.espncdn.com/i/teamlogos/soccer/500/{ident}.png" if IDS.fullmatch(ident) else "",
            "color": f"#{color}" if COLOR.fullmatch(color) else "#7894b1", "score": score, "penalties": penalties}


def normalize(event, league):
    ident = str(event.get("id", ""))
    date = parse_date(event.get("date"))
    competition = (event.get("competitions") or [{}])[0]
    sides = {c.get("homeAway"): c for c in competition.get("competitors", []) if isinstance(c, dict)}
    if not date or not IDS.fullmatch(ident) or not all(sides.get(side, {}).get("team") for side in ("home", "away")):
        return None
    status = (competition.get("status") or event.get("status") or {}).get("type", {})
    state = status.get("state") if status.get("state") in ("pre", "in", "post") else "pre"
    clubs = {side: team(sides[side]["team"], sides[side]) for side in ("home", "away")}
    if state == "pre":
        for club in clubs.values():
            club["score"] = None
            club["penalties"] = None
    postponed = bool(re.search(r"POSTPONED|CANCEL|SUSPENDED|DELAYED", str(status.get("name", "")), re.I))
    return {"id": ident, "league": league, "leagueName": LEAGUES[league], "date": date.isoformat(), "state": state,
            "status": str(status.get("shortDetail") or status.get("description") or "Scheduled")[:100],
            "postponed": postponed, "venue": str((competition.get("venue") or {}).get("fullName", ""))[:120], **clubs}


def detail(data, match):
    box = (data.get("boxscore") or {}).get("teams") or []
    side_stats = {side: {} for side in ("home", "away")}
    for item in box:
        side = item.get("homeAway") or next((s for s in side_stats if str(item.get("team", {}).get("id")) == match[s]["id"]), None)
        if side in side_stats:
            side_stats[side] = {s.get("name"): s.get("displayValue", s.get("value")) for s in item.get("statistics", [])}
    stats = [{"label": label, "home": side_stats["home"].get(key), "away": side_stats["away"].get(key), "percent": key == "possessionPct"}
             for key, label in STAT_NAMES.items() if key in side_stats["home"] or key in side_stats["away"]]
    timeline = []
    seen = set()
    events = data.get("keyEvents") or (data.get("header", {}).get("competitions") or [{}])[0].get("details") or []
    for e in events:
        kind = str((e.get("type") or {}).get("type") or (e.get("type") or {}).get("text") or "").lower()
        event_type = "Goal" if e.get("scoringPlay") or "goal" in kind else "Red card" if e.get("redCard") or "red-card" in kind else "Yellow card" if e.get("yellowCard") or "yellow-card" in kind else "Substitution" if "substitution" in kind else None
        if not event_type:
            continue
        minute = str((e.get("clock") or {}).get("displayValue", ""))
        people = [p.get("athlete", {}).get("displayName", "") for p in (e.get("participants") or [])]
        text = str(e.get("text") or " · ".join(p for p in people if p) or event_type)[:400]
        key = (minute, event_type, text)
        if key in seen:
            continue
        seen.add(key)
        timeline.append({"minute": minute, "kind": event_type, "text": text, "time": (e.get("clock") or {}).get("value") or 0})
    timeline.sort(key=lambda e: e["time"] if isinstance(e["time"], (int,float)) else 0)
    rosters = []
    for r in (data.get("rosters") or []):
        players = [{"name": p.get("athlete", {}).get("displayName") or p.get("athlete", {}).get("shortName") or "Player",
                    "number": str(p.get("jersey", "")), "position": (p.get("position") or {}).get("abbreviation", ""),
                    "starter": bool(p.get("starter"))} for p in (r.get("roster") or [])][:40]
        rosters.append({"team": team(r.get("team") or {}), "formation": r.get("formation") or "", "players": players, "side": r.get("homeAway")})
    rosters.sort(key=lambda r: r["side"] != "home")
    return {"stats": stats, "timeline": timeline[:100], "rosters": rosters[:2], "venue": ((data.get("gameInfo") or {}).get("venue") or {}).get("fullName") or match["venue"]}


def table(data):
    groups = []
    for group in (data.get("children") or []):
        entries = []
        for entry in (group.get("standings", {}).get("entries") or []):
            stats = {s.get("name"): s.get("displayValue", s.get("value", "")) for s in entry.get("stats", [])}
            entries.append({"team": team(entry.get("team") or {}), "rank": stats.get("rank", len(entries)+1), "played": stats.get("gamesPlayed", "–"),
                            "wins": stats.get("wins", "–"), "draws": stats.get("ties", "–"), "losses": stats.get("losses", "–"),
                            "gd": stats.get("pointDifferential", "–"), "points": stats.get("points", "–")})
        if entries:
            groups.append({"name": group.get("name") or "Standings", "entries": entries[:50]})
    return groups


class ESPN(Plugin):
    id = "espn"
    scope = "network"
    opt_in = True
    interval = 60
    name = "espn.name"
    description = "espn.description"
    icon = "trophy"
    settings = [field("leagues", "espn.leagues", kind="multi", default=list(LEAGUES), choices=[[k,v] for k,v in LEAGUES.items()], quick=True),
                field("zone", "espn.timezone", default="UTC", help="espn.zone_help")]
    widgets = [
        dict(type="espn.filters", label="espn.filters", icon="filter", w=12, h=2, may=[], fields=[]),
        dict(type="espn.match", label="espn.match", icon="trophy", w=10, h=6, may=[], fields=[field("rotate", "espn.rotate", kind="bool", default=True)]),
        dict(type="espn.fixtures", label="espn.fixtures", icon="list", w=6, h=6, may=[], fields=[]),
        dict(type="espn.standings", label="espn.standings", icon="chart", w=4, h=2, may=[], fields=[]),
    ]

    async def start(self):
        self.cache = {}
        self.cache_at = {}
        self.details = {}
        self.tables = {}
        self.sem = asyncio.Semaphore(4)
        self.detail_lock = asyncio.Lock()
        self.table_lock = asyncio.Lock()
        self.publish({"games": [], "leagues": self.leagues(), "failures": [], "updated": None})

    def leagues(self):
        chosen = self.config.get("leagues") or list(LEAGUES)
        ids = [v.get("value") if isinstance(v, dict) else v for v in chosen]
        return [{"id": k, "name": v} for k,v in LEAGUES.items() if k in ids] or [{"id":k,"name":v} for k,v in LEAGUES.items()]

    def zone(self):
        try:
            return ZoneInfo(str(self.config.get("zone") or "UTC"))
        except Exception:
            return ZoneInfo("UTC")

    async def configure(self):
        self.refresh()

    async def get_json(self, url, params=None):
        async with self.sem, self.http.get(url, params=params, timeout=aiohttp.ClientTimeout(total=9), headers={"User-Agent":"DashHub ESPN personal dashboard"}) as response:
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                raw.extend(chunk)
                if len(raw) > 5_000_000:
                    raise ValueError("ESPN response too large")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("ESPN returned invalid data")
            return result

    async def league_games(self, league):
        url = f"{BASE}/{league}/scoreboard"
        initial = await self.get_json(url)
        local = datetime.now(self.zone())
        start = local.date() - timedelta(days=2)
        end = local.date() + timedelta(days=8)
        dates = {local.date(), local.date()-timedelta(days=1), start}
        for raw in ((initial.get("leagues") or [{}])[0].get("calendar") or []):
            when = parse_date(raw)
            if when and start <= when.date() <= end:
                dates.add(when.date())
        initial_day = (initial.get("day") or {}).get("date", "")
        dates = sorted(d for d in dates if d.isoformat() != str(initial_day)[:10])[:10]
        others = await asyncio.gather(*(self.get_json(url,{"dates":day.strftime("%Y%m%d")}) for day in dates),return_exceptions=True)
        feed = list(initial.get("events") or [])
        failed = any(isinstance(x, BaseException) for x in others)
        for other in others:
            if isinstance(other, dict):
                feed.extend(other.get("events") or [])
        games = {}
        for event in feed:
            try:
                match = normalize(event,league)
                if match:
                    date = parse_date(match["date"]).astimezone(self.zone()).date()
                    if start <= date <= end or match["state"] == "in":
                        games[match["id"]]=match
            except (TypeError,AttributeError,IndexError,ValueError):
                continue
        return list(games.values()), failed

    async def poll(self):
        current = time.monotonic()
        leagues = self.leagues()
        results = await asyncio.gather(*(self.league_games(l["id"]) for l in leagues),return_exceptions=True)
        failures=[]
        games=[]
        for league,result in zip(leagues,results):
            ident=league["id"]
            if isinstance(result,BaseException):
                failures.append(ident)
                if current-self.cache_at.get(ident,-1e9)<1800:
                    games.extend({**m,"stale":True} for m in self.cache.get(ident,[]))
            else:
                matches,partial=result
                if partial:
                    failures.append(ident)
                    # Retain previously fetched fixtures when a date temporarily fails.
                    old={m["id"]:{**m,"stale":True} for m in self.cache.get(ident,[]) if current-self.cache_at.get(ident,-1e9)<1800}
                    old.update({m["id"]:m for m in matches})
                    matches=list(old.values())
                self.cache[ident]=matches;self.cache_at[ident]=current;games.extend(matches)
        priority={"in":0,"post":1,"pre":2}
        games.sort(key=lambda m:(priority[m["state"]],-parse_date(m["date"]).timestamp() if m["state"]=="post" else parse_date(m["date"]).timestamp()))
        return {"games":games[:100],"leagues":leagues,"failures":failures,"updated":iso_now(),"zone":str(self.zone())}

    def routes(self):
        return [("GET","match",self.match_route),("GET","standings",self.standings_route)]

    async def match_route(self,req):
        league,ident=req.query.get("league",""),req.query.get("event","")
        match=next((m for m in self.cache.get(league,[]) if m["id"]==ident),None)
        if league not in LEAGUES or not IDS.fullmatch(ident) or not match:
            raise web.HTTPNotFound(text="Match not in the current feed")
        key=(league,ident)
        ttl=30 if match["state"]=="in" else 300
        async with self.detail_lock:
            cached=self.details.get(key)
            if cached and time.monotonic()-cached[0]<ttl:
                return web.json_response(cached[1])
            try:
                data=await self.get_json(f"{BASE}/{league}/summary",{"event":ident})
                result={**detail(data,match),"updated":iso_now(),"stale":False}
                if len(self.details)>=100:self.details.pop(next(iter(self.details)))
                self.details[key]=(time.monotonic(),result)
                return web.json_response(result)
            except (aiohttp.ClientError,TimeoutError,ValueError,TypeError,KeyError,AttributeError):
                if cached:return web.json_response({**cached[1],"stale":True})
                raise web.HTTPServiceUnavailable(text="Match details unavailable")

    async def standings_route(self,req):
        league=req.query.get("league","")
        if league not in LEAGUES:raise web.HTTPBadRequest(text="Unknown competition")
        async with self.table_lock:
            cached=self.tables.get(league)
            if cached and time.monotonic()-cached[0]<600:return web.json_response(cached[1])
            try:
                data=await self.get_json(f"{TABLE}/{league}/standings")
                result={"league":LEAGUES[league],"groups":table(data),"updated":iso_now(),"stale":False}
                self.tables[league]=(time.monotonic(),result)
                return web.json_response(result)
            except (aiohttp.ClientError,TimeoutError,ValueError,TypeError,KeyError,AttributeError):
                if cached:return web.json_response({**cached[1],"stale":True})
                raise web.HTTPServiceUnavailable(text="Standings unavailable")
