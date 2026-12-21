"""Home Lab resources through the existing Proxmox and Home Assistant extensions."""
import asyncio
import math
import re
import time
from urllib.parse import quote

from aiohttp import web

from dashhub.api import Plugin, field

def number(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0 else None


def values(item):
    cpu = number(item.get("cpu"))
    return {"cpu": round(cpu * 100, 1) if cpu is not None else None,
            "cores": number(item.get("maxcpu")), "ram": number(item.get("mem")),
            "ram_total": number(item.get("maxmem")), "disk": number(item.get("disk")),
            "disk_total": number(item.get("maxdisk")), "uptime": number(item.get("uptime"))}


def widget(kind, icon, width, height, fields=()):
    return dict(type=f"homelab.{kind}", label=f"homelab.{kind}", icon=icon, w=width, h=height,
                may=[], fields=list(fields), keywords=["server", "resources", "storage", "homelab"])


def source_field(other, label, local=False):
    choices = [["proxmox", "Proxmox"], [other, label]]
    if local:
        choices.append(["system", "homelab.local_system"])
    return field("source", "homelab.source", kind="select", default="proxmox",
                 choices=choices, help="homelab.source_help")


def sensor(key, label, **extra):
    return field(key, f"homelab.{label}", kind="remote",
                 url="/p/homelab/sensors?optional=1", default="", **extra)


def sensor_field(default, **extra):
    return field("entities", "homelab.sensors", kind="remote", url="/p/homelab/sensors",
                 multi=True, default=default, **extra)


def show_field(key, label):
    return field(key, f"homelab.{label}", kind="bool", default=True)


def selection_fields(key, route):
    return [
        show_field(f"all_{key}", f"all_{key}") | {"when": "source=proxmox"},
        field(key, f"homelab.select_{key}", kind="remote", url=f"/p/homelab/{route}",
              multi=True, default=[], when="source=proxmox", help="homelab.selection_help"),
    ]


class HomeLab(Plugin):
    id = "homelab"
    name = "homelab.name"
    description = "homelab.description"
    icon = "computer"
    scope = "network"
    reads = ("proxmox", "homeassistant", "docker", "system")
    setup_help = "homelab.setup_help"
    interval = 60
    on_demand = True
    widgets = [
        widget("host", "computer", 7, 6, [
            source_field("ha", "Home Assistant", local=True),
            field("node", "homelab.node", kind="remote", url="/p/homelab/nodes",
                  default="", when="source=proxmox", help="homelab.node_help"),
            field("resource_name", "homelab.resource_name", when="source=ha"),
            sensor("cpu_sensor", "cpu_sensor", when="source=ha", help="homelab.percent_help"),
            sensor("ram_sensor", "ram_sensor", when="source=ha", help="homelab.percent_help"),
            sensor("disk_sensor", "disk_sensor", when="source=ha", help="homelab.percent_help"),
            show_field("show_cpu", "show_cpu"),
            show_field("show_ram", "show_ram"),
            show_field("show_root_disk", "show_root_disk"),
        ]),
        widget("storage", "disk", 7, 6, [
            source_field("ha", "Home Assistant", local=True),
            *selection_fields("storage", "storage"),
            show_field("all_system_storage", "all_storage") | {"when": "source=system"},
            field("system_storage", "homelab.select_storage", kind="remote", url="/p/homelab/system_storage",
                  multi=True, default=[], when="source=system", help="homelab.selection_help"),
            sensor_field([], when="source=ha", help="homelab.storage_sensor_help"),
        ]),
        widget("guests", "layers", 9, 7, [
            source_field("docker", "Docker"),
            *selection_fields("guests", "guests"),
            show_field("all_containers", "all_containers") | {"when": "source=docker"},
            field("containers", "homelab.select_containers", kind="remote",
                  url="/p/docker/containers", multi=True, default=[], when="source=docker", help="homelab.selection_help"),
        ]),
        widget("nas", "disk", 8, 7, [
            field("resource_name", "homelab.resource_name"),
            field("mapping", "homelab.mapping", kind="select", default="auto",
                  choices=[["auto", "homelab.synology_auto"], ["manual", "homelab.manual"]]),
            show_field("show_cpu", "show_cpu"),
            show_field("show_ram", "show_ram"),
            sensor("cpu_sensor", "cpu_sensor", when="mapping=manual", help="homelab.percent_help"),
            sensor("ram_sensor", "ram_sensor", when="mapping=manual", help="homelab.percent_help"),
            field("volume_name", "homelab.volume_name", when="mapping=manual"),
            sensor("usage_sensor", "usage_sensor", when="mapping=manual", help="homelab.percent_help"),
            sensor("used_sensor", "used_sensor", when="mapping=manual"),
            sensor("status_sensor", "status_sensor", when="mapping=manual"),
            sensor("temperature_sensor", "temperature_sensor", when="mapping=manual"),
            sensor_field([], when="mapping=auto", help="homelab.synology_help"),
            show_field("all_volumes", "all_volumes") | {"when": "mapping=auto"},
            field("volumes", "homelab.select_volumes", kind="remote", url="/p/homelab/volumes",
                  multi=True, default=[], when="mapping=auto", help="homelab.selection_help"),
        ]),
        widget("drives", "disk", 8, 5, [
            field("resource_name", "homelab.resource_name"),
            field("mapping", "homelab.mapping", kind="select", default="auto",
                  choices=[["auto", "homelab.synology_auto"], ["manual", "homelab.manual"]]),
            sensor_field([], when="mapping=auto", help="homelab.synology_help"),
            sensor("status_sensor", "status_sensor", when="mapping=manual"),
            sensor("temperature_sensor", "temperature_sensor", when="mapping=manual"),
            sensor("warning_sensor", "warning_sensor", when="mapping=manual", help="homelab.warning_help"),
        ]),
    ]

    async def _node_choices(self, _):
        return web.json_response([{"value": "", "label": "First available node"}] + [
            {"value": node["name"], "label": node["name"]} for node in self.last["nodes"]
        ])

    def routes(self):
        return [("GET", "system_storage", self._system_storage_choices),
                ("GET", "sensors", self._sensor_choices),
                ("GET", "nodes", self._node_choices),
                ("GET", "guests", self._guest_choices),
                ("GET", "storage", self._storage_choices),
                ("GET", "volumes", self._volume_choices)]

    async def _system_storage_choices(self, _):
        disks = (self.host.state.get("system") or {}).get("disks") or []
        return web.json_response([{"value": disk["name"], "label": disk["name"]} for disk in disks])

    async def _sensor_choices(self, req):
        options = [{"value": "", "label": self.t("homelab.no_sensor")}] if req.query.get("optional") else []
        ha = self.host.plugins.get("homeassistant")
        if not ha or not self.host.enabled(ha) or not (self.host.state.get("homeassistant") or {}).get("connected"):
            return web.json_response(options)
        entities = getattr(ha, "raw", {})
        registry = getattr(ha, "registry", {})
        for entity_id, value in sorted(entities.items()):
            if not entity_id.startswith(("sensor.", "binary_sensor.")) or (registry.get(entity_id) or {}).get("hb"):
                continue
            attrs = value.get("attributes") or {}
            options.append({"value": entity_id, "label": attrs.get("friendly_name") or entity_id,
                            "group": entity_id.split(".", 1)[0]})
        return web.json_response(options)

    async def _guest_choices(self, _):
        return web.json_response([
            {"value": str(guest["id"]), "label": f"{'VM' if guest['kind'] == 'qemu' else 'CT'} {guest['id']} · {guest['name']} ({guest['node']})"}
            for guest in self.last["guests"]
        ])

    async def _storage_choices(self, _):
        return web.json_response([
            {"value": item["id"], "label": f"{item['name']} ({item['node']})" if item["node"] else item["name"]}
            for item in self.last["storage"]
        ])

    async def _volume_choices(self, _):
        # Find volumes in the sensors selected on NAS widgets.
        entities = set()
        for item in self.deck_widgets("nas"):
            entities.update(value.get("value", "") if isinstance(value, dict) else value
                            for value in item.get("entities") or [])
        indices = {match.group(1) for entity in entities
                   if isinstance(entity, str) and (match := re.search(r"_volume_(\d+)_", entity))}
        return web.json_response([
            {"value": index, "label": f"Volume {index}"}
            for index in sorted(indices, key=int)
        ])

    async def start(self):
        self.last = {"nodes": [], "guests": [], "storage": [], "errors": [], "updated": {}, "proxmox_status": "loading"}
        self.publish(self.last)

    async def guest(self, item, proxmox):
        result = {"id": item["vmid"], "name": item.get("name") or str(item["vmid"]),
                  "kind": item["type"], "node": item.get("node", ""), "status": item.get("status", "unknown"), **values(item)}
        if item["type"] == "qemu":
            result["disk"] = None
            if result["status"] == "running" and item.get("node"):
                path = f"/nodes/{quote(str(item['node']), safe='')}/qemu/{item['vmid']}/agent/get-fsinfo"
                try:
                    data = await proxmox._call("GET", path)
                    rootfs = next((f for f in data.get("result", []) if f.get("mountpoint") == "/"), {})
                    used, total = number(rootfs.get("used-bytes")), number(rootfs.get("total-bytes"))
                    if used is not None and total:
                        result.update(disk=used, disk_total=total)
                except Exception:
                    # Guest agents are optional. Keep the allocated disk capacity visible.
                    pass
        return result

    async def poll(self):
        proxmox = self.host.plugins.get("proxmox")
        if proxmox is None or not self.host.enabled(proxmox):
            self.last = {**self.last, "nodes": [], "guests": [], "storage": [],
                         "errors": ["nodes", "guests", "storage"], "updated": {}, "proxmox_status": "setup"}
            return self.last
        kinds = ("node", "vm", "storage")
        results = await asyncio.gather(*(proxmox._call("GET", f"/cluster/resources?type={kind}") for kind in kinds), return_exceptions=True)
        value = {**self.last, "errors": [], "updated": dict(self.last["updated"]), "proxmox_status": "ready"}
        for key, rows in zip(("nodes", "guests", "storage"), results):
            if not isinstance(rows, list):
                value["errors"].append(key)
                value["proxmox_status"] = "unavailable"
                continue
            rows = [row for row in rows if isinstance(row, dict)]
            if key == "nodes":
                value[key] = sorted([{"name": row["node"], "status": row.get("status", "unknown"), **values(row)}
                                     for row in rows if isinstance(row.get("node"), str)], key=lambda row: row["name"])
            elif key == "guests":
                guests = [row for row in rows if row.get("type") in ("qemu", "lxc") and isinstance(row.get("vmid"), int) and not row.get("template")]
                value[key] = sorted(await asyncio.gather(*(self.guest(row, proxmox) for row in guests)), key=lambda row: row["id"])
            else:
                storage = [{"name": row.get("storage", "Storage"),
                            "node": row.get("node", ""),
                            "id": row.get("id") or f"{row.get('node', '')}/{row.get('storage', 'Storage')}", "status": row.get("status", "unknown"),
                            "kind": row.get("plugintype", ""), "disk": number(row.get("disk")), "disk_total": number(row.get("maxdisk"))} for row in rows]
                value[key] = sorted(storage, key=lambda item: (item["name"], item["node"]))
            value["updated"][key] = int(time.time())
        self.last = value
        return value
