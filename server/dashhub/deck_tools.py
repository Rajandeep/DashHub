"""What an AI may do with the deck: the same tools for the MCP extension and for the assistant of the editor."""
import asyncio
import copy
import json
import re
import zlib
from urllib.parse import quote

import aiohttp

from . import deck
from .logic import OPS

LEVELS = ["read", "use", "full"]
MAX_TEXT = 40_000
PRESSES = {"tap": "actions", "hold": "holdActions", "double": "doubleActions"}
REFUSED = (LookupError, ValueError, TypeError, AttributeError, PermissionError, RuntimeError, aiohttp.ClientError, asyncio.TimeoutError)
SAVED = {"sequence": "sequences", "automation": "automations", "profile": "profiles"}
TRIGGERS = ("time", "interval", "when", "change", "timer", "keys", "click", "start")

# The widgets the web app draws itself (web/src/core/registry.ts): default width, default height, fields.
CORE = {
    "button": (2, 2, "label, icon, iconOn, iconSize s|m|l|fill, iconFit cover|contain, actions, holdActions, doubleActions, cycle (bool: each tap moves to the next rule), "
                     "rules [{name, conds: [{path, op, value}], join and|or, label, icon, color, active}]"),
    "slider": (2, 6, "control (a control id from list_actions), label, icon, design fill|glass|rail|seg, direction auto|v|h, showValue, swipePages (vertical: sideways swipe changes page, default true)"),
    "clock": (4, 2, "design digital|analog|hour|words|binary, zone (IANA name, empty for local time), label, seconds, date, hours 24|12 (empty follows the general setting)"),
    "worldclock": (4, 4, "zones [IANA names], hours 24|12 (empty follows the general setting)"),
    "timer": (4, 2, "label, mode down|up, minutes"),
    "pomodoro": (4, 2, "work, rest, long (minutes), rounds"),
    "value": (2, 2, "label, icon, text (with {state.path} placeholders), fit"),
    "text": (4, 2, "text (with {state.path} placeholders), size s|m|l, align left|center"),
    "gauge": (4, 2, "label, path (a state path holding a number), max, unit, alert"),
    "graph": (4, 2, "label, path, max, unit"),
    "goal": (4, 2, "label, icon, path, goal, format, unit"),
    "stat": (4, 2, "label, icon, path, format compact|full|percent|duration, unit, compare (path), invert, trend (path of a list), trendKey"),
    "linechart": (8, 4, "label, icon, path (a state path holding a list), labelKey, valueKey, names, area, format, unit"),
    "barchart": (6, 4, "label, icon, path (list), labelKey, valueKey, max, format, unit"),
    "piechart": (6, 4, "label, path (list), labelKey, valueKey, max, donut, format"),
    "ranking": (4, 4, "label, path (list), labelKey, valueKey, max, share, format, unit"),
    "funnel": (4, 4, "label, path (list), labelKey, valueKey, max, share, format, unit"),
    "heatmap": (8, 3, "label, icon, path (list), labelKey (the date field), valueKey, weeks, format, unit"),
    "rings": (4, 2, "metrics [cpu, ram, gpu, disk], design ring|card"),
    "web": (6, 4, "url, zoom, reload (minutes), interactive"),
    "stack": (4, 4, "mode swipe|rotate|first (first: the first child whose showWhen holds), every (seconds, for rotate), "
                    "children [widgets without x, y, w, h, each with an optional showWhen {path, op, value} or {conds, join}]"),
}

