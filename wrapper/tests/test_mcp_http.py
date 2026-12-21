"""Der ganze Weg wie aus claude.ai: HTTP-Anfrage an den geheimen Pfad → MCP-Werkzeug → OpenCloud."""

import json
from datetime import datetime

import httpx
import pytest
from starlette.testclient import TestClient

from familylist_wrapper.notes import parse_notes
from familylist_wrapper.opencloud import OpenCloud
from familylist_wrapper.server import Config, build_app
from familylist_wrapper.service import NotesService

from .fake_opencloud import SPACE, FakeOpenCloud

SECRET = "s3cr3t-" + "x" * 30
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def setup():
    fake = FakeOpenCloud()
    fake.put_file("Familie.md", "- David (#E8C77A) <!-- id:m1 -->\n".encode())
    client = OpenCloud("cloud.test", "david", "geheim", transport=httpx.MockTransport(fake.handler))
    service = NotesService(client, SPACE, "David", now=lambda: datetime(2026, 12, 1, 9, 30))
    config = Config("cloud.test", "david", "geheim", "Familie", "", "David", SECRET)
    with TestClient(build_app(config, lambda: service), base_url="https://backup.example") as http:
        yield http, fake


def rpc(http, method, params=None, id=1, path=f"/{SECRET}/mcp"):
    body = {"jsonrpc": "2.0", "id": id, "method": method}
    if params is not None:
        body["params"] = params
    r = http.post(path, headers=HEADERS, content=json.dumps(body))
    return r


def init(http):
    r = rpc(http, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_wrong_path_is_not_found(setup):
    http, _ = setup
    assert rpc(http, "initialize", {}, path="/falsch/mcp").status_code == 404
    assert rpc(http, "initialize", {}, path="/mcp").status_code == 404
    assert http.get("/health").text.startswith("ok")


def test_auth_discovery_finds_no_login(setup):
    """Claude prüft beim Einrichten, ob eine Anmeldung nötig ist – überall darf nur 404/405 kommen."""
    http, _ = setup
    r = http.get(f"/{SECRET}/mcp", headers={"Accept": "text/event-stream"})
    assert r.status_code == 405
    for path in ("/.well-known/oauth-protected-resource", f"/.well-known/oauth-protected-resource/{SECRET}/mcp",
                 "/.well-known/oauth-authorization-server", f"/{SECRET}/.well-known/oauth-protected-resource"):
        assert http.get(path).status_code == 404, path
    # ohne Anmeldung direkt nutzbar
    assert "WWW-Authenticate" not in rpc(http, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}).headers


def test_tools_are_listed_with_instructions(setup):
    http, _ = setup
    info = init(http)
    assert "Family List" in info["instructions"]
    tools = {t["name"]: t for t in rpc(http, "tools/list", {}, id=2).json()["result"]["tools"]}
    assert set(tools) == {"create_note", "append_to_note", "list_notes", "read_note", "delete_note", "list_family",
                          "create_task", "list_tasks", "complete_task", "add_birthday", "list_birthdays",
                          "attachment_upload_link",
                          "update_note", "update_task", "delete_task", "update_birthday", "delete_birthday",
                          "list_shopping_items", "add_shopping_items", "update_shopping_item", "delete_shopping_items",
                          "list_events", "create_event", "update_event", "delete_event"}
    # Claude sieht an den Hinweisen, was nur liest, was ergänzt und was überschreibt oder löscht
    for name, tool in tools.items():
        hints = tool["annotations"]
        if name.startswith(("list_", "read_")):
            assert hints["readOnlyHint"] is True, name
        elif name.startswith(("update_", "delete_")):
            assert hints["destructiveHint"] is True, name
        else:
            assert hints["destructiveHint"] is False, name
    props = tools["create_note"]["inputSchema"]["properties"]
    assert {"title", "text", "person", "attachments"} <= set(props)
    assert tools["delete_note"]["annotations"]["destructiveHint"] is True


