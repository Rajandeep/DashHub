"""Native GIF Studio with a local, playable animation library."""
import asyncio
import io
import re
import tempfile
import uuid
from pathlib import Path
from urllib.parse import unquote

from aiohttp import web
from PIL import Image
from dashhub.api import Plugin, field
from dashhub.paths import write_json

MAX_UPLOAD = 10 * 1024 * 1024
MAX_ITEMS = 100
ID = re.compile(r"[0-9a-f]{32}--[A-Za-z0-9 _.-]{1,72}\Z")


class GifStudio(Plugin):
    id = "gifstudio"
    scope = "network"
    private_storage = True
    name = "gifstudio.name"
    description = "gifstudio.description"
    icon = "image"
    settings = [field("giphy_key", "gifstudio.giphy_key", kind="secret", help="gifstudio.giphy_key_help")]
    widgets = [dict(type="gifstudio.player", label="gifstudio.player", icon="image", w=6, h=4,
                    keywords=["GIF", "animation", "pixel art", "video"], may=[], fields=[
                        field("seconds", "gifstudio.seconds", kind="number", default=60),
                        field("fit", "gifstudio.fit", kind="select", default="contain", choices=[["contain", "gifstudio.contain"], ["cover", "gifstudio.cover"]]),
                        field("rotate", "gifstudio.rotate", kind="bool", default=False),
                        field("controls", "gifstudio.controls", kind="bool", default=True),
                    ])]

    async def start(self):
        self.library = self.host.data / "gifstudio"
        self.library.mkdir(exist_ok=True)
        self.upload_lock = asyncio.Lock()
        legacy_key = await self.storage.get("giphy_key", "")
        if legacy_key and not self.config.get("giphy_key"):
            self.config["giphy_key"] = legacy_key
            write_json(self.data_dir / f"{self.id}.json", self.config)
        if legacy_key:
            await self.storage.delete("giphy_key")
        await self.configure()

    async def configure(self):
        self.giphy_key = (self.config.get("giphy_key") or "").strip()
        self.key_revision = uuid.uuid4().hex
        self._publish()

    def items(self):
        return [{"id": p.stem, "title": p.stem.split("--", 1)[1], "url": f"/p/gifstudio/play?id={p.stem.replace(' ', '%20')}"}
                for p in sorted(self.library.glob("*.mp4")) if p.is_file() and ID.fullmatch(p.stem)]

    def _publish(self):
        self.publish({"items": self.items(), "key_revision": self.key_revision})

    def routes(self):
        return [("GET", "play", self.play), ("POST", "upload", self.upload),
                ("GET", "giphy-key", self.get_giphy_key)]

    def key_response(self):
        return web.json_response({"key": self.giphy_key, "revision": self.key_revision}, headers={"Cache-Control": "no-store"})

    async def get_giphy_key(self, req):
        # GIPHY requires direct browser requests. Only authorized DashHub screens can fetch the web API key.
        if req["role"] not in ("admin", "control", "view"):
            raise web.HTTPForbidden()
        return self.key_response()

    async def play(self, req):
        ident = req.query.get("id", "")
        if not ID.fullmatch(ident):
            raise web.HTTPNotFound()
        path = self.library / f"{ident}.mp4"
        if not path.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Content-Type": "video/mp4", "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=86400"})

    async def upload(self, req):
        if req["role"] not in ("admin", "control"):
            raise web.HTTPForbidden()
        if req.content_type != "image/gif":
            raise web.HTTPUnsupportedMediaType(text="Choose a GIF file.")
        raw = bytearray()
        async for chunk in req.content.iter_chunked(65536):
            raw.extend(chunk)
            if len(raw) > MAX_UPLOAD:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=len(raw))
        try:
            image = Image.open(io.BytesIO(raw))
            if image.format != "GIF" or not image.is_animated or image.width * image.height > 2_100_000 or image.n_frames > 600 or image.width * image.height * image.n_frames > 240_000_000:
                raise ValueError()
        except (OSError, ValueError, Image.DecompressionBombError):
            raise web.HTTPBadRequest(text="Choose a valid animated GIF with up to 600 frames and 1920 × 1080 resolution.")
        filename = Path(unquote(req.headers.get("X-Gif-Name", "Animation.gif"))).stem
        name = re.sub(r"[^A-Za-z0-9 _.-]", " ", filename).strip(" .")[:72] or "Animation"
        async with self.upload_lock:
            if len(self.items()) >= MAX_ITEMS:
                raise web.HTTPBadRequest(text="The local library is full.")
            ident = f"{uuid.uuid4().hex}--{name}"
            with tempfile.TemporaryDirectory(dir=self.library) as temp:
                output = Path(temp) / "loop.mp4"
                proc = await asyncio.create_subprocess_exec(
                    "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "gif", "-ignore_loop", "1", "-i", "pipe:0", "-t", "30", "-vf", "scale=max(2\\,trunc(iw/2)*2):max(2\\,trunc(ih/2)*2)", "-an", "-c:v", "libx264", "-threads", "2", "-preset", "fast", "-crf", "22", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                try:
                    await asyncio.wait_for(proc.communicate(bytes(raw)), timeout=45)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
                    raise web.HTTPBadRequest(text="The GIF takes too long to convert.")
                if proc.returncode or output.stat().st_size == 0:
                    raise web.HTTPBadRequest(text="The GIF could not be converted.")
                # Keep the completed file only. The browser can pause and resume the loop.
                output.rename(self.library / f"{ident}.mp4")
                self._publish()
            return web.json_response({"id": ident})