GUIDE = """DashHub turns a spare screen into a touch deck for this PC. This server lets you read that deck, use it and rebuild it.

Deck: a list of pages, each one a grid. A page with cols 8 and rows 5 is 16 units wide and 10 tall. Widgets sit on it with x, y (top left corner, from 0), w and h. A classic key is 2x2. Widgets stay inside the page and never overlap. Leave x and y out and the server finds a free spot.

Widgets: {type, x, y, w, h, ...fields}. list_widget_types gives every type and its fields. The two you will build most:
- button: label, icon, actions (run in order on a tap), and optional rules that change its look while conditions hold (active: true lights the key).
- slider: control (a control id), label, icon.

Actions: {"do": "<extension>.<action>", ...params}. list_actions gives the ids and their params. A param marked options has live values (scenes, devices, apps, pages): read them with get_options, never guess them. A long list, such as the devices of a home, takes a search.

State: what the extensions publish, such as media.title, obs.streaming or vars.<name>. Read it with get_state (it refreshes while a screen shows the deck). Texts take {path} placeholders, gauges and rule conditions take a path. Condition ops: OPS.

Conditions: {"conds": [{path, op, value}], "join": "and" or "or"}. Actions nest: {"do": "flow.if", "branches": [{"conds": [...], "then": [...]}], "else": [...]}, {"do": "flow.repeat", "times": 3, "actions": [...]}, {"do": "flow.delay", "ms": 500}.

Sequence: a named list of actions that several buttons share, run with {"do": "flow.call", "sequence": "<id>"}. Automation: actions that run by themselves on a trigger. Profile: a set of pages a screen switches to, by itself or by hand. get_logic shows them all.

Icons: names such as play, mic, volume, video, home, music. Reuse the ones list_actions and list_widget_types return.

How to work: get_deck first, then list_actions and get_options for what the request needs, then add_widgets with several widgets at once to build a page. To redo a page, read it with get_page, then call add_widgets once with replace. For a page about one extension (a home, a stream), read its widgets with list_widget_types and its real devices with get_options, group them by room or use, and prefer its own widgets to plain buttons. Every change shows on the screens right away, and undo reverts your last change. An extension that is off has no actions: list_extensions shows it and configure_extension turns it on. Labels come in the language DashHub is set to: write your own labels in the user's language.""".replace("OPS", ", ".join(OPS))


def tool(level, name, description, properties=None, required=(), **hints):
    return level, {"name": name, "description": description, "annotations": {"readOnlyHint": level == "read", **hints},
                   "inputSchema": {"type": "object", "properties": properties or {}, "required": list(required)}}


def text(description):
    return {"type": "string", "description": description}


PAGE, WIDGET = text("A page id or its exact name."), text("A widget id from get_deck.")
A_WIDGET = {"type": "object", "description": "type plus its fields. Optional x, y, w, h."}
CONDS = {"type": "object", "description": '{"conds": [{"path": "system.cpu", "op": ">", "value": "80"}], "join": "and"}'}
TRIGGER = {"type": "object", "description": "kind plus its fields. time: at (HH:MM), days ([1-7], 1 is Monday, empty for every day). interval: every (minutes). "
           "when: conds, join, hold (seconds they stay true). change: path. timer: timer (a timer widget id). start: when DashHub starts. "
           "keys: keys (ctrl+f1), count, hold. click: button (left, right, middle, back, forward), keys, count, hold."}
ACTIONS = {"type": "array", "items": {"type": "object"}, "description": 'Actions such as {"do": "media.toggle"}, run in order.'}

