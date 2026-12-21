"""WebDAV-Zugriff auf den OpenCloud-Space – das Gegenstück zu cloud/OpenCloudClient.kt der App."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit
from xml.etree import ElementTree

import httpx


class OpenCloudError(Exception):
    """Fehler mit einer Meldung, die so an den Nutzer gehen kann."""


class Conflict(OpenCloudError):
    """Die Datei wurde inzwischen von jemand anderem geändert."""


@dataclass(frozen=True)
class Space:
    id: str
    name: str
    webdav_url: str


def split_path(path: str) -> list[str]:
    """Wie OpenCloudClient.splitPath: Teile eines Pfads im Space, ohne „..“ und „.“."""
    parts = []
    for seg in path.replace("\\", "/").split("/"):
        if "%" in seg:
            seg = unquote(seg)
        seg = seg.strip()
        if seg and seg not in (".", ".."):
            parts.append(seg)
    return parts


def _failure(code: int, action: str) -> OpenCloudError:
    return OpenCloudError({
        401: "Anmeldung bei OpenCloud abgelehnt – Benutzername und App-Token prüfen.",
        403: "Kein Zugriff auf diesen Space in OpenCloud.",
        404: "Unter dieser Adresse wurde nichts gefunden.",
        507: "Der Speicherplatz in OpenCloud ist voll.",
    }.get(code, f"{action} fehlgeschlagen (HTTP {code})."))


class OpenCloud:
    def __init__(self, base_url: str, user: str, token: str, *, transport: httpx.BaseTransport | None = None):
        base = base_url.strip().rstrip("/")
        if "://" not in base:
            base = "https://" + base
        self.base = base
        self.http = httpx.Client(
            auth=(user, token), timeout=httpx.Timeout(30.0, connect=15.0), transport=transport,
            headers={"User-Agent": "family-list-wrapper"},
        )

    # ------------------------------------------------------------ Spaces

    def list_spaces(self) -> list[Space]:
        r = self._send("GET", self.base + "/graph/v1.0/me/drives")
        if r.status_code != 200:
            raise _failure(r.status_code, "Spaces lesen")
        spaces = []
        for d in r.json().get("value", []):
            root = d.get("root") or {}
            if d.get("driveType") != "project" or "deleted" in root or not root.get("webDavUrl"):
                continue
            spaces.append(Space(d.get("id", ""), d.get("name") or "Space", root["webDavUrl"].rstrip("/")))
        return sorted(spaces, key=lambda s: s.name.lower())

    def find_space(self, name: str) -> Space:
        spaces = self.list_spaces()
        for s in spaces:
            if s.name.strip().lower() == name.strip().lower():
                return s
        names = ", ".join(s.name for s in spaces) or "keine"
        raise OpenCloudError(f"Space „{name}“ nicht gefunden. Verfügbar: {names}.")

    # ------------------------------------------------------------ Dateien

    def url(self, space_url: str, path: str | list[str]) -> str:
        parts = split_path(path) if isinstance(path, str) else path
        return space_url.rstrip("/") + "".join("/" + quote(p, safe="") for p in parts)

    def read(self, space_url: str, name: str) -> tuple[str | None, str | None]:
        """Inhalt und ETag; (None, None), wenn es die Datei noch nicht gibt. [name] darf in einem Ordner liegen."""
        r = self._send("GET", self.url(space_url, name))
        if r.status_code == 404:
            return None, None
        if r.status_code != 200:
            raise _failure(r.status_code, "Lesen")
        return r.content.decode("utf-8"), self._etag(r)

    def write(self, space_url: str, name: str, text: str, etag: str | None, *, create: bool) -> str | None:
        """Schreibt nur, wenn die Datei noch auf dem Stand [etag] ist (bzw. bei [create] noch fehlt)."""
        headers = {"Content-Type": "text/markdown; charset=utf-8"}
        if create:
            headers["If-None-Match"] = "*"
        elif etag:
            headers["If-Match"] = etag
        segments = split_path(name)
        r = self._send("PUT", self.url(space_url, segments), content=text.encode("utf-8"), headers=headers)
        if create and len(segments) > 1 and r.status_code in (404, 409):
            # den Ordner gibt es noch nicht
            self.make_folders(space_url, segments[:-1])
            r = self._send("PUT", self.url(space_url, segments), content=text.encode("utf-8"), headers=headers)
        if r.status_code in (200, 201, 204):
            return self._etag(r)
        if r.status_code == 412:
            raise Conflict("Die Datei wurde gerade von jemand anderem geändert.")
        if r.status_code == 423:
            raise OpenCloudError("Die Datei ist in OpenCloud gerade gesperrt.")
        raise _failure(r.status_code, "Speichern")

    def upload(self, space_url: str, folder: str, file_name: str, data: bytes, content_type: str) -> str:
        """Lädt hoch, ohne je zu überschreiben (bei gleichem Namen „-2“, „-3“ …). Liefert den Pfad im Space."""
        segments = split_path(folder)
        stem, dot, ext = file_name.rpartition(".")
        if not dot or not stem:
            stem, ext = file_name, ""
        suffix = f".{ext}" if ext else ""
        name, created = file_name, False
        for n in range(2, 51):
            target = segments + [name]
            code = self._put_new(space_url, target, data, content_type)
            if code in (404, 409) and not created:
                self.make_folders(space_url, segments)
                created = True
                code = self._put_new(space_url, target, data, content_type)
            if code in (200, 201, 204):
                return "/".join(target)
            if code == 412:
                name = f"{stem}-{n}{suffix}"
                continue
            raise _failure(code, "Hochladen")
        raise OpenCloudError("Hochladen fehlgeschlagen: zu viele Dateien mit diesem Namen.")

    def make_folders(self, space_url: str, segments: list[str]) -> None:
        for depth in range(1, len(segments) + 1):
            r = self._send("MKCOL", self.url(space_url, segments[:depth]))
            if r.status_code not in (201, 405):  # 405: gibt es schon
                raise _failure(r.status_code, "Ordner anlegen")

    def list_files(self, space_url: str, folder: str) -> list[str]:
        """Namen der Dateien direkt in [folder] (ohne Unterordner); leer, wenn es den Ordner nicht gibt."""
        url = self.url(space_url, folder)
        r = self._send("PROPFIND", url, headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8"},
                       content=b'<?xml version="1.0"?><d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/></d:prop></d:propfind>')
        if r.status_code == 404:
            return []
        if r.status_code not in (200, 207):
            raise _failure(r.status_code, "Ordner lesen")
        try:
            root = ElementTree.fromstring(r.content)
        except ElementTree.ParseError as e:
            raise OpenCloudError("Ordner lesen fehlgeschlagen: unerwartete Antwort von OpenCloud.") from e
        here = unquote(urlsplit(url).path).rstrip("/")
        names = []
        for entry in root.iter("{DAV:}response"):
            if entry.find(".//{DAV:}collection") is not None:
                continue
            path = unquote(urlsplit((entry.findtext("{DAV:}href") or "").strip()).path).rstrip("/")
            name = path.rsplit("/", 1)[-1]
            if name and path != here:
                names.append(name)
        return sorted(names)

    def exists(self, space_url: str, path: str) -> bool:
        r = self._send("PROPFIND", self.url(space_url, path), headers={"Depth": "0"})
        if r.status_code in (200, 207):
            return True
        if r.status_code == 404:
            return False
        raise _failure(r.status_code, "Prüfen")

    def delete(self, space_url: str, path: str) -> None:
        r = self._send("DELETE", self.url(space_url, path))
        if r.status_code not in (200, 204, 404):
            raise _failure(r.status_code, "Löschen")

    def check(self, space_url: str) -> None:
        r = self._send("PROPFIND", space_url, headers={"Depth": "0"})
        if r.status_code not in (200, 207):
            raise _failure(r.status_code, "Verbindung")

    # ------------------------------------------------------------

    def _put_new(self, space_url: str, segments: list[str], data: bytes, content_type: str) -> int:
        r = self._send("PUT", self.url(space_url, segments), content=data,
                       headers={"Content-Type": content_type, "If-None-Match": "*"})
        return r.status_code

    @staticmethod
    def _etag(r: httpx.Response) -> str | None:
        return r.headers.get("ETag") or r.headers.get("OC-ETag") or None

    def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            return self.http.request(method, url, **kwargs)
        except httpx.ConnectError as e:
            raise OpenCloudError(f"OpenCloud nicht erreichbar ({e}).") from e
        except httpx.TimeoutException as e:
            raise OpenCloudError("OpenCloud antwortet nicht (Zeitüberschreitung).") from e
        except httpx.HTTPError as e:
            raise OpenCloudError(f"Verbindung zu OpenCloud fehlgeschlagen ({e}).") from e
