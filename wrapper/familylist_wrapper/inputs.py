"""Anhänge annehmen: als Base64, aus einer Web-Adresse oder als Markdown, aus dem ein PDF wird."""

from __future__ import annotations

import base64
import binascii
import ipaddress
import mimetypes
import socket
from datetime import datetime
from urllib.parse import unquote, urlparse

import httpx
from pydantic import BaseModel, Field

from . import pdf
from .notes import safe_file_name
from .opencloud import OpenCloudError
from .service import FileInput

MAX_BYTES = 25 * 1024 * 1024


class AttachmentInput(BaseModel):
    """
    One attachment. Give exactly one source:
    - pdf_markdown: Markdown text that the server typesets into a clean A4 PDF (headings, lists,
      tables, bold/italic). Best choice for anything Claude writes (pro/con lists, plans, summaries).
    - content_base64: the file's bytes, base64-encoded (small files such as a photo or an existing PDF).
    - url: a public http(s) address the server downloads the file from.
    """

    filename: str = Field(description="File name incl. extension, e.g. 'Pro-Kontra-Switch.pdf' or 'Foto.jpg'. For pdf_markdown the extension .pdf is added if missing.")
    pdf_markdown: str | None = Field(default=None, description="Markdown content to render as PDF. The PDF title is taken from pdf_title or the file name.")
    pdf_title: str | None = Field(default=None, description="Heading printed at the top of the generated PDF (only with pdf_markdown).")
    content_base64: str | None = Field(default=None, description="File content, base64-encoded.")
    url: str | None = Field(default=None, description="Public http(s) URL to download the file from.")


def to_file(a: AttachmentInput, *, now: datetime | None = None) -> FileInput:
    sources = [x for x in (a.pdf_markdown, a.content_base64, a.url) if x]
    if len(sources) != 1:
        raise OpenCloudError(f"Anhang „{a.filename}“: genau eine Quelle angeben (pdf_markdown, content_base64 oder url).")
    name = a.filename.strip() or "Anhang"
    if a.pdf_markdown:
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        title = (a.pdf_title or name[:-4].replace("-", " ").replace("_", " ")).strip()
        return FileInput(safe_file_name(name), pdf.render(title, a.pdf_markdown, created=now), "application/pdf")
    if a.content_base64:
        try:
            data = base64.b64decode(a.content_base64.split(",", 1)[-1] if a.content_base64.startswith("data:") else a.content_base64, validate=False)
        except (binascii.Error, ValueError) as e:
            raise OpenCloudError(f"Anhang „{name}“: kein gültiges Base64.") from e
        if len(data) > MAX_BYTES:
            raise OpenCloudError(f"Anhang „{name}“ ist zu groß (höchstens {MAX_BYTES // 1024 // 1024} MB).")
        return FileInput(safe_file_name(name), data, _type(name))
    data, content_type, remote_name = fetch(a.url or "")
    if "." not in name and remote_name:
        name = remote_name
    return FileInput(safe_file_name(name), data, content_type or _type(name))


def _type(name: str) -> str:
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


def _public(host: str) -> None:
    """Nur öffentliche Adressen – der Server soll nicht in sein eigenes Netz greifen."""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        raise OpenCloudError(f"Adresse „{host}“ nicht gefunden.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise OpenCloudError(f"„{host}“ ist keine öffentliche Adresse – solche Downloads sind gesperrt.")


def fetch(url: str, *, client: httpx.Client | None = None, check_host=_public) -> tuple[bytes, str | None, str | None]:
    """Lädt eine Datei (höchstens MAX_BYTES), folgt bis zu 5 Weiterleitungen – jede wird geprüft."""
    http = client or httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=False, headers={"User-Agent": "family-list-wrapper"})
    current = url.strip()
    for _ in range(6):
        parsed = urlparse(current)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise OpenCloudError("Nur http- und https-Adressen sind erlaubt.")
        check_host(parsed.hostname)
        with http.stream("GET", current) as r:
            if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("Location"):
                current = str(httpx.URL(current).join(r.headers["Location"]))
                continue
            if r.status_code != 200:
                raise OpenCloudError(f"Download fehlgeschlagen (HTTP {r.status_code}).")
            chunks, size = [], 0
            for chunk in r.iter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise OpenCloudError(f"Die Datei ist zu groß (höchstens {MAX_BYTES // 1024 // 1024} MB).")
                chunks.append(chunk)
            content_type = (r.headers.get("Content-Type") or "").split(";")[0].strip() or None
            remote_name = unquote(parsed.path.rsplit("/", 1)[-1]) or None
            return b"".join(chunks), content_type, remote_name
    raise OpenCloudError("Zu viele Weiterleitungen.")
