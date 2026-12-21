"""Ein OpenCloud-Space im Speicher: Graph-Abfrage, GET/PUT mit ETag, PROPFIND, MKCOL, DELETE."""

from __future__ import annotations

from urllib.parse import quote, unquote

import httpx

SPACE = "https://cloud.test/dav/spaces/fam%241"
AUTH = httpx.BasicAuth("david", "geheim")._auth_header


class FakeOpenCloud:
    def __init__(self) -> None:
        self.files: dict[str, bytes] = {}
        self.folders: set[str] = set()
        self.versions: dict[str, int] = {}
        self.log: list[str] = []
        self.before_put = None  # einmal kurz vor dem nächsten PUT: jemand anderes kommt dazwischen

    def put_file(self, path: str, data: bytes) -> None:
        self.files[path] = data
        self.versions[path] = self.versions.get(path, 0) + 1

    def etag(self, path: str) -> str:
        return f'"v{self.versions[path]}"'

    def text(self, path: str) -> str:
        return self.files[path].decode("utf-8")

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.log.append(f"{request.method} {unquote(request.url.path)}")
        if request.headers.get("Authorization") != AUTH:
            return httpx.Response(401)
        if request.url.path == "/graph/v1.0/me/drives":
            return httpx.Response(200, json={"value": [
                {"id": "p", "name": "David", "driveType": "personal", "root": {"webDavUrl": "https://cloud.test/dav/spaces/p"}},
                {"id": "f", "name": "Familie", "driveType": "project", "root": {"webDavUrl": SPACE + "/"}},
                {"id": "x", "name": "Alt", "driveType": "project", "root": {"webDavUrl": "https://cloud.test/dav/spaces/x", "deleted": {}}},
            ]})
        if not url.startswith(SPACE):
            return httpx.Response(404)
        rel = unquote(url[len(SPACE):].lstrip("/"))
        parent = rel.rpartition("/")[0]
        m = request.method
        if m == "PROPFIND" and request.headers.get("Depth") == "1" and rel in self.folders:
            children = [p for p in sorted([*self.files, *self.folders]) if p.rpartition("/")[0] == rel and p != rel]
            base = unquote(httpx.URL(SPACE).path)
            entries = "".join(
                f"<d:response><d:href>{quote(f'{base}/{p}')}{'/' if p in self.folders else ''}</d:href><d:propstat><d:prop><d:resourcetype>"
                f"{'<d:collection/>' if p in self.folders else ''}</d:resourcetype></d:prop></d:propstat></d:response>"
                for p in [rel, *children])
            return httpx.Response(207, text=f'<?xml version="1.0"?><d:multistatus xmlns:d="DAV:">{entries}</d:multistatus>')
        if m == "PROPFIND":
            return httpx.Response(207 if rel == "" or rel in self.folders or rel in self.files else 404)
        if m == "GET":
            if rel not in self.files:
                return httpx.Response(404)
            return httpx.Response(200, content=self.files[rel], headers={"ETag": self.etag(rel)})
        if m == "MKCOL":
            if rel in self.folders:
                return httpx.Response(405)
            if parent and parent not in self.folders:
                return httpx.Response(409)
            self.folders.add(rel)
            return httpx.Response(201)
        if m == "PUT":
            if self.before_put:
                hook, self.before_put = self.before_put, None
                hook()
            if parent and parent not in self.folders:
                return httpx.Response(409)
            if request.headers.get("If-None-Match") == "*" and rel in self.files:
                return httpx.Response(412)
            if_match = request.headers.get("If-Match")
            if if_match and (rel not in self.files or if_match != self.etag(rel)):
                return httpx.Response(412)
            created = rel not in self.files
            self.put_file(rel, request.content)
            return httpx.Response(201 if created else 204, headers={"ETag": self.etag(rel)})
        if m == "DELETE":
            gone = [k for k in self.files if k == rel or k.startswith(rel + "/")]
            gone_dirs = [k for k in self.folders if k == rel or k.startswith(rel + "/")]
            for k in gone:
                del self.files[k]
            self.folders -= set(gone_dirs)
            return httpx.Response(204 if gone or gone_dirs else 404)
        return httpx.Response(400)
