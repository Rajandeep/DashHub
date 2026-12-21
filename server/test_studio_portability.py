"""Exercise the Studio integrations with different setups and no live services."""
import asyncio
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    folder = ROOT / "plugins" / name
    spec = importlib.util.spec_from_file_location(name, folder / "plugin.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, folder


homelab, homelab_folder = load("homelab")
weatherstudio, weather_folder = load("weatherstudio")


class Host:
    def __init__(self):
        self.state = {}
        self.plugins = {}
        self.deck = {"pages": []}

    def set_state(self, key, value):
        self.state[key] = value

    def enabled(self, plugin):
        return plugin.enabled


class Cluster:
    enabled = True

    async def _call(self, method, path):
        assert method == "GET"
        if path.endswith("type=node"):
            return [{"node": "alpha", "cpu": .12}, {"node": "beta", "cpu": .42}]
        if path.endswith("type=storage"):
            return [{"id": "storage/alpha/pool", "node": "alpha", "storage": "pool", "disk": 10, "maxdisk": 100},
                    {"id": "storage/beta/pool", "node": "beta", "storage": "pool", "disk": 20, "maxdisk": 100}]
        if path.endswith("type=vm"):
            return [{"vmid": 901, "node": "beta", "type": "lxc", "name": "Example container", "status": "running"}]
        raise AssertionError(path)


async def check_homelab():
    host = Host()
    plugin = homelab.HomeLab(host, homelab_folder)
    await plugin.start()
    empty = await plugin.poll()
    assert empty["proxmox_status"] == "setup" and not empty["nodes"]
    host.plugins["proxmox"] = cluster = Cluster()
    data = await plugin.poll()
    assert [n["name"] for n in data["nodes"]] == ["alpha", "beta"]
    nodes = json.loads((await plugin._node_choices(None)).body)
    assert {n["value"] for n in nodes} == {"", "alpha", "beta"}
    storage = json.loads((await plugin._storage_choices(None)).body)
    assert {s["value"] for s in storage} == {"storage/alpha/pool", "storage/beta/pool"}
    assert {s["label"] for s in storage} == {"pool (alpha)", "pool (beta)"}
    guests = json.loads((await plugin._guest_choices(None)).body)
    assert guests[0]["value"] == "901" and "beta" in guests[0]["label"]
    # A disabled connection clears both the published resources and the pickers.
    cluster.enabled = False
    assert not (await plugin.poll())["storage"]
    assert json.loads((await plugin._storage_choices(None)).body) == []
    # Custom mappings work with any Home Assistant sensor names and can be reset.
    host.plugins["homeassistant"] = SimpleNamespace(enabled=True, raw={
        "sensor.example_cpu": {"attributes": {"friendly_name": "CPU"}},
        "binary_sensor.example_health": {"attributes": {"friendly_name": "Health"}},
        "light.example": {},
    })
    host.state["homeassistant"] = {"connected": True}
    sensors = json.loads((await plugin._sensor_choices(SimpleNamespace(query={"optional": "1"}))).body)
    assert {s["value"] for s in sensors} == {"", "sensor.example_cpu", "binary_sensor.example_health"}
    # Old configurations still get selectable Synology volume numbers.
    host.deck = {"pages": [{"widgets": [{"type": "homelab.nas", "entities": [
        "sensor.example_volume_2_status", {"value": "sensor.example_volume_3_volume_used"}]}]}]}
    volumes = json.loads((await plugin._volume_choices(None)).body)
    assert [v["value"] for v in volumes] == ["2", "3"]
    widgets = {w["type"]: {f["key"]: f for f in w["fields"]} for w in plugin.widgets}
    assert {"ha", "system"} <= {c[0] for c in widgets["homelab.host"]["source"]["choices"]}
    host.state["system"] = {"disks": [{"name": "/data"}, {"name": "/backup"}]}
    disks = json.loads((await plugin._system_storage_choices(None)).body)
    assert {d["value"] for d in disks} == {"/data", "/backup"}
    assert "docker" in {c[0] for c in widgets["homelab.guests"]["source"]["choices"]}
    assert widgets["homelab.nas"]["usage_sensor"]["kind"] == "remote"
    assert widgets["homelab.drives"]["warning_sensor"]["kind"] == "remote"


async def check_weather():
    host = Host()
    plugin = weatherstudio.WeatherStudio(host, weather_folder)
    await plugin.start()
    ha = SimpleNamespace(enabled=True, raw={
        "weather.unavailable": {"state": "unavailable"},
        "weather.vienna": {"state": "sunny", "attributes": {"temperature": 18, "temperature_unit": "°C",
                                                           "friendly_name": "Vienna"}},
    })
    host.plugins["homeassistant"] = ha
    host.state["homeassistant"] = {"connected": True}
    choices = json.loads((await plugin._weather_entities(None)).body)
    assert any(c["value"] == "weather.vienna" and c["label"] == "Vienna" for c in choices)
    assert plugin.ha_current()["entity"] == "weather.vienna"
    plugin.config["weather_entity"] = "weather.unavailable"
    assert plugin.ha_current() is None
    plugin.config["weather_entity"] = "weather.vienna"
    assert plugin.ha_current()["temperature"] == 18

    async def radar():
        return [{"time": 123, "path": "/v2/radar/test"}]

    calls = []

    async def alert_request(url, params):
        calls.append(params)
        return {"features": [{"properties": {"id": "one", "event": "Test alert"}}]}

    plugin.radar = radar
    plugin.get_json = alert_request
    host.state["weather"] = {"place": {"lat": 0, "lon": 0, "code": "GH"}}
    data = await plugin.poll()
    assert data["alert_status"] == "unsupported" and not calls
    assert data["alert_location"] == [0, 0]

    host.state["weather"] = {"place": {"lat": 36, "lon": -80, "code": "US"}}
    data = await plugin.poll()
    assert data["alert_status"] == "ok" and data["alerts"][0]["id"] == "one"
    assert calls == [{"point": "36.000,-80.000"}]

    async def offline(url, params):
        raise OSError("unavailable")

    plugin.get_json = offline
    assert (await plugin.poll())["alert_status"] == "stale"
    host.state["weather"] = {"place": {"lat": 40, "lon": -74, "code": "US"}}
    for _ in range(2):
        data = await plugin.poll()
        assert data["alert_status"] == "unavailable" and not data["alerts"]
    ha.enabled = False
    assert plugin.ha_current() is None


asyncio.run(check_homelab())
asyncio.run(check_weather())
print("studio portability: ok")
