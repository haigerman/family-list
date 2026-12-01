"""
Prüft die Einrichtung, ohne etwas zu ändern:  python -m familylist_wrapper.check
(im Container: docker compose run --rm family-list-wrapper python -m familylist_wrapper.check)
"""

from .opencloud import OpenCloudError
from .server import Config, service_factory


def main() -> int:
    config = Config.from_env()
    try:
        s = service_factory(config)()
        s.cloud.check(s.space_url)
        print(f"✓ Anmeldung bei {config.opencloud_url} als {config.user}")
        print(f"✓ Space: {config.space or config.space_url}  →  {s.space_url}")
        family = s.family()
        print("✓ Familie: " + (", ".join(family) if family else "(Familie.md noch leer – App einmal einrichten)"))
        if config.owner:
            who = s.person(None)
            print(f"✓ Standard-Person (NOTE_OWNER): {who} – {len(s.notes_of(None))} Notiz(en)")
        else:
            print("! NOTE_OWNER ist leer – dann muss Claude bei jeder Notiz die Person angeben.")
        print(f"\nConnector-Adresse: https://<dein-host>/family-list/{config.secret}/mcp")
        return 0
    except OpenCloudError as e:
        print(f"✗ {e}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
