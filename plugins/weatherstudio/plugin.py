"""Native weather widgets, official US alerts, and RainViewer radar frames."""
import asyncio
import json
import re
import time

import aiohttp
from aiohttp import web
from dashhub.api import Plugin, field

RADAR_URL = "https://api.rainviewer.com/public/weather-maps.json"
ALERTS_URL = "https://api.weather.gov/alerts/active"
PATH = re.compile(r"/v2/radar/[A-Za-z0-9_-]{1,80}\Z")


def widget(kind, icon, w, h, fields=()):
    return dict(type=f"weatherstudio.{kind}", label=f"weatherstudio.{kind}", icon=icon, w=w, h=h, may=[], fields=list(fields), keywords=["weather", "forecast", "radar", "temperature"])


class WeatherStudio(Plugin):
    id = "weatherstudio"
    name = "weatherstudio.name"
    description = "weatherstudio.description"
    icon = "cloud-sun"
    scope = "network"
    reads = ("weather", "homeassistant")
    interval = 180
    on_demand = True
    setup_help = "weatherstudio.setup_help"
    settings = [
        field("weather_entity", "weatherstudio.weather_entity", kind="remote",
              url="/p/weatherstudio/weather_entities", default="", quick=True, help="weatherstudio.weather_entity_help"),
        field("air_index", "weatherstudio.air_index", kind="select", default="auto", quick=True,
              choices=[["auto", "weatherstudio.auto"], ["us", "US AQI"], ["eu", "European AQI"]]),
    ]
    widgets = [
        widget("overview", "cloud-sun", 8, 6, [field("source", "weatherstudio.source", kind="select", default="openmeteo", choices=[["openmeteo", "Open-Meteo"], ["ha", "Home Assistant"]], help="weatherstudio.source_help"), field("clock", "weatherstudio.clock", kind="bool", default=True)]),
        widget("hourly", "clock", 9, 6),
        widget("weekly", "calendar", 9, 6),
        widget("air", "leaf", 8, 6),
        widget("radar", "map-pin", 7, 12),
    ]

    def routes(self):
        return [("GET", "weather_entities", self._weather_entities)]

    async def _weather_entities(self, _):
        ha = self.host.plugins.get("homeassistant")
        entities = getattr(ha, "raw", {}) if ha and self.host.enabled(ha) else {}
        return web.json_response([{"value": "", "label": "First available weather entity"}] + [
            {"value": key, "label": (value.get("attributes") or {}).get("friendly_name") or key}
            for key, value in sorted(entities.items()) if key.startswith("weather.")
        ])

    async def start(self):
        self.last = {"radar": [], "alerts": [], "radar_status": "loading", "alert_status": "loading"}
        self.last_location = None
        self.publish(self.last)

    async def get_json(self, url, params=None):
        async with self.http.get(url, params=params, timeout=aiohttp.ClientTimeout(total=10), headers={"User-Agent": "DashHub Weather Studio personal dashboard", "Accept": "application/geo+json, application/json"}) as response:
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.content.iter_chunked(65536):
                raw.extend(chunk)
                if len(raw) > 2_000_000:
                    raise ValueError("Weather response too large")
            return json.loads(raw)

    async def radar(self):
        data = await self.get_json(RADAR_URL)
        if data.get("host") != "https://tilecache.rainviewer.com":
            raise ValueError("Unknown radar host")
        frames = [{"time": f["time"], "path": f["path"]} for f in data.get("radar", {}).get("past", []) if isinstance(f.get("time"), int) and PATH.fullmatch(str(f.get("path", "")))]
        if not frames:
            raise ValueError("No radar frames")
        return sorted(frames, key=lambda f: f["time"])[-13:]

    async def alerts(self, place):
        if place.get("code") != "US" or place.get("lat") is None or place.get("lon") is None:
            return None
        data = await self.get_json(ALERTS_URL, {"point": f"{place['lat']:.3f},{place['lon']:.3f}"})
        result = []
        for feature in data.get("features", [])[:20]:
            props = feature.get("properties") or {}
            result.append({"id": str(props.get("id", ""))[:200], "event": str(props.get("event", "Weather alert"))[:100],
                           "headline": str(props.get("headline") or "")[:500], "severity": str(props.get("severity") or "Unknown"),
                           "description": str(props.get("description") or "")[:6000], "instruction": str(props.get("instruction") or "")[:3000],
                           "expires": props.get("expires"), "sender": str(props.get("senderName") or "NWS")[:120]})
        return result

    def ha_current(self):
        # Read the existing Home Assistant connection. No separate HTTP request is needed.
        ha = self.host.plugins.get("homeassistant")
        if not ha or not self.host.enabled(ha) or not (self.host.state.get("homeassistant") or {}).get("connected"):
            return None
        entities = getattr(ha, "raw", {})
        selected = str(self.config.get("weather_entity") or "").strip()
        if not selected:
            selected = next((key for key, value in sorted(entities.items())
                             if key.startswith("weather.") and value.get("state") not in (None, "unknown", "unavailable")), "")
        entity = entities.get(selected) or {}
        state = entity.get("state")
        if not selected.startswith("weather.") or not state or state in ("unknown", "unavailable"):
            return None
        attributes = entity.get("attributes") or {}
        return {
            "state": state,
            "entity": selected,
            "temperature": attributes.get("temperature"),
            "unit": attributes.get("temperature_unit"),
            "humidity": attributes.get("humidity"),
            "wind": attributes.get("wind_speed"),
            "windUnit": attributes.get("wind_speed_unit"),
        }

    async def poll(self):
        place = (self.host.state.get("weather") or {}).get("place") or {}
        # The built-in forecast can arrive a few seconds after DashHub starts.
        for _ in range(10):
            if place:
                break
            await asyncio.sleep(1)
            place = (self.host.state.get("weather") or {}).get("place") or {}
        location = (place.get("lat"), place.get("lon"))
        radar, alerts = await asyncio.gather(self.radar(), self.alerts(place), return_exceptions=True)
        value = {**self.last, "ha_current": self.ha_current(),
                 "air_index": self.config.get("air_index") or "auto",
                 "alert_location": list(location)}
        if isinstance(radar, BaseException):
            value["radar_status"] = "stale" if value.get("radar") else "unavailable"
        else:
            value.update(radar=radar, radar_status="ok")
        if location != self.last_location:
            value["alerts"] = []
            value.pop("alert_updated", None)
        if isinstance(alerts, BaseException):
            value["alert_status"] = "stale" if value.get("alert_updated") and location == self.last_location else "unavailable"
        elif alerts is None:
            value.update(alerts=[], alert_status="unsupported" if place and place.get("code") != "US" else "loading")
        else:
            value.update(alerts=alerts, alert_status="ok", alert_updated=int(time.time()))
        self.last_location = location
        self.last = value
        return value
