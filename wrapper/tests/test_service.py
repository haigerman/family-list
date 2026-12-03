import base64
from datetime import datetime

import httpx
import pytest

from familylist_wrapper.inputs import AttachmentInput, fetch, to_file, _public
from familylist_wrapper.notes import parse_notes, write_notes, Note
from familylist_wrapper.opencloud import OpenCloud, OpenCloudError
from familylist_wrapper.service import NotesService

from .fake_opencloud import SPACE, FakeOpenCloud

FAMILY = "# Familie\n\n- David (#E8C77A) <!-- id:m1 -->\n- Anna Maria (#FF8A65) <!-- id:m2 -->\n"


@pytest.fixture
def cloud():
    fake = FakeOpenCloud()
    fake.put_file("Familie.md", FAMILY.encode())
    return fake


def service(fake, owner="David"):
    client = OpenCloud("cloud.test", "david", "geheim", transport=httpx.MockTransport(fake.handler))
    return NotesService(client, SPACE, owner, now=lambda: datetime(2026, 12, 1, 10, 15, 42))


def test_finds_space_by_name(cloud):
    client = OpenCloud("https://cloud.test", "david", "geheim", transport=httpx.MockTransport(cloud.handler))
    assert client.find_space("familie").webdav_url == SPACE
    with pytest.raises(OpenCloudError, match="Verfügbar: Familie"):
        client.find_space("Haus")


def test_wrong_token_is_explained(cloud):
    client = OpenCloud("cloud.test", "david", "falsch", transport=httpx.MockTransport(cloud.handler))
    with pytest.raises(OpenCloudError, match="App-Token"):
        client.list_spaces()


def test_create_note_with_generated_pdf_and_photo(cloud):
    s = service(cloud)
    photo = base64.b64encode(b"\xff\xd8\xff fake jpeg").decode()
    files = [
        to_file(AttachmentInput(filename="Pro & Kontra Switch", pdf_markdown="## Pro\n- zusammen spielen\n\n## Kontra\n- Kosten")),
        to_file(AttachmentInput(filename="Foto.JPG", content_base64=photo)),
    ]
    note = s.create("Nintendo Switch?", "Kurz: eher ja.", None, files)

    assert note.by == "David" and note.created == datetime(2026, 12, 1, 10, 15)
    assert [a.name for a in note.attachments] == ["Pro-Kontra-Switch.pdf", "Foto.jpg"]
    # sprechender Ordner: Datum und Titel
    assert cloud.files["Anhänge/2026-12-01 Nintendo Switch/Pro-Kontra-Switch.pdf"].startswith(b"%PDF")
    assert cloud.files["Anhänge/2026-12-01 Nintendo Switch/Foto.jpg"] == b"\xff\xd8\xff fake jpeg"
    # so liest die App die Datei; im Link sind die Leerzeichen kodiert
    assert parse_notes(cloud.text("Notizen.md")) == [note]
    assert "📎 [Pro-Kontra-Switch.pdf](Anhänge/2026-12-01%20Nintendo%20Switch/Pro-Kontra-Switch.pdf)" in cloud.text("Notizen.md")


def test_keeps_notes_written_meanwhile_by_the_app(cloud):
    s = service(cloud)
    app_note = Note("appnote1", "Aus der App", "x", "Anna Maria", datetime(2026, 11, 30, 9, 0))
    cloud.put_file("Notizen.md", write_notes([app_note]).encode())
    # genau beim Speichern legt die App noch eine Notiz an
    other = Note("appnote2", "Noch eine", "", "David", datetime(2026, 12, 1, 10, 0))
    cloud.before_put = lambda: cloud.put_file("Notizen.md", write_notes([app_note, other]).encode())
    created = s.create("Vom Chat", "", None, [])
    assert [n.id for n in parse_notes(cloud.text("Notizen.md"))] == ["appnote1", "appnote2", created.id]
    assert created.title == "Vom Chat"


def test_person_must_be_family(cloud):
    s = service(cloud)
    assert s.create("Für Anna", "", "anna maria", []).by == "Anna Maria"
    with pytest.raises(OpenCloudError, match="Möglich: David, Anna Maria"):
        s.create("x", "", "Oma", [])
    with pytest.raises(OpenCloudError, match="NOTE_OWNER"):
        service(cloud, owner="").create("x", "", None, [])


def test_lists_only_own_notes_newest_first(cloud):
    s = service(cloud)
    cloud.put_file("Notizen.md", write_notes([
        Note("a", "Alt", by="David", created=datetime(2026, 1, 1, 8, 0)),
        Note("b", "Annas", by="Anna Maria", created=datetime(2026, 6, 1, 8, 0)),
        Note("c", "Neu", by="David", created=datetime(2026, 11, 1, 8, 0)),
    ]).encode())
    assert [n.id for n in s.notes_of(None)] == ["c", "a"]
    assert [n.id for n in s.notes_of("Anna Maria")] == ["b"]
    with pytest.raises(OpenCloudError, match="Keine Notiz"):
        s.find("b", None)