TOOLS = [
    tool("read", "get_deck", "The whole deck at a glance: pages, the widgets on each (id, type, label, place, what they run), variables, "
         "sequences and automations. Start here."),
    tool("read", "get_page", "Every widget of one page with all its fields, as stored.", {"page": PAGE}, ["page"]),
    tool("read", "get_logic", "Every sequence, automation and profile with all its fields, as stored."),
    tool("read", "get_state", "Live state the deck shows, such as what is playing or whether the mic is muted. Without a path, lists the top-level keys.",
         {"path": text("A dotted path such as media.title or obs.streaming.")}),
    tool("read", "list_actions", "The actions a button can run and the controls a slider can drive. Without arguments: every id with its name. "
         "With search or extension: their params too.",
         {"search": text("Words to look for in ids and names."), "extension": text("An extension id such as obs or media.")}),
    tool("read", "list_widget_types", "The widget types a page can hold. With an extension id: that extension's widgets with every field, "
         "plus its ready-made widgets you can pass to add_widgets as they are.", {"extension": text("An extension id.")}),
    tool("read", "get_options", "The values a param accepts right now (scenes, devices, apps, entities), for params marked options.",
         {"of": text("An action id, a control id, a widget type or an extension id (for its settings)."), "field": text("The param key."),
          "values": {"type": "object", "description": "Other params already chosen, when the list depends on them."},
          "search": text("Words to look for in the values, their names and their groups.")}, ["of", "field"]),
    tool("read", "list_extensions", "Every extension: what it does, whether it is on, and its status line when something is wrong."),
    tool("read", "get_extension", "One extension in detail: its settings and their current values. Secrets come back empty.",
         {"id": text("An extension id.")}, ["id"]),
    tool("use", "press_button", "Press a key of the deck as a finger would. Runs what the owner set on it.",
         {"id": WIDGET, "gesture": {"type": "string", "enum": list(PRESSES), "description": "tap by default."}}, ["id"]),
    tool("use", "set_slider", "Move a slider of the deck.", {"id": WIDGET, "percent": {"type": "number", "minimum": 0, "maximum": 100}}, ["id", "percent"]),
    tool("use", "set_variable", "Set a deck variable. Widgets and automations read it as vars.<name>.",
         {"name": text("The variable name."), "value": {"type": ["string", "number", "boolean"]}}, ["name", "value"]),
    tool("use", "show_message", "Show a banner on the DashHub screens.",
         {"title": text("Short title."), "body": text("Optional second line."), "sticky": {"type": "boolean", "description": "Stays until dismissed."},
          "page": text("A page id or name: tapping the banner opens it.")}, ["title"]),
    tool("full", "run_actions", "Run actions right now without a button, such as switching an OBS scene or muting the mic.",
         {"actions": ACTIONS}, ["actions"], destructiveHint=True),
    tool("full", "add_widgets", "Add one or several widgets to a page, all or nothing. Returns their ids and places.",
         {"page": PAGE, "widgets": {"type": "array", "items": A_WIDGET},
          "replace": {"type": "boolean", "description": "Clear the page first, to redo it in one go. A widget sent with the id it had keeps it."}},
         ["page", "widgets"], destructiveHint=False),
    tool("full", "update_widget", "Change fields of a widget, move it, resize it or send it to another page. A field set to null is removed.",
         {"id": WIDGET, "changes": {"type": "object", "description": "Only the fields to change."}, "page": text("Move it to this page.")},
         ["id", "changes"], destructiveHint=False),
    tool("full", "remove_widget", "Remove a widget from the deck.", {"id": WIDGET}, ["id"], destructiveHint=True),
    tool("full", "add_page", "Add an empty page at the end of the deck. Returns its id.",
         {"name": text("The page name."), "icon": text("An icon name. grid by default.")}, ["name"], destructiveHint=False),
    tool("full", "update_page", "Rename a page, change its icon or move it in the list.",
         {"page": PAGE, "name": text("New name."), "icon": text("New icon."), "position": {"type": "integer", "description": "1 is the first page."}},
         ["page"], destructiveHint=False),
    tool("full", "remove_page", "Remove a page and everything on it.", {"page": PAGE}, ["page"], destructiveHint=True),
    tool("full", "save_sequence", "Create a sequence, or change one when id is given.",
         {"id": text("The sequence to change. Leave it out to create one."), "name": text("Its name."), "actions": ACTIONS}, destructiveHint=False),
    tool("full", "save_automation", "Create an automation, or change one when id is given. It runs by itself from then on, unless enabled is false.",
         {"id": text("The automation to change. Leave it out to create one."), "name": text("Its name."), "trigger": TRIGGER, "actions": ACTIONS,
          "enabled": {"type": "boolean"}, "only": {**CONDS, "description": "Conditions checked when the trigger fires, such as " + CONDS["description"]},
          "cooldown": {"type": "number", "description": "Seconds between two runs."}, "also": {"type": "array", "items": TRIGGER, "description": "Other triggers."}},
         destructiveHint=False),
    tool("full", "save_profile", "Create a profile, or change one when id is given.",
         {"id": text("The profile to change. Leave it out to create one."), "name": text("Its name."), "icon": text("An icon name."),
          "pages": {"type": "array", "items": PAGE, "description": "The pages it shows, by id or name."}, "defaultPage": text("The page it opens on, by id or name."),
          "trigger": {"type": "string", "enum": ["manual", "foreground", "fullscreen", "launch", "hours", "state"],
                      "description": "When screens switch to it: by hand, while one of apps is in front, in front and full screen, when one starts, between two hours, or while conditions hold."},
          "apps": {"type": "array", "items": {"type": "string"}, "description": "Program names such as obs64.exe."},
          "from": text("HH:MM, for hours."), "to": text("HH:MM, for hours."),
          "days": {"type": "array", "items": {"type": "integer"}, "description": "1 is Monday, empty for every day."}, "when": {**CONDS, "description": "For state: " + CONDS["description"]}},
         destructiveHint=False),
    tool("full", "remove_saved", "Remove a sequence, an automation or a profile.",
         {"kind": {"type": "string", "enum": list(SAVED)}, "id": text("Its id from get_logic.")}, ["kind", "id"], destructiveHint=True),
    tool("full", "configure_extension", "Turn an extension on or off, or change its settings.",
         {"id": text("An extension id."), "enabled": {"type": "boolean"},
          "settings": {"type": "object", "description": "Setting keys from get_extension and their new values."}}, ["id"], destructiveHint=True),
    tool("full", "undo", "Revert your last change to the deck. Call it again to go further back.", destructiveHint=True),
]


