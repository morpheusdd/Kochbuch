# Kochbuch für Home Assistant

Gemeinsame Rezeptsammlung mit Kochmodus als eigener Bereich in der Seitenleiste.

## Neu in 0.11.0

- Einkaufsliste: gleiche Zutaten stehen in einer Zeile, Mengen werden zusammengerechnet (geschätzte Werte mit „ca.“). Beim Übertragen auch mit dem, was auf der To-do-Liste schon offen ist; bereits Übertragenes wird nicht doppelt gezählt
- „Family Hub“ oben links, wenn man von dort kommt, und immer auf dem Wand-Tablet im Vollbild

## Neu in 0.10.0

- Suchfeld beim Auswählen eines Gerichts: findet Rezepte nach Name oder Zutat, sonst lässt sich der Text direkt eintragen
- Gemeinsamer Essensplan mit dem [Family Hub](https://github.com/morpheusdd/Familyhub) ab Version 1.6.0: Änderungen gelten in beiden, ein Gericht im Family Hub öffnet hier das Rezept
- Neuer Dienst `kochbuch.plan_setzen`, Ereignis `kochbuch_plan_geaendert`

## Neu in 0.9.0

- „Fotos ergänzen“: mehrere Fotos auf einmal auswählen und Rezepten zuordnen, passende Dateinamen werden erkannt

## Neu in 0.8.0

- Verlauf: Was gab es wann? Nach Tagen oder Gerichten, mit Suche und Nachtragen; Vermerk „Zuletzt …“ im Rezept
- Kochmodus bleibt beim Drehen des Geräts beim richtigen Schritt

## Neu in 0.7.0

- „Andere Vorschläge“: Das Kochbuch sucht selbst neue Gerichte auf offenen Kochblogs, passend zu Geschmack, Angeboten oder einem Stichwort
- Vorschläge direkt ins Kochbuch oder auf die Merkliste legen, ohne sie einzuplanen

## Neu in 0.6.0

- Angebote mit Produktbildern (direkt vom Kaufland-Bildserver, nur was gerade sichtbar ist) und Suchfeld
- Kochmodus: kleinere Schrift, mit A− und A+ einstellbar
- Rezepte in Ordnern und Suche sortieren: Neueste, Name, Schnellste, Lieblinge, Lange nicht dran
- `ideen_setzen` kann vorhandene Vorschläge ergänzen

## Neu in 0.5.0

- Angebote auf eigener Seite (Plan → Angebote) mit Warengruppen, Angebotspreis, altem Preis und Ersparnis
- Seite „Geschmack“: Lieblingszutaten, ungeliebte Zutaten, Lieblingsgerichte und abgelehnte Vorschläge ansehen und ändern
- Angebote der nächsten Woche werden auch ohne Warengruppe erkannt, Feuerwerk und Deko bleiben draußen

## Neu in 0.4.0

- Kaufland-Angebote der gewählten Filiale: Hinweise am Gericht, bei den Vorschlägen und auf der Einkaufsliste mit Zeitraum (auch Kurzaktionen wie „nur Sa“), nur Lebensmittel (inoffiziell, liest die öffentliche Angebotsseite zweimal täglich)
- „Das essen wir gern“: Lieblingszutaten rücken bei Vorschlägen und Angeboten nach vorn

## Neu in 0.3.0

- Essensplan: Gerichte per Ziehen oder Antippen auf einen anderen Tag verschieben oder tauschen
- Filter: Auswahl anpassen, Zutaten und andere Einträge für alle Geräte aus- und wieder einblenden

## Neu in 0.2.1

- Text-Import versteht Mengen hinter der Zutat („Zucchini 200g“) sowie Zeit und Kalorien in eigenen Zeilen

## Neu in 0.2.0

- Essensplan von Donnerstag bis Mittwoch: Tage auswählen, Woche automatisch auffüllen, Portionen je Tag
- Vorschläge aus dem eigenen Kochbuch (Lieblinge, Kochzeit, zuletzt gekocht) ohne ungeliebte Zutaten
- Bereich für neue Ideen, die über die Aktion `kochbuch.ideen_setzen` eingetragen werden
- Einkaufsliste aus dem Plan, übertragbar auf jede To-do-Liste in Home Assistant
- Behoben: Fenster wie „Darstellung“ und „Filter“ waren in Safari (iPad, iPhone) zusammengedrückt
- Text-Import versteht Mengen und Zutaten in getrennten Zeilen

## Funktionen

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
- `kochbuch.ideen_setzen` trägt neue Vorschläge ein
- `kochbuch.plan_lesen` liefert den Essensplan mit Direktlinks, etwa für den Family Hub
- `kochbuch.uebersicht` liefert Rezepte, Plan und Vorlieben in Kurzform
- `kochbuch.link_speichern` liest einen Link ein oder legt ihn auf die Merkliste

## Noch nicht enthalten

Auslesen von Fotos und Instagram-Beiträgen.

## Tests

`python3 -m unittest discover tests`