def test_append_and_delete(cloud):
    s = service(cloud)
    note = s.create("Einkauf Baumarkt", "Schrauben", None, [])
    pdf = to_file(AttachmentInput(filename="Liste.pdf", pdf_markdown="- Dübel"))
    again = to_file(AttachmentInput(filename="Liste.pdf", pdf_markdown="- Leim"))
    note = s.append(note.id, "Dübel 6 mm", None, [pdf])
    note = s.append(note.id, "", None, [again])
    assert note.text == "Schrauben\n\nDübel 6 mm"
    # gleicher Name: nie überschreiben; beide im selben sprechenden Ordner
    assert [a.path for a in note.attachments] == [
        "Anhänge/2026-12-01%20Einkauf%20Baumarkt/Liste.pdf", "Anhänge/2026-12-01%20Einkauf%20Baumarkt/Liste-2.pdf"]

    s.delete(note.id, None)
    assert parse_notes(cloud.text("Notizen.md")) == []
    assert not any(k.startswith("Anhänge/") for k in cloud.files)
    assert "Anhänge/2026-12-01 Einkauf Baumarkt" not in cloud.folders


def test_folder_names_are_unique_and_readable(cloud):
    s = service(cloud)
    f = lambda: [to_file(AttachmentInput(filename="a.txt", content_base64=base64.b64encode(b"x").decode()))]
    first = s.create("Urlaub: Packliste / Kinder?", "", None, f())
    second = s.create("Urlaub: Packliste / Kinder?", "", None, f())
    assert first.attachments[0].path == "Anhänge/2026-12-01%20Urlaub%20Packliste%20Kinder/a.txt"
    assert second.attachments[0].path == "Anhänge/2026-12-01%20Urlaub%20Packliste%20Kinder%20%282%29/a.txt"
    assert "Anhänge/2026-12-01 Urlaub Packliste Kinder (2)/a.txt" in cloud.files
    # ein Ordner, den zwei Notizen teilen (von Hand verlinkt), bleibt beim Löschen der einen stehen
    shared = s.append(second.id, "", None, [])
    cloud.put_file("Notizen.md", cloud.text("Notizen.md").replace(
        "Kinder%20%282%29/a.txt", "Kinder/a.txt").encode())
    s.delete(second.id, None)
    assert "Anhänge/2026-12-01 Urlaub Packliste Kinder/a.txt" in cloud.files
    assert shared.id == second.id


def test_notes_without_attachments_create_no_folder(cloud):
    service(cloud).create("Nur Text", "x", None, [])
    assert not cloud.folders


def test_failed_note_write_removes_uploaded_files(cloud):
    s = service(cloud)
    cloud.put_file("Notizen.md", b"# Notizen\n")
    # Notizen.md lässt sich nie schreiben: Anhänge dürfen nicht verwaist liegen bleiben
    original = cloud.handler

    def broken(request):
        if request.method == "PUT" and request.url.path.endswith("Notizen.md"):
            return httpx.Response(403)
        return original(request)

    cloud.handler = broken
    s.cloud.http._transport = httpx.MockTransport(broken)
    with pytest.raises(OpenCloudError, match="Kein Zugriff"):
        s.create("x", "", None, [to_file(AttachmentInput(filename="a.txt", content_base64=base64.b64encode(b"hi").decode()))])
    assert not any(k.startswith("Anhänge/") for k in cloud.files)


def test_attachment_needs_exactly_one_source():
    with pytest.raises(OpenCloudError, match="genau eine Quelle"):
        to_file(AttachmentInput(filename="x.pdf"))
    with pytest.raises(OpenCloudError, match="genau eine Quelle"):
        to_file(AttachmentInput(filename="x.pdf", url="https://a", content_base64="aGk="))


def test_url_download_with_redirect_and_size_limit():
    def handler(request):
        if request.url.path == "/start":
            return httpx.Response(302, headers={"Location": "/bild.jpg"})
        return httpx.Response(200, content=b"jpeg", headers={"Content-Type": "image/jpeg"})

    seen = []
    client = httpx.Client(transport=httpx.MockTransport(handler))
    data, ctype, name = fetch("https://example.org/start", client=client, check_host=seen.append)
    assert (data, ctype, name) == (b"jpeg", "image/jpeg", "bild.jpg")
    assert seen == ["example.org", "example.org"]  # jede Station wird geprüft


def test_private_addresses_are_blocked():
    for host in ("127.0.0.1", "localhost", "10.0.0.5", "169.254.169.254"):
        with pytest.raises(OpenCloudError, match="keine öffentliche Adresse"):
            _public(host)
    with pytest.raises(OpenCloudError, match="Nur http"):
        fetch("file:///etc/passwd", check_host=lambda h: None)