def brief(f):
    out = {k: f[k] for k in ("key", "label", "kind", "default", "help") if f.get(k) not in (None, "")}
    if f.get("choices"):
        out["choices"] = [c[0] for c in f["choices"]]
    if f.get("url"):
        out["options"] = "get_options"
    if f.get("fields"):
        out["fields"] = [brief(x) for x in f["fields"]]
    return out


def dig(fields, key):
    for f in fields:
        found = f if f["key"] == key else dig(f.get("fields") or [], key)
        if found:
            return found


def clash(page, box):
    return any(box["x"] < o["x"] + o["w"] and o["x"] < box["x"] + box["w"] and box["y"] < o["y"] + o["h"] and o["y"] < box["y"] + box["h"]
               for o in page["widgets"])


def fits(page, box):
    return (box["x"] >= 0 and box["y"] >= 0 and box["w"] >= 1 and box["h"] >= 1 and box["x"] + box["w"] <= page["cols"] * 2
            and box["y"] + box["h"] <= page["rows"] * 2 and not clash(page, box))


def free(page, w, h):
    return next(({"x": x, "y": y} for y in range(page["rows"] * 2 - h + 1) for x in range(page["cols"] * 2 - w + 1)
                 if not clash(page, {"x": x, "y": y, "w": w, "h": h})), None)


def where(cfg, wid):
    for page in cfg["pages"]:
        for widget in page["widgets"]:
            if widget["id"] == wid:
                return page, widget
    raise LookupError(f"No widget has the id {wid}. Call get_deck for the current ones.")


def page_of(cfg, ref):
    ref = str(ref or "").strip()
    found = [p for p in cfg["pages"] if p["id"] == ref] or [p for p in cfg["pages"] if p["name"].lower() == ref.lower()]
    if not found:
        raise LookupError(f"No page {ref!r}. Pages: " + ", ".join(f"{p['name']} ({p['id']})" for p in cfg["pages"]))
    return found[0]


