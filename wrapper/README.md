# Family List Wrapper

Ein kleiner Server, über den **Claude** die Einträge der Family List und die Termine von
[Ultra Calendar](https://github.com/haigerman/ultra-calendar) lesen, anlegen, ändern und löschen kann –
direkt aus einem Chat in claude.ai oder der Claude-App. Er spricht das *Model Context Protocol* (MCP) und
wird in Claude als **eigener Connector** eingebunden. Die Notizen landen in `Notizen.md` im
OpenCloud-Space, Anhänge in einem Ordner mit Datum und Titel der Notiz, z. B.
`Anhänge/2026-12-01 Pro und Kontra Nintendo Switch/` – und erscheinen in der App unter
**Notizen**, bei der Person, der die Notiz gehört.

Beispiele im Chat:

- „Leg mir eine Notiz an: Reifenwechsel bis Ende Oktober, Termin bei Autohaus Maier.“
- „Erstelle mir eine Pro- und Kontra-Liste zur Anschaffung einer Nintendo Switch als PDF, leg sie
  in der OpenCloud ab und mach mir eine Notiz dazu.“ – Claude schreibt den Inhalt, der Wrapper
  setzt daraus ein sauberes A4-PDF und hängt es an die Notiz.
- „Häng dieses Foto an meine Notiz ‚Baumarkt‘.“
- „Erinner Anna und mich morgen um 18 Uhr: Müll rausbringen.“ – legt einen **Task** an, mit
  Erinnerung für die beiden.
- „Welche Tasks sind für mich noch offen?“
- „Trag ein: Oma Erna hat am 14. März Geburtstag, Jahrgang 1948.“ – landet im **Geburtstagskalender**.
- „Wer hat als Nächstes Geburtstag?“
- „Was steht in meinen Notizen zum Thema Urlaub?“
- „Verschieb den Task ‚Müll rausbringen‘ auf Freitag und gib ihn Anna.“
- „Setz 2 l Milch und Eier auf die Einkaufsliste.“
- „Trag mir am 28. um 10:30 Zahnarzt ein, Erinnerung eine Stunde vorher.“ – landet in **Ultra Calendar**.
- „Tausch meinen Frühdienst am 18. gegen Spät.“

## Werkzeuge

| Werkzeug | Zweck |
|---|---|
| `create_note` | Notiz anlegen – Titel, Text (Markdown), optional Anhänge und Person |
| `append_to_note` | Text und/oder Anhänge an eine vorhandene Notiz anhängen |
| `attachment_upload_link` | Link, über den man Dateien im Browser direkt an eine Notiz hängt |
| `list_notes` | Notizen einer Person auflisten (neueste zuerst) |
| `read_note` | Eine Notiz vollständig lesen |
| `update_note` | Titel oder Text ersetzen, einzelne Anhänge entfernen |
| `delete_note` | Notiz samt Anhängen löschen (nur auf ausdrücklichen Wunsch) |
| `create_task` | Task anlegen – Titel, optional für wen (Namen aus der Familie), Erinnerungszeit und Notiz |
| `list_tasks` | Offene Tasks auflisten (auf Wunsch nur für eine Person, auch erledigte) |
| `complete_task` | Task als erledigt markieren |
| `update_task` | Task ändern – Titel, für wen, Erinnerungszeit, Notiz, erledigt oder wieder offen |
| `delete_task` | Task löschen |
| `add_birthday` | Geburtstag eintragen – Name, Tag, Monat, optional Jahr |
| `list_birthdays` | Die nächsten Geburtstage mit Wochentag und Alter |
| `update_birthday`, `delete_birthday` | Geburtstag ändern (Name, Tag, Monat, Jahr) oder löschen |
| `list_shopping_items` | Einkaufsliste anzeigen (auf Wunsch auch Erledigtes) |
| `add_shopping_items` | Einträge auf die Einkaufsliste setzen – was schon offen draufsteht, kommt nicht doppelt dazu |
| `update_shopping_item`, `delete_shopping_items` | Eintrag ändern oder abhaken, Einträge löschen |
| `list_events` | Termine eines Zeitraums auflisten (Standard: die nächsten 30 Tage), auch nach Person oder Stichwort |
| `create_event` | Termin anlegen – Titel, Beginn, Ende, für wen, Erinnerungen, Ort, Notiz oder Dienst-Vorlage |
| `update_event`, `delete_event` | Termin ändern (auch verschieben) oder löschen |
| `list_family` | Namen aus `Familie.md` – gültige Werte für „Person“ und Zuordnungen |

Beim Ändern gilt überall: Nur was angegeben ist, ändert sich, der Rest bleibt. Geändert wird immer auf dem
neuesten Stand der Datei – was jemand gleichzeitig in der App macht, geht nicht verloren.

Ein Anhang hat genau eine Quelle:

- `pdf_markdown` – Markdown, aus dem der Server ein PDF macht (Überschriften, Listen, Tabellen,
  fett/kursiv, Zitate). Das ist der Normalfall für alles, was Claude selbst schreibt.
- `content_base64` – die Datei selbst, Base64-kodiert (z. B. ein Foto aus dem Chat).
- `url` – eine öffentliche Web-Adresse, von der der Server die Datei lädt (nur öffentliche
  Adressen; das eigene Netz des Servers ist gesperrt).

Höchstens 25 MB je Anhang. Vorhandene Dateien werden nie überschrieben (gleicher Name → `-2`).

**Eigene Dateien (Fotos, PDFs vom Handy oder Rechner):** Claude kann eine Datei im Chat nur als
Base64-Text in den Werkzeug-Aufruf schreiben – das geht praktisch nur bei sehr kleinen Dateien.
Deshalb gibt es `attachment_upload_link`: Claude schickt einen Link, die Seite dahinter lädt die
gewählten Dateien direkt hoch (bis 50 MB je Datei). Der Link gilt 24 Stunden und nur für diese
eine Notiz; nach einem Neustart des Wrappers ist er ungültig. Im Chat etwa: „Ich will Fotos an die
Notiz ‚Urlaub‘ hängen.“

## Tasks

Tasks landen in `Tasks.md` und erscheinen in der App unter **Tasks** – für alle sichtbar, wie in
der App angelegte. Es gelten dieselben Regeln:

- **Für wen:** Namen aus `Familie.md`; ohne Angabe gilt der Task für alle. Erinnert werden nur die
  Zugeordneten, ohne Zuordnung alle.
- **Erinnerung:** in deutscher Zeit (`TZ` in der `.env`, Standard `Europe/Berlin`). Sie muss in der
  Zukunft liegen und – sobald andere erinnert werden – mindestens **10 Minuten** voraus, damit der
  Task rechtzeitig auf deren Handys ankommt.
- **Angelegt von:** der Standard-Person (`NOTE_OWNER`).

## Geburtstage

Einträge landen in `Geburtstage.md` und erscheinen in der App unter **Geburtstage**. Die
Erinnerungen (Vortag 15:00, am Tag 10:00, für alle) stellt die App von selbst – wie bei Einträgen
aus der App. Das Jahr ist freiwillig. Steht ein Name schon im Kalender, trägt der Wrapper ihn nicht
doppelt ein.

## Termine (Ultra Calendar)

Termine landen in `Kalender/<Jahr>.md` im selben Space und erscheinen in **Ultra Calendar** beim nächsten
Abgleich. Es gelten die Regeln der App:

- **Ganztägig** ist ein Termin, wenn beim Beginn die Uhrzeit fehlt. Ohne Ende dauert er eine Stunde.
- **Für wen:** Namen aus `Familie.md` (auch Kinder) oder `Familie` für die ganze Familie; ohne Angabe
  geht der Termin alle an.
- **Erinnerungen** wie in der Datei: `30m`, `2h`, `1d`, `1w` vor Beginn oder `1d 18:00` (am Vortag um 18:00).
- **Dienste:** `Früh`, `Spät`, `Nacht` und `David - MUC` setzen Titel und Zeiten wie die Knöpfe in der App.
  Ändern sich die Vorlagen dort (`data/Shifts.kt`), auch `familylist_wrapper/events.py` anpassen.
- **Verschieben:** Nur ein neues Datum lässt die Uhrzeit stehen, nur eine neue Uhrzeit das Datum; die Dauer
  bleibt. Wechselt das Jahr, zieht der Termin in die andere Datei um.
- **Sichtbar** ist, was die App der Standard-Person (`NOTE_OWNER`) zeigt: eigene Termine, Termine für alle,
  Termine der Kinder und alle Dienste. Andere Termine listet, ändert und löscht der Wrapper nicht.

## Wem gehört eine Notiz?

Eine Notiz zeigt die App nur der Person an, die in ihr steht (`von:` in `Notizen.md`). Ohne
Angabe nimmt der Wrapper `NOTE_OWNER` aus der `.env`. Sagt man im Chat „… für Anna“, setzt
Claude die Person – erlaubt sind nur Namen aus `Familie.md` (dort trägt sich jeder ein, der die
App eingerichtet hat).

## Einrichtung auf backup.winterkind.me

Voraussetzungen: Docker mit Compose-Plugin, `git`, und ein Webserver mit HTTPS für den Host
(Caddy oder nginx) – oder Port 80/443 frei, dann bringt der Wrapper Caddy selbst mit.

```bash
git clone https://github.com/haigerman/family-list.git
```

```bash
cd family-list/wrapper && cp .env.example .env && chmod 600 .env
```

`.env` ausfüllen (`nano .env`):

| Variable | Inhalt |
|---|---|
| `OPENCLOUD_URL` | Adresse der OpenCloud, wie in der App |
| `OPENCLOUD_USER`, `OPENCLOUD_TOKEN` | Benutzer und **App-Token** (OpenCloud → Einstellungen → App-Tokens → Neu). Der Benutzer braucht Vollzugriff auf den Space. |
| `OPENCLOUD_SPACE` | Name des Space der Family List (oder `OPENCLOUD_SPACE_URL` mit der WebDAV-Adresse) |
| `NOTE_OWNER` | Standard-Person, genau wie der Name in der App, z. B. `David` |
| `WRAPPER_SECRET` | Geheimer Teil der Connector-Adresse, erzeugen mit `openssl rand -hex 24` |
| `PUBLIC_URL` | Öffentliche Adresse für Upload-Links (Standard: `https://backup.winterkind.me/family-list`) |
| `TZ` | Zeitzone der Familie (Standard: `Europe/Berlin`) |

Bauen und starten:

```bash
docker compose up -d --build
```

Einrichtung prüfen (ändert nichts, zeigt Space, Familie und Anzahl Notizen):

```bash
docker compose run --rm family-list-wrapper python -m familylist_wrapper.check
```

Der Wrapper lauscht nur lokal auf `127.0.0.1:8765`. Nach außen geht er über den Webserver unter
`https://backup.winterkind.me/family-list/…`:

- **nginx läuft schon:** den Block aus `nginx-family-list.conf` in den `server`-Block von
  `backup.winterkind.me` übernehmen, dann `sudo nginx -t && sudo systemctl reload nginx`.
- **Caddy läuft schon:** den `handle_path`-Block aus `Caddyfile` übernehmen und
  `family-list-wrapper:8000` durch `127.0.0.1:8765` ersetzen.
- **Noch kein Webserver:** Caddy aus dem Paket mitstarten – er holt sich das Zertifikat selbst:

  ```bash
  docker compose -f docker-compose.yml -f docker-compose.caddy.yml up -d --build
  ```

  Bei Oracle Cloud müssen Port 80 und 443 dafür offen sein: in der **Security List** des VCN
  (Ingress-Regeln) *und* in der Firewall der VM (Oracle-Ubuntu-Images sperren sie mit iptables),
  z. B. `sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -j ACCEPT` und
  `sudo netfilter-persistent save`.

Test von außen (muss `ok` liefern):

```bash
curl https://backup.winterkind.me/family-list/health
```

**Aktualisieren** (nach einem neuen Release der Family List):

```bash
cd family-list/wrapper && ./update.sh
```

## In Claude einbinden

1. claude.ai → **Einstellungen → Connectors → Eigenen Connector hinzufügen**.
2. Name: `Family List`, URL:
   `https://backup.winterkind.me/family-list/<WRAPPER_SECRET>/mcp`
3. Speichern. Im Chat über das Werkzeug-Menü den Connector **Family List** aktivieren.

Der Connector gilt für das ganze Claude-Konto – auch in der App am Handy.

## Sicherheit

- Zugang nur über die geheime Adresse; alles andere liefert 404. Die Adresse wie ein Passwort
  behandeln. Wird sie bekannt: neues `WRAPPER_SECRET` setzen, `docker compose up -d`, Connector
  in Claude mit der neuen Adresse neu anlegen.
- Der Wrapper schreibt keine Zugriffsprotokolle (der Pfad enthält das Geheimnis); auch die
  mitgelieferten Proxy-Vorlagen schalten sie für diesen Pfad ab.
- Der App-Token liegt nur in der `.env` auf dem Server (Rechte `600`), nie im Git.
- Der Container läuft als normaler Benutzer mit schreibgeschütztem Dateisystem.
- An Dateien löscht der Wrapper nur Anhänge: den Ordner einer gelöschten Notiz oder einen entfernten
  Anhang (nur unter `Anhänge/`, und nur wenn keine andere Notiz darauf verweist).
- Einträge ändern und löschen soll Claude nur auf ausdrücklichen Wunsch. Wer sicher gehen will, lässt die
  Werkzeuge `update_…` und `delete_…` in Claude auf „nachfragen“ stehen; ältere Stände stellt die
  Versionierung von OpenCloud wieder her.

## Entwicklung

```bash
cd wrapper && pip install -r requirements-dev.txt && python -m pytest -q
```

Die Tests laufen gegen einen nachgebauten OpenCloud-Space und prüfen auch den ganzen Weg über
HTTP, wie Claude ihn nimmt. Die Formate sind in `spec/notizen-beispiel.md`, `spec/tasks-beispiel.md`,
`spec/geburtstage-beispiel.md` und `spec/einkaufsliste-beispiel.md` festgehalten – App (Kotlin) und Wrapper
(Python) testen beide gegen genau diese Dateien. `spec/kalender-beispiel.md` ist eine Kopie aus dem Repo
[ultra-calendar](https://github.com/haigerman/ultra-calendar); ändert sich das Format dort, hier nachziehen.

| Datei | Aufgabe |
|---|---|
| `familylist_wrapper/server.py` | MCP-Server, Werkzeuge, geheimer Pfad, Start |
| `familylist_wrapper/event_tools.py` | Die Werkzeuge für Termine |
| `familylist_wrapper/service.py` | Notizen, Tasks, Geburtstage und Einkaufsliste anlegen/ändern/löschen mit ETag-Prüfung |
| `familylist_wrapper/event_service.py` | Termine anlegen/verschieben/ändern/löschen, Regeln wie im Termin-Editor |
| `familylist_wrapper/events.py` | Liest und schreibt `Kalender/<Jahr>.md`, Dienste (wie Ultra Calendar) |
| `familylist_wrapper/shop.py` | Liest und schreibt `Einkaufsliste.md` (wie die App) |
| `familylist_wrapper/notes.py` | Liest und schreibt `Notizen.md` (wie die App) |
| `familylist_wrapper/tasks.py` | Liest und schreibt `Tasks.md` (wie die App) |
| `familylist_wrapper/birthdays.py` | Liest und schreibt `Geburtstage.md`, rechnet nächsten Geburtstag und Alter (wie die App) |
| `familylist_wrapper/opencloud.py` | WebDAV und Graph-API der OpenCloud |
| `familylist_wrapper/inputs.py` | Anhänge annehmen: Base64, Web-Adresse, Markdown → PDF |
| `familylist_wrapper/pdf.py` | Markdown → A4-PDF |
| `familylist_wrapper/upload.py` | Upload-Links und die Seite zum Hochladen |
| `familylist_wrapper/check.py` | Prüft die Einrichtung |
