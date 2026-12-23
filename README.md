# Kochbuch für Home Assistant

Gemeinsame Rezeptsammlung mit Kochmodus als eigener Bereich in der Seitenleiste.

## Funktionen in 0.1.0

- Rezepte aus Links von Rezeptseiten einlesen, aus Text übernehmen oder von Hand anlegen
- Mengen auf die gewünschte Zahl an Portionen umrechnen
- Eigene Ordner, Lieblinge, Suche und Filter (Zutaten, Zeit, Mahlzeit, Ernährung, Kategorie, Eigenschaften, Kalorien)
- Kochmodus: ein Schritt pro Seite zum Wischen, passende Zutaten, mehrere Timer, Bildschirm bleibt an
- Fotos direkt aufnehmen oder aus der Galerie wählen
- Hell, Dunkel oder automatisch nach Home Assistant
- „Teilen“ in der Home-Assistant-App: lesbare Rezeptlinks werden gespeichert, alle anderen kommen auf die Merkliste

## Installation

1. **Einstellungen → Marketplace** öffnen (früher HACS) und **Benutzerdefinierte Repositories** wählen
2. `https://github.com/morpheusdd/kochbuch` mit dem Typ **Integration** hinzufügen
3. **Kochbuch** herunterladen und Home Assistant neu starten
4. Unter **Einstellungen → Geräte & Dienste → Integration hinzufügen** „Kochbuch“ auswählen

## Speicherort und Sicherung

Rezepte liegen in `.storage/kochbuch`, Bilder in `kochbuch/bilder` im Konfigurationsordner. Beides ist in den Backups von Home Assistant enthalten.

Bilder sind über eine zufällige, nicht erratbare Adresse ohne Anmeldung abrufbar. Rezeptdaten gibt es nur mit Anmeldung.

## Direktlinks

- `/kochbuch/rezept/<id>` öffnet ein Rezept
- `/kochbuch/kochen/<id>` öffnet den Kochmodus

## Aktionen

- `kochbuch.rezept_anlegen` speichert ein Rezept mit Zutaten und Schritten
- `kochbuch.link_speichern` liest einen Link ein oder legt ihn auf die Merkliste

## Noch nicht enthalten

Essensplan, Einkaufsliste, Angebote, Auslesen von Fotos und Instagram-Beiträgen.

## Tests

`python3 -m unittest discover tests`