def test_create_note_with_pdf_over_http(setup):
    http, fake = setup
    init(http)
    r = rpc(http, "tools/call", {"name": "create_note", "arguments": {
        "title": "Pro und Kontra Nintendo Switch",
        "text": "Zusammenfassung: eher dafür.",
        "attachments": [{"filename": "Pro-Kontra-Switch.pdf", "pdf_title": "Nintendo Switch – Pro und Kontra",
                         "pdf_markdown": "## Pro\n- Gemeinsam spielen\n\n## Kontra\n- Bildschirmzeit"}],
    }}, id=3).json()["result"]
    assert not r.get("isError"), r
    assert "Notiz angelegt" in r["content"][0]["text"]
    note = parse_notes(fake.text("Notizen.md"))[0]
    assert note.title == "Pro und Kontra Nintendo Switch" and note.by == "David"
    assert note.attachments[0].path == "Anhänge/2026-12-01%20Pro%20und%20Kontra%20Nintendo%20Switch/Pro-Kontra-Switch.pdf"
    assert fake.files["Anhänge/2026-12-01 Pro und Kontra Nintendo Switch/Pro-Kontra-Switch.pdf"].startswith(b"%PDF")

    listed = rpc(http, "tools/call", {"name": "list_notes", "arguments": {}}, id=4).json()["result"]["content"][0]["text"]
    assert note.id in listed and "Pro-Kontra-Switch.pdf" in listed


def test_errors_reach_claude_as_text(setup):
    http, _ = setup
    init(http)
    r = rpc(http, "tools/call", {"name": "create_note", "arguments": {"title": "x", "person": "Oma"}}, id=5).json()["result"]
    assert r["isError"] is True
    assert "Familienliste" in r["content"][0]["text"]


def test_tasks_over_http(setup):
    http, fake = setup
    fake.put_file("Familie.md", "- David (#E8C77A) <!-- id:m1 -->\n- Anna Maria (#FF8A65) <!-- id:m2 -->\n".encode())
    init(http)
    call = lambda name, args, id: rpc(http, "tools/call", {"name": name, "arguments": args}, id=id).json()["result"]

    r = call("create_task", {"title": "Müll rausbringen", "assignees": ["anna maria", "David"], "due": "2026-12-02 18:00",
                             "note": "Gelbe Tonne"}, 10)
    assert not r.get("isError"), r
    from familylist_wrapper.tasks import parse_tasks
    task = parse_tasks(fake.text("Tasks.md"))[0]
    assert (task.title, task.assignees, task.by, task.note) == ("Müll rausbringen", ("Anna Maria", "David"), "David", "Gelbe Tonne")
    assert "@Anna_Maria @David ⏰ 2026-12-02 18:00" in fake.text("Tasks.md")

    # zu knapp für andere (jetzt ist 01.12., 09:30) und in der Vergangenheit
    assert call("create_task", {"title": "x", "assignees": ["Anna Maria"], "due": "2026-12-01 09:35"}, 11)["isError"]
    assert "Vergangenheit" in call("create_task", {"title": "x", "due": "2026-11-30 09:00"}, 12)["content"][0]["text"]
    # für sich selbst reichen ein paar Minuten
    assert not call("create_task", {"title": "Tee", "assignees": ["David"], "due": "2026-12-01 09:33"}, 13).get("isError")
    assert "steht nicht in der Familienliste" in call("create_task", {"title": "x", "assignees": ["Oma"]}, 14)["content"][0]["text"]

    listed = call("list_tasks", {"assignee": "Anna Maria"}, 15)["content"][0]["text"]
    assert "Müll rausbringen" in listed and "Tee" not in listed
    assert "Erledigt" in call("complete_task", {"task_id": task.id}, 16)["content"][0]["text"]
    assert parse_tasks(fake.text("Tasks.md"))[0].done
    assert "Müll" not in call("list_tasks", {}, 17)["content"][0]["text"]


