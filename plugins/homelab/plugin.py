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


def sensor_field(default, **extra):
    return field("entities", "homelab.sensors", kind="remote", url="/p/homeassistant/entities?d=sensor,binary_sensor",
                 multi=True, default=default, **extra)


def show_field(key, label):
    return field(key, f"homelab.{label}", kind="bool", default=True)


def selection_fields(key, route):
    return [
        show_field(f"all_{key}", f"all_{key}"),
        field(key, f"homelab.select_{key}", kind="remote", url=f"/p/homelab/{route}",
              multi=True, default=[], when=f"all_{key}=false"),
    ]


class HomeLab(Plugin):
    id = "homelab"
    name = "homelab.name"
    description = "homelab.description"
    icon = "computer"
    scope = "network"
    reads = ("proxmox", "homeassistant")
    interval = 60
    widgets = [
        widget("host", "computer", 7, 6, [
            show_field("show_cpu", "show_cpu"),
            show_field("show_ram", "show_ram"),
            show_field("show_root_disk", "show_root_disk"),
        ]),
        widget("storage", "disk", 7, 6, selection_fields("storage", "storage")),
        widget("guests", "layers", 9, 7, selection_fields("guests", "guests")),
        widget("nas", "disk", 8, 7, [
            show_field("show_cpu", "show_cpu"),
            show_field("show_ram", "show_ram"),
            *selection_fields("volumes", "volumes"),
            sensor_field([], advanced=True),
        ]),
        widget("drives", "disk", 8, 5, [sensor_field([])]),
    ]

    def routes(self):
        return [("GET", "guests", self._guest_choices),
                ("GET", "storage", self._storage_choices),
                ("GET", "volumes", self._volume_choices)]

    async def _guest_choices(self, _):
        return web.json_response([
            {"value": str(guest["id"]), "label": f"{'VM' if guest['kind'] == 'qemu' else 'CT'} {guest['id']} · {guest['name']}"}
            for guest in self.last["guests"]
        ])

    async def _storage_choices(self, _):
        return web.json_response([
            {"value": name, "label": name}
            for name in dict.fromkeys(item["name"] for item in self.last["storage"])
        ])

    async def _volume_choices(self, _):
        # Find volumes in the sensors selected on NAS widgets.
        entities = set()
        for page in self.host.deck.get("pages", []):
            for item in page.get("widgets", []):
                if item.get("type") == "homelab.nas":
                    entities.update(value.get("value", "") if isinstance(value, dict) else value
                                    for value in item.get("entities") or [])
        indices = {match.group(1) for entity in entities
                   if isinstance(entity, str) and (match := re.search(r"_volume_(\d+)_", entity))}
        return web.json_response([
            {"value": index, "label": f"Volume {index}"}
            for index in sorted(indices, key=int)
        ])

    async def start(self):
        self.last = {"nodes": [], "guests": [], "storage": [], "errors": [], "updated": {}}
        self.publish(self.last)

    async def guest(self, item, proxmox):
        result = {"id": item["vmid"], "name": item.get("name") or str(item["vmid"]),
                  "kind": item["type"], "status": item.get("status", "unknown"), **values(item)}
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
            return {**self.last, "errors": ["nodes", "guests", "storage"]}
        kinds = ("node", "vm", "storage")
        results = await asyncio.gather(*(proxmox._call("GET", f"/cluster/resources?type={kind}") for kind in kinds), return_exceptions=True)
        value = {**self.last, "errors": [], "updated": dict(self.last["updated"])}
        for key, rows in zip(("nodes", "guests", "storage"), results):
            if not isinstance(rows, list):
                value["errors"].append(key)
                continue
            rows = [row for row in rows if isinstance(row, dict)]
            if key == "nodes":
                value[key] = [{"name": row.get("node", "Server"), "status": row.get("status", "unknown"), **values(row)} for row in rows]
            elif key == "guests":
                guests = [row for row in rows if row.get("type") in ("qemu", "lxc") and isinstance(row.get("vmid"), int) and not row.get("template")]
                value[key] = sorted(await asyncio.gather(*(self.guest(row, proxmox) for row in guests)), key=lambda row: row["id"])
            else:
                storage = [{"name": row.get("storage", "Storage"), "status": row.get("status", "unknown"),
                            "kind": row.get("plugintype", ""), "disk": number(row.get("disk")), "disk_total": number(row.get("maxdisk"))} for row in rows]
                value[key] = sorted(storage, key=lambda item: (item["name"] != "local", item["kind"] == "nfs", item["name"]))
            value["updated"][key] = int(time.time())
        self.last = value
        return value
