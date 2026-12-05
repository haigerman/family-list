"""
Upload-Links: Dateien direkt vom Browser an eine Notiz hängen, ohne Umweg über den Chat.

Im Chat kann Claude eine Datei nur als Base64-Text im Werkzeug-Aufruf weiterreichen – das geht
praktisch nur bei sehr kleinen Dateien. Für Fotos, PDFs usw. erzeugt der Wrapper stattdessen einen
Link (24 Stunden gültig, nur für diese eine Notiz); die Seite dahinter lädt die gewählten Dateien
direkt hoch.
"""

from __future__ import annotations

import html
import mimetypes
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable
from zoneinfo import ZoneInfo
from urllib.parse import unquote

import anyio
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.routing import Route

from .opencloud import OpenCloudError
from .service import FileInput, NotesService

MAX_UPLOAD = 50 * 1024 * 1024
VALID_SECONDS = 24 * 3600


@dataclass
class Grant:
    note_id: str
    person: str | None
    title: str
    expires: float


class UploadGrants:
    """Gültige Upload-Links (nur im Speicher: ein Neustart des Wrappers macht sie ungültig)."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._grants: dict[str, Grant] = {}
        self._lock = threading.Lock()
        self.clock = clock

    def create(self, note_id: str, person: str | None, title: str) -> str:
        token = secrets.token_urlsafe(24)
        with self._lock:
            now = self.clock()
            self._grants = {k: g for k, g in self._grants.items() if g.expires > now}
            self._grants[token] = Grant(note_id, person, title, now + VALID_SECONDS)
        return token

    def get(self, token: str) -> Grant | None:
        with self._lock:
            g = self._grants.get(token)
            return g if g and g.expires > self.clock() else None


_HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src 'self'",
}

_PAGE = """<!doctype html>
<html lang="de"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Anhang hochladen – Family List</title>
<style>
 body{margin:0;min-height:100vh;font-family:system-ui,sans-serif;color:#eaf1f1;
      background:linear-gradient(#0f1a24,#123238);display:flex;justify-content:center}
 main{width:100%;max-width:520px;padding:32px 16px}
 h1{font-weight:300;font-size:28px;margin:0 0 4px} p{color:#b8c7c9;margin:0 0 20px}
 .card{background:#213a42;border:1px solid rgba(255,255,255,.085);border-radius:20px;padding:20px}
 label{display:block;text-align:center;background:#e8c77a;color:#2a1e05;border-radius:20px;padding:16px;
       font-weight:600;cursor:pointer} input{display:none}
 ul{list-style:none;padding:0;margin:16px 0 0} li{padding:8px 0;border-top:1px solid rgba(255,255,255,.08)}
 .ok{color:#8cc7c4} .err{color:#ff8a65} small{color:#b8c7c9}
</style></head><body><main>
<h1>Anhang hochladen</h1>
<p>An die Notiz <b>„{title}“</b> – Fotos, PDFs oder andere Dateien bis {max_mb} MB.</p>
<div class="card">
 <label>Dateien wählen<input id="f" type="file" multiple></label>
 <ul id="l"></ul>
 <small>Der Link gilt bis {until}. Die Dateien erscheinen in der App bei der Notiz.</small>
</div>
<script>
const list=document.getElementById('l');
document.getElementById('f').addEventListener('change',async e=>{
 for(const file of e.target.files){
  const li=document.createElement('li'); li.textContent='⏳ '+file.name; list.appendChild(li);
  if(file.size>{max_bytes}){li.textContent='✕ '+file.name+' – zu groß'; li.className='err'; continue;}
  try{
   const r=await fetch(location.pathname.replace(/\\/$/,'')+'/'+encodeURIComponent(file.name),
     {method:'PUT',body:file,headers:{'Content-Type':file.type||'application/octet-stream'}});
   const j=await r.json();
   if(r.ok){li.textContent='✓ '+j.name; li.className='ok';}
   else{li.textContent='✕ '+file.name+' – '+(j.error||r.status); li.className='err';}
  }catch(err){li.textContent='✕ '+file.name+' – Verbindung abgebrochen'; li.className='err';}
 }
 e.target.value='';
});
</script></main></body></html>"""


def upload_routes(grants: UploadGrants, get_service: Callable[[], NotesService], tz: str = "Europe/Berlin") -> list[Route]:
    zone = ZoneInfo(tz)

    def gone() -> HTMLResponse:
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8><body style='font-family:sans-serif;background:#0f1a24;color:#eaf1f1;padding:32px'>"
            "<h1>Link abgelaufen</h1><p>Bitte im Chat einen neuen Upload-Link anfordern.</p>",
            status_code=404, headers=_HEADERS,
        )

    async def page(request: Request) -> Response:
        g = grants.get(request.path_params["token"])
        if g is None:
            return gone()
        until = datetime.fromtimestamp(g.expires, zone).strftime("%d.%m., %H:%M Uhr")
        body = (_PAGE.replace("{title}", html.escape(g.title)).replace("{max_mb}", str(MAX_UPLOAD // 1024 // 1024))
                .replace("{max_bytes}", str(MAX_UPLOAD)).replace("{until}", until))
        return HTMLResponse(body, headers=_HEADERS)

    async def put(request: Request) -> Response:
        g = grants.get(request.path_params["token"])
        if g is None:
            return JSONResponse({"error": "Link abgelaufen"}, status_code=404, headers=_HEADERS)
        name = unquote(request.path_params["name"]).strip() or "Anhang"
        if int(request.headers.get("content-length") or 0) > MAX_UPLOAD:
            return JSONResponse({"error": "zu groß"}, status_code=413, headers=_HEADERS)
        chunks, size = [], 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_UPLOAD:
                return JSONResponse({"error": "zu groß"}, status_code=413, headers=_HEADERS)
            chunks.append(chunk)
        if size == 0:
            return JSONResponse({"error": "leere Datei"}, status_code=400, headers=_HEADERS)
        ctype = (request.headers.get("content-type") or "").split(";")[0].strip()
        if not ctype or ctype == "application/octet-stream":
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        f = FileInput(name, b"".join(chunks), ctype)
        try:
            note = await anyio.to_thread.run_sync(lambda: get_service().append(g.note_id, "", g.person, [f]))
        except OpenCloudError as e:
            return JSONResponse({"error": str(e)}, status_code=502, headers=_HEADERS)
        return JSONResponse({"name": note.attachments[-1].name}, headers=_HEADERS)

    return [
        Route("/upload/{token}", page, methods=["GET"]),
        Route("/upload/{token}/{name:path}", put, methods=["PUT"]),
    ]