class DeckTools:
    """Its owner gives host, http, notify() and _level(), and starts with undone = [] and saved = None."""
    max_options = 300
    max_text = MAX_TEXT
    refusal = "The owner did not allow this. They can change it in DashHub, under Extensions, AI assistants."

    async def _call(self, name, arguments):
        try:
            level = next((level for level, spec in TOOLS if spec["name"] == name), None)
            if level is None:
                raise LookupError(f"Unknown tool {name}")
            if LEVELS.index(level) > self._level():
                raise PermissionError(self.refusal)
            out = await getattr(self, f"tool_{name}")(**arguments)
            out = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
            return {"content": [{"type": "text", "text": out if len(out) <= self.max_text else out[:self.max_text] + " (cut: ask for less at once)"}]}
        except REFUSED as e:
            return {"content": [{"type": "text", "text": str(e) or type(e).__name__}], "isError": True}

    def _catalog(self):
        return [p for p in self.host.manifest(admin=True)["plugins"] if p["enabled"]]

    def _extension(self, pid):
        found = next((p for p in self.host.manifest(admin=True)["plugins"] if p["id"] == pid), None)
        if not found:
            raise LookupError(f"No extension has the id {pid}. Call list_extensions.")
        return found

    async def tool_get_deck(self):
        cfg = self.host.deck

        def short(w):
            out = {"id": w["id"], "type": w["type"], "at": [w.get(k) for k in ("x", "y", "w", "h")]}
            for key in ("label", "name", "control"):
                if w.get(key):
                    out[key] = w[key]
            if w.get("actions"):
                out["runs"] = [a.get("do") for a in deck.walk(w["actions"])]
            if w.get("children"):
                out["children"] = [short(c) for c in w["children"]]
            return out

        return {"access": LEVELS[self._level()],
                "pages": [{"id": p["id"], "name": p["name"], "icon": p["icon"], "size": [p["cols"] * 2, p["rows"] * 2],
                           "widgets": [short(w) for w in p["widgets"]]} for p in cfg["pages"]],
                "variables": self.host.state.get("vars") or {},
                "sequences": [{"id": s["id"], "name": s.get("name")} for s in cfg.get("sequences") or []],
                "automations": [{"id": a["id"], "name": a.get("name"), "enabled": a.get("enabled")} for a in cfg.get("automations") or []],
                "profiles": [{"id": p["id"], "name": p.get("name"), "pages": p.get("pages")} for p in cfg.get("profiles") or []]}

    async def tool_get_page(self, page):
        return page_of(self.host.deck, page)

    async def tool_get_logic(self):
        return {key: self.host.deck.get(key) or [] for key in SAVED.values()}

    async def tool_get_state(self, path=""):
        path = str(path or "").strip()
        top = path.partition(".")[0]
        plugin = self.host.plugins.get(top)
        if plugin and not self.host.usage.wants(plugin):
            # An extension no widget uses is not polled: wake it and give it a moment to answer.
            before = self.host.state.get(top)
            self.host.usage.touch(top)
            for _ in range(15):
                await asyncio.sleep(0.1)
                if self.host.state.get(top) is not before:
                    break
        node = self.host.visible(self.host.state, "view")
        if not path:
            return sorted(node)
        for part in path.split("."):
            try:
                node = node[int(part)] if isinstance(node, list) else node[part]
            except (KeyError, IndexError, ValueError, TypeError):
                raise LookupError(f"Nothing at {path}. Call get_state without a path for the top-level keys.") from None
        return node

    async def tool_list_actions(self, search="", extension=""):
        words, found = str(search or "").lower().split(), {}
        for p in self._catalog():
            for kind in ("actions", "controls"):
                for a in p[kind]:
                    about = f"{a['id']} {a['label']} {p['name']}".lower()
                    if a.get("hidden") or (extension and p["id"] != extension) or not all(word in about for word in words):
                        continue
                    found.setdefault(p["id"], []).append(
                        {"id": a["id"], "name": a["label"], "for": "slider" if kind == "controls" else "button", "params": [brief(f) for f in a["fields"] if f.get("kind") != "hidden"]}
                        if words or extension else f"{a['id']}: {a['label']}" + (" (slider control)" if kind == "controls" else ""))
        if not found:
            raise LookupError("Nothing matches. list_extensions shows which extensions are on.")
        return found

    async def tool_list_widget_types(self, extension=""):
        if not extension:
            return {"core": {kind: {"size": [w, h], "fields": fields} for kind, (w, h, fields) in CORE.items()},
                    "extensions": {p["id"]: [f"{w['type']}: {w['label']}" for w in p["widgets"]] for p in self._catalog() if p["widgets"]}}
        p = self._extension(extension)
        return {"widgets": [{"type": w["type"], "name": w["label"], "size": [w.get("w", 4), w.get("h", 2)], "fields": [brief(f) for f in w["fields"]]}
                            for w in p["widgets"]],
                "ready_made": [x["widget"] for x in p["presets"] if not x.get("hidden") and isinstance(x.get("widget"), dict)]}

    async def tool_get_options(self, of, field, values=None, search=""):
        catalog = self._catalog()
        metas = [x["fields"] for p in catalog for kind in ("actions", "controls", "widgets") for x in p[kind] if of in (x.get("id"), x.get("type"))]
        metas += [p["settings"] for p in catalog if p["id"] == of]
        found = next(filter(None, (dig(fields, field) for fields in metas)), None)
        if not found:
            raise LookupError(f"{of} has no param {field}. list_actions and list_widget_types give the params.")
        if found.get("choices"):
            return [{"value": c[0], "label": c[1]} for c in found["choices"]]
        if not found.get("url"):
            raise LookupError(f"{field} has no list of values: it takes a {found['kind']}.")
        url = re.sub(r"\{(\w+)\}", lambda m: quote(str((values or {}).get(m[1], "")), safe=""), found["url"])
        async with self.http.get(f"http://127.0.0.1:{self.host.settings['port']}{url}") as answer:
            if answer.status != 200:
                raise LookupError(f"No list right now (the extension answered {answer.status}). Its status in list_extensions may say why.")
            words = str(search or "").lower().split()
            listed = [o for o in await answer.json() if not words
                      or all(word in " ".join(str(o.get(k) or "") for k in ("value", "label", "group")).lower() for word in words)]
        if len(listed) > self.max_options:
            return {"values": listed[:self.max_options], "more": f"{len(listed) - self.max_options} others: use search to narrow the list."}
        return listed

    async def tool_list_extensions(self):
        return [{"id": p["id"], "name": p["name"], "does": p["description"], "on": p["enabled"], **({"status": p["status"]} if p["status"] else {})}
                for p in self.host.manifest(admin=True)["plugins"]]

    async def tool_get_extension(self, id):
        p = self._extension(id)
        return {"id": p["id"], "name": p["name"], "does": p["description"], "on": p["enabled"], "status": p["status"],
                "settings": [brief(f) for f in p.get("settings") or []], "values": p.get("config") or {}, "secrets_set": p.get("secrets_set") or []}

    def _ran(self, out, done):
        if out["errors"]:
            raise RuntimeError(" / ".join(out["errors"]))
        return done + (" Steps that only run on a screen (page change, sound on the screen) were skipped." if out.get("client") else "")

    async def tool_press_button(self, id, gesture="tap"):
        widget = deck.find(self.host.deck, id)
        if not widget:
            raise LookupError(f"No widget has the id {id}. Call get_deck for the current ones.")
        chosen = widget.get(PRESSES.get(gesture, "actions")) or widget.get("actions")
        if not chosen or widget.get("review"):
            raise LookupError("This widget runs nothing on a press.")
        if gesture == "tap" and widget.get("cycle"):
            self.host.advance(widget)
        return self._ran(await self.host.run(chosen), f"Pressed {widget.get('label') or id}.")

    async def tool_set_slider(self, id, percent):
        _, widget = where(self.host.deck, id)
        if widget.get("control") not in self.host.controls or widget.get("review"):
            raise LookupError("This widget is not a working slider.")
        await self.host.set_control(deck.with_others(self.host.deck, id, widget), float(percent) / 100)
        return f"Set to {round(float(percent))} %."

    async def tool_set_variable(self, name, value):
        name = str(name).strip()
        if not re.fullmatch(r"\w{1,40}", name) or not isinstance(value, (str, int, float, bool)):
            raise ValueError("A variable has a name of letters, digits and underscores, and a text, number or true/false value.")
        self.host.set_var(name, value)
        return f"vars.{name} is now {value!r}."

    async def tool_show_message(self, title, body="", sticky=False, page=None):
        title = str(title or "").strip()
        if not title:
            raise ValueError("A message needs a title.")
        self.notify(title[:120], str(body or "")[:500], sticky=bool(sticky), page=page_of(self.host.deck, page)["id"] if page else None)
        return "Shown."

    def _known(self, actions):
        if not isinstance(actions, list) or not all(isinstance(a, dict) for a in actions):
            raise ValueError('Actions are a list of objects such as {"do": "media.toggle"}.')
        for a in deck.walk(actions):
            if a.get("do") not in self.host.actions:
                raise LookupError(f"No action is called {a.get('do')}. Call list_actions. Its extension may be off: see list_extensions.")

    async def tool_run_actions(self, actions):
        self._known(actions)
        return self._ran(await self.host.run(actions), "Done.")

    def _save(self, cfg):
        # Twenty live decks weigh megabytes, their compressed text a few hundred kB.
        steps = [*(self.undone[-19:] if self.host.deck is self.saved else []), zlib.compress(json.dumps(self.host.deck).encode())]
        self.host.set_deck(cfg)
        self.undone = steps
        self.saved = self.host.deck

    def _sizes(self, widgets):
        sizes = {k: v[:2] for k, v in CORE.items()}
        if any(w.get("type") not in sizes for w in widgets if isinstance(w, dict)):
            sizes.update({w["type"]: (w.get("w", 4), w.get("h", 2)) for p in self._catalog() for w in p["widgets"]})
        return sizes

    def _ready(self, widget, page, sizes):
        if not isinstance(widget, dict):
            raise ValueError("A widget is an object with a type and its fields.")
        kind = widget.get("type")
        if kind not in sizes:
            raise LookupError(f"No widget type is called {kind}. Call list_widget_types. Its extension may be off: see list_extensions.")
        for key in PRESSES.values():
            if key in widget:
                self._known(widget[key])
        if kind == "slider" and widget.get("control") not in self.host.controls:
            raise LookupError(f"No control is called {widget.get('control')}. list_actions marks the ones a slider can drive.")
        w, h = (int(widget.get(key, default)) for key, default in zip("wh", sizes[kind]))
        spot = {"x": int(widget["x"]), "y": int(widget["y"])} if "x" in widget and "y" in widget else free(page, w, h)
        size = f"{page['cols'] * 2}x{page['rows'] * 2}"
        if not spot:
            raise ValueError(f"No room left for a {w}x{h} widget on {page['name']} ({size}). Make it smaller, remove something or add a page.")
        if not fits(page, {**spot, "w": w, "h": h}):
            hint = free(page, w, h)
            raise ValueError(f"A {w}x{h} widget at x {spot['x']}, y {spot['y']} overlaps another one or leaves the page ({size}). "
                             + (f"x {hint['x']}, y {hint['y']} is free." if hint else "Nothing that size fits on this page."))
        owner = widget.get("control") if kind == "slider" else next((a.get("do") for a in widget.get("actions") or []), "") if kind == "button" else kind
        owner = self.host.plugins.get(str(owner).split(".")[0])
        return {**widget, **spot, "w": w, "h": h, **({"requires": owner.id} if owner and not owner.builtin and "requires" not in widget else {})}

    async def tool_add_widgets(self, page, widgets, replace=False):
        if not isinstance(widgets, list) or not widgets:
            raise ValueError("widgets is a list with at least one widget.")
        cfg = copy.deepcopy(self.host.deck)
        target, added, sizes, kept = page_of(cfg, page), [], self._sizes(widgets), set()
        if replace:
            kept = {w["id"] for w in target["widgets"]}
            target["widgets"] = []
        for widget in widgets:
            ready = self._ready({k: v for k, v in widget.items() if k != "id"} if isinstance(widget, dict) else widget, target, sizes)
            wid = widget.get("id") if isinstance(widget.get("id"), str) and widget["id"] in kept else deck.new_id()
            kept.discard(wid)
            added.append({**ready, "id": wid})
            target["widgets"].append(added[-1])
        self._save(cfg)
        return [{k: w[k] for k in ("id", "type", "label", "x", "y", "w", "h") if k in w} for w in added]

    async def tool_update_widget(self, id, changes, page=None):
        cfg = copy.deepcopy(self.host.deck)
        home, widget = where(cfg, id)
        if not isinstance(changes, dict) or changes.get("type") not in (None, widget["type"]):
            raise ValueError("changes holds the fields to change. A widget keeps its type: remove it and add another one instead.")
        target = page_of(cfg, page) if page else home
        merged = {k: v for k, v in {**widget, **changes, "id": id}.items() if v is not None}
        if target is not home and not {"x", "y"} <= set(changes):
            merged.pop("x", None)
            merged.pop("y", None)
        home["widgets"].remove(widget)
        target["widgets"].append(self._ready(merged, target, self._sizes([merged])))
        self._save(cfg)
        return target["widgets"][-1]

    async def tool_remove_widget(self, id):
        cfg = copy.deepcopy(self.host.deck)
        page, widget = where(cfg, id)
        page["widgets"].remove(widget)
        self._save(cfg)
        return f"Removed from {page['name']}."

    async def tool_add_page(self, name, icon="grid"):
        cfg = copy.deepcopy(self.host.deck)
        cfg["pages"].append({"id": deck.new_id(), "name": str(name).strip()[:60] or "Page", "icon": str(icon or "grid"), "cols": 8, "rows": 5, "widgets": []})
        self._save(cfg)
        return {"id": cfg["pages"][-1]["id"], "name": cfg["pages"][-1]["name"], "size": [16, 10]}

    async def tool_update_page(self, page, name=None, icon=None, position=None):
        cfg = copy.deepcopy(self.host.deck)
        target = page_of(cfg, page)
        target.update({k: str(v).strip()[:60] for k, v in (("name", name), ("icon", icon)) if v})
        if position is not None:
            cfg["pages"].remove(target)
            cfg["pages"].insert(max(0, int(position) - 1), target)
        self._save(cfg)
        return [f"{p['name']} ({p['id']})" for p in cfg["pages"]]

    async def tool_remove_page(self, page):
        cfg = copy.deepcopy(self.host.deck)
        target = page_of(cfg, page)
        if len(cfg["pages"]) == 1:
            raise ValueError("A deck keeps at least one page.")
        cfg["pages"].remove(target)
        self._save(cfg)
        return f"Removed {target['name']} and its {len(target['widgets'])} widgets."

    def _conds(self, node):
        conds = node.get("conds") if isinstance(node, dict) else None
        if not isinstance(conds, list) or not conds or not all(isinstance(c, dict) and c.get("path") and c.get("op") in OPS for c in conds):
            raise ValueError('Conditions look like {"conds": [{"path": "system.cpu", "op": ">", "value": "80"}], "join": "and"}. Ops: ' + ", ".join(OPS))

    def _trigger(self, trigger):
        kind = trigger.get("kind") if isinstance(trigger, dict) else None
        if kind not in TRIGGERS:
            raise ValueError(f"A trigger has a kind among {', '.join(TRIGGERS)}.")
        if kind == "time" and not deck.HOUR.fullmatch(str(trigger.get("at"))):
            raise ValueError("A time trigger needs at, such as 18:05.")
        if kind == "interval" and not 1 <= float(trigger.get("every") or 0) <= 1440:
            raise ValueError("An interval trigger needs every, from 1 to 1440 minutes.")
        if kind == "when":
            self._conds(trigger)
        needed = {"change": "path", "keys": "keys", "click": "button"}.get(kind)
        if needed and not (isinstance(trigger.get(needed), str) and trigger[needed].strip()):
            raise ValueError(f"A {kind} trigger needs {needed}.")

    def _store(self, kind, id, fields, needed):
        cfg = copy.deepcopy(self.host.deck)
        items = cfg.setdefault(SAVED[kind], [])
        item = next((i for i in items if i["id"] == id), None) if id else {"id": deck.new_id()}
        if item is None:
            raise LookupError(f"No {kind} has the id {id}. Call get_logic for the current ones.")
        item.update({k: v for k, v in fields.items() if v is not None})
        missing = [k for k in needed if not item.get(k)]
        if missing:
            raise ValueError(f"A new {kind} needs {' and '.join(missing)}.")
        if not id:
            items.append(item)
        self._save(cfg)
        return next(i for i in self.host.deck[SAVED[kind]] if i["id"] == item["id"])

    async def tool_save_sequence(self, id=None, name=None, actions=None):
        if actions is not None:
            self._known(actions)
        return self._store("sequence", id, {"name": name and str(name).strip()[:60], "actions": actions}, ("name", "actions"))

    async def tool_save_automation(self, id=None, name=None, trigger=None, actions=None, enabled=None, only=None, cooldown=None, also=None):
        if actions is not None:
            self._known(actions)
        for start in [*([trigger] if trigger is not None else []), *(also or [])]:
            self._trigger(start)
        if only:
            self._conds(only)
        return self._store("automation", id, {"name": name and str(name).strip()[:60], "trigger": trigger, "actions": actions, "only": only, "also": also,
                                              "enabled": None if enabled is None else bool(enabled),
                                              "cooldown": None if cooldown is None else max(0, float(cooldown))}, ("name", "trigger", "actions"))

    async def tool_save_profile(self, id=None, **fields):
        spec = next(spec for _, spec in TOOLS if spec["name"] == "save_profile")["inputSchema"]["properties"]
        if unknown := set(fields) - set(spec):
            raise ValueError(f"Unknown fields: {', '.join(sorted(unknown))}.")
        if fields.get("trigger") not in (None, *spec["trigger"]["enum"]):
            raise ValueError(f"trigger is one of {', '.join(spec['trigger']['enum'])}.")
        if fields.get("pages") is not None:
            fields["pages"] = [page_of(self.host.deck, p)["id"] for p in fields["pages"]]
        if fields.get("defaultPage"):
            fields["defaultPage"] = page_of(self.host.deck, fields["defaultPage"])["id"]
        if fields.get("when"):
            self._conds(fields["when"])
        return self._store("profile", id, {"trigger": None if id else "manual", **{k: v for k, v in fields.items() if v is not None}}, ("name", "pages"))

    async def tool_remove_saved(self, kind, id):
        if kind not in SAVED:
            raise ValueError(f"kind is one of {', '.join(SAVED)}.")
        cfg = copy.deepcopy(self.host.deck)
        found = next((i for i in cfg.get(SAVED[kind]) or [] if i["id"] == id), None)
        if not found:
            raise LookupError(f"No {kind} has the id {id}. Call get_logic for the current ones.")
        cfg[SAVED[kind]].remove(found)
        self._save(cfg)
        return f"Removed {found.get('name') or id}."

    async def tool_undo(self):
        if not self.undone or self.host.deck is not self.saved:
            self.undone.clear()
            raise LookupError("Nothing to undo: your changes are not the latest ones on this deck.")
        self.host.set_deck(json.loads(zlib.decompress(self.undone.pop())))
        self.saved = self.host.deck
        return f"Undone. {len(self.undone)} more to undo."

    async def tool_configure_extension(self, id, enabled=None, settings=None):
        plugin = self.host.plugins.get(id)
        if not plugin:
            raise LookupError(f"No extension has the id {id}. Call list_extensions.")
        if plugin.id == "mcp":
            raise PermissionError("Only the owner changes this extension, in DashHub.")
        if settings:
            unknown = set(settings) - {f["key"] for f in plugin.settings} if isinstance(settings, dict) else {"settings"}
            if unknown:
                raise ValueError(f"Unknown settings: {', '.join(sorted(unknown))}. get_extension gives the keys.")
            await self.host.set_config(id, settings)
        if enabled is not None:
            if plugin.id.startswith("pc-"):
                raise ValueError("This is a linked PC, not an extension: unlink it in DashHub instead.")
            await self.host.set_enabled(id, bool(enabled))
        on = self.host.enabled(plugin)
        return {"on": on, "status": plugin.status() if on else None}