def test_birthdays_over_http(setup):
    http, fake = setup
    init(http)
    call = lambda name, args, id: rpc(http, "tools/call", {"name": name, "arguments": args}, id=id).json()["result"]
    from familylist_wrapper.birthdays import parse_birthdays

    r = call("add_birthday", {"name": "Oma Erna", "day": 14, "month": 3, "year": 1948}, 20)
    assert not r.get("isError"), r
    assert "nächster Geburtstag 14.03.2027, wird 79" in r["content"][0]["text"]
    assert not call("add_birthday", {"name": "Mia", "day": 2, "month": 12}, 21).get("isError")
    # „heute“ ist im Test der 01.12.2026
    assert "steht schon im Kalender" in call("add_birthday", {"name": "oma erna", "day": 1, "month": 1}, 22)["content"][0]["text"]
    assert "gibt es nicht" in call("add_birthday", {"name": "X", "day": 29, "month": 2, "year": 2001}, 23)["content"][0]["text"]
    assert "Zukunft" in call("add_birthday", {"name": "Baby", "day": 24, "month": 12, "year": 2026}, 24)["content"][0]["text"]

    items = parse_birthdays(fake.text("Geburtstage.md"))
    assert [(b.name, b.day, b.month, b.year, b.by) for b in items] == [("Oma Erna", 14, 3, 1948, "David"), ("Mia", 2, 12, None, "David")]
    listed = call("list_birthdays", {}, 25)["content"][0]["text"].splitlines()
    assert listed[0] == f"02.12.2026 (Mi) – Mia – morgen [{items[1].id}]"
    assert listed[1].startswith("14.03.2027 (So) – Oma Erna, wird 79")


def test_everything_can_be_changed_over_http(setup):
    http, fake = setup
    init(http)

    def call(name, /, **args):
        r = rpc(http, "tools/call", {"name": name, "arguments": args}, id=40).json()["result"]
        return r["content"][0]["text"], bool(r.get("isError"))

    new_id = lambda text: text.rsplit("[", 1)[1].split("]", 1)[0]

    task = new_id(call("create_task", title="Müll", due="2026-12-02 18:00", note="Gelb")[0])
    assert call("update_task", task_id=task, title="Papier") == (f"Task geändert:\n[{task}] Papier — für alle — ⏰ 02.12.2026 18:00\n  Gelb", False)
    # leerer Text nimmt die Erinnerung weg, eine leere Liste die Zuordnung
    assert call("update_task", task_id=task, due="", assignees=["David"], note="")[0] == f"Task geändert:\n[{task}] Papier — für David"
    assert call("update_task", task_id=task, assignees=[])[0].endswith("Papier — für alle")
    assert call("update_task", task_id=task)[1] and call("update_task", task_id="x", title="y")[1]
    assert call("delete_task", task_id=task) == ("Task gelöscht: Papier", False)

    birthday = new_id(call("add_birthday", name="Oma Erna", day=14, month=3, year=1948)[0])
    assert call("update_birthday", birthday_id=birthday, day=15)[0].startswith("Geändert: Oma Erna, 15.03.1948 – nächster Geburtstag 15.03.2027, wird 79")
    assert call("update_birthday", birthday_id=birthday, year=0)[0].startswith("Geändert: Oma Erna, 15.03. – nächster Geburtstag 15.03.2027.")
    assert call("delete_birthday", birthday_id=birthday) == ("Geburtstag gelöscht: Oma Erna", False)

    note = new_id(call("create_note", title="Baumarkt", text="Schrauben")[0])
    assert call("update_note", note_id=note, text="Dübel\n\nLeim")[0].endswith("(für David)\nDübel\n\nLeim")

    assert call("list_shopping_items")[0] == "Die Einkaufsliste ist leer."
    text = call("add_shopping_items", items=["Milch", "Eier"])[0]
    eggs = new_id(text)
    assert call("add_shopping_items", items=["eier"])[0] == "Stand schon drauf: Eier"
    assert call("update_shopping_item", item_id=eggs, done=True)[0] == f"Geändert: [{eggs}] ✓ Eier (von David)"
    assert "Eier" not in call("list_shopping_items")[0] and "✓ Eier" in call("list_shopping_items", include_done=True)[0]
    assert call("delete_shopping_items", item_ids=[eggs])[0] == "Gelöscht: Eier"


def test_calendar_over_http(setup):
    http, fake = setup
    init(http)

    def call(name, /, **args):
        r = rpc(http, "tools/call", {"name": name, "arguments": args}, id=50).json()["result"]
        return r["content"][0]["text"], bool(r.get("isError"))

    assert call("list_events") == ("Keine Termine vom 01.12.2026 bis 31.12.2026.", False)
    text, error = call("create_event", title="Zahnarzt", start="2026-12-28 10:30", persons=["David"], reminders=["1h", "1d 18:00"],
                       location="Dr. Maier", note="Karte mitnehmen")
    assert not error, text
    event = text.split("[", 1)[1].split("]", 1)[0]
    line = f"[{event}] Mo 28.12.2026, 10:30–11:30 — Zahnarzt — für David — 📍 Dr. Maier — 🔔 1 Std. vorher, am Vortag um 18:00\n  Karte mitnehmen"
    assert text == "Termin angelegt:\n" + line
    assert f"- 2026-12-28 10:30–11:30 Zahnarzt @David 🔔 1h 🔔 1d 18:00 📍 Dr. Maier <!-- id:{event} von:David -->\n  Karte mitnehmen\n" in fake.text("Kalender/2026.md")
    assert call("list_events", query="zahnarzt")[0] == line

    text, _ = call("update_event", event_id=event, start="2027-01-04", reminders=[], location="", persons=["Familie"])
    assert text == f"Termin geändert:\n[{event}] Mo 04.01.2027, 10:30–11:30 — Zahnarzt — für die ganze Familie\n  Karte mitnehmen"
    assert call("list_events", start="2027-01-01", end="2027-01-31")[0].startswith(f"[{event}]")
    assert "Fr 18.12.2026, 21:00 – Sa 19.12.2026, 06:35 — Nachtdienst — für David" in call("create_event", start="2026-12-18", shift="Nacht")[0]
    assert "So 27.12.2026 – Mi 30.12.2026, ganztägig — Ski — für alle" in call("create_event", title="Ski", start="2026-12-27", end="2026-12-30")[0]

    for name, args in [("create_event", {"title": "x", "start": ""}), ("create_event", {"title": "x", "start": "bald"}),
                       ("update_event", {"event_id": event}), ("update_event", {"event_id": "x", "title": "y"}), ("list_events", {"start": "10:00"})]:
        assert call(name, **args)[1], (name, args)
    assert call("delete_event", event_id=event)[0].startswith("Termin gelöscht:")
    assert call("delete_event", event_id=event)[1]


def test_upload_link_brings_large_files_to_a_note(setup):
    http, fake = setup
    init(http)
    call = lambda name, args, id: rpc(http, "tools/call", {"name": name, "arguments": args}, id=id).json()["result"]
    from familylist_wrapper.notes import parse_notes

    created = call("create_note", {"title": "Urlaubsfotos"}, 30)["content"][0]["text"]
    note_id = created.split("[", 1)[1].split("]", 1)[0]
    text = call("attachment_upload_link", {"note_id": note_id}, 31)["content"][0]["text"]
    url = text.splitlines()[-1]
    assert url.startswith("https://backup.winterkind.me/family-list/upload/")
    path = "/" + url.split("/family-list/", 1)[1]

    page = http.get(path)
    assert page.status_code == 200 and "Urlaubsfotos" in page.text
    assert page.headers["referrer-policy"] == "no-referrer"

    big = b"\xff\xd8" + b"x" * (3 * 1024 * 1024)  # 3 MB – viel zu groß für einen Werkzeug-Aufruf
    r = http.put(path + "/Strand%20am%20Abend.JPG", content=big, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Strand-am-Abend.jpg"
    note = parse_notes(fake.text("Notizen.md"))[0]
    assert [a.name for a in note.attachments] == ["Strand-am-Abend.jpg"]
    assert fake.files["Anhänge/2026-12-01 Urlaubsfotos/Strand-am-Abend.jpg"] == big

    # falscher oder abgelaufener Link, zu große Datei
    assert http.get("/upload/falsch").status_code == 404
    assert http.put("/upload/falsch/a.jpg", content=b"x").status_code == 404
    from familylist_wrapper import upload
    old = upload.MAX_UPLOAD
    upload.MAX_UPLOAD = 10
    try:
        assert http.put(path + "/b.jpg", content=b"x" * 11).status_code == 413
    finally:
        upload.MAX_UPLOAD = old


def test_upload_links_expire():
    from familylist_wrapper.upload import UploadGrants, VALID_SECONDS
    now = [1000.0]
    g = UploadGrants(clock=lambda: now[0])
    token = g.create("n1", None, "x")
    assert g.get(token).note_id == "n1"
    now[0] += VALID_SECONDS + 1
    assert g.get(token) is None
