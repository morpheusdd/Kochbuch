"""Neue Rezeptvorschläge aus offenen Kochblogs zusammenstellen. Reines Python ohne Home Assistant.

Die Blogs laufen mit WordPress und bieten ihre Beitragssuche offen als JSON an. Jedes Rezept behält den Link zum Original.
"""
from __future__ import annotations

from html import unescape
import json
import random
import re
from urllib.parse import quote, urlsplit

SEITEN = ("www.gaumenfreundin.de", "www.madamecuisine.de", "kochkarussell.com", "www.malteskitchen.de", "instakoch.de", "experimenteausmeinerkueche.de")
# Sammlungen, Ratgeber und Süßes sind keine Vorschläge für den Essensplan.
UNPASSEND = re.compile(r"rezepte\b|\bideen\b|sammlung|tabelle|ratgeber|einfrieren|aufbewahren|gesund\?|haltbar|unterschied|tipps|wochenplan|meal.?prep|"
                       r"(?<!flamm)(?<!reibe)(?<!zwiebel)(?<!pfann)(?<!kartoffel)(?<!gemüse)(?<!lauch)kuchen(?!blech)|torte(?!ll)|muffin|cupcake|keks|plätzchen|cookies?\b|dessert|nachtisch|pudding|\beis\b|eiscreme|smoothie|shake|likör|punsch|cocktail|limonade|"
                       r"marmelade|konfitüre|granola|müsli|porridge|pancake|pfannkuchen süß|waffel|brötchen|\bbrot\b|sirup|\bdip\b|dressing|aufstrich|gewürzmischung|fondant|schokolade\b|tiramisu|crumble|raclette|adventskalender", re.I)
WARE = ("Lachs", "Brokkoli", "Kartoffeln", "Hähnchen", "Hackfleisch", "Schnitzel", "Feta", "Gnocchi", "Paprika", "Spinat", "Garnelen", "Mozzarella",
        "Champignons", "Zucchini", "Kürbis", "Süßkartoffeln", "Rouladen", "Lauch", "Blumenkohl", "Rosenkohl", "Tomaten", "Möhren", "Fischstäbchen", "Schweinefilet", "Pute")
BUNT = (("vegetarisch", "mal ohne Fleisch"), ("Auflauf", "ein Auflauf zur Abwechslung"), ("Suppe", "eine Suppe zur Abwechslung"), ("Curry", "mal ein Curry"),
        ("Nudeln", "ein Nudelgericht zur Abwechslung"), ("Reispfanne", "aus einer Pfanne"), ("Fisch", "mal Fisch"), ("Ofengemüse", "viel Gemüse aus dem Ofen"), ("Wraps", "zum Selberfüllen"))


def glatt(wort: str) -> str:
    for a, b in (("ä", "a"), ("ö", "o"), ("ü", "u"), ("ß", "ss"), ("broccoli", "brokkoli")):
        wort = wort.casefold().replace(a, b)
    return wort


def stamm(wort: str) -> str:
    wort = glatt(wort).strip()
    return re.sub(r"(en|er|n|e|s)$", "", wort) if len(wort) > 5 else wort


def themen(vorlieben: list[str], angebote: list[str], wunsch: str = "", zufall: random.Random | None = None) -> list[tuple[str, str, bool]]:
    """Suchwörter mit Begründung. True: Das Wort muss im Rezept wirklich vorkommen."""
    zufall = zufall or random.Random()
    if wunsch.strip():
        return [(wunsch.strip()[:60], f"passt zu „{wunsch.strip()[:60]}“", True)]
    text = glatt(" | ".join(angebote))
    gern = [(w, f"mit {w}, das esst ihr gern", True) for w in vorlieben]
    ware = [(w, f"{w} im Angebot", True) for w in WARE if stamm(w) in text and stamm(w) not in {stamm(v) for v in vorlieben}]
    bunt = [(w, grund, False) for w, grund in BUNT]
    for liste in (gern, ware, bunt):
        zufall.shuffle(liste)
    auswahl = gern[:3] + ware[:3] + bunt[:3]
    auswahl += (ware[3:] + bunt[3:] + gern[3:])[:max(0, 9 - len(auswahl))]
    zufall.shuffle(auswahl)
    return auswahl


def such_adresse(seite: str, wort: str) -> str:
    return f"https://{seite}/wp-json/wp/v2/posts?search={quote(wort)}&per_page=30&_fields=link,title"


def lies_treffer(roh: str, seite: str) -> list[tuple[str, str]]:
    try:
        liste = json.loads(roh)
    except ValueError:
        return []
    ergebnis, stamm_host = [], seite.removeprefix("www.")
    for eintrag in liste if isinstance(liste, list) else []:
        if not isinstance(eintrag, dict):
            continue
        link, titel = str(eintrag.get("link") or ""), eintrag.get("title")
        titel = re.sub(r"<[^>]+>", "", unescape(str(titel.get("rendered") if isinstance(titel, dict) else titel or "")))
        ziel = urlsplit(link)
        if ziel.scheme == "https" and (ziel.hostname or "").removeprefix("www.") == stamm_host and titel and not UNPASSEND.search(titel) and not re.match(r"\s*\d+ ", titel):
            ergebnis.append((link, titel))
    return ergebnis


def enthaelt(rezept: dict, wort: str) -> bool:
    text = glatt(rezept["titel"] + " " + " ".join([*(z["name"] for z in rezept["zutaten"]), *rezept.get("ernaehrung", []), *rezept.get("kategorie", [])]))
    return all(("hack" if stamm(w).endswith("hackfleisch") else stamm(w)) in text for w in re.split(r"[\s,]+", wort) if len(w) > 2)


def kurz(titel: str) -> str:
    """Werbende Zusätze weglassen: „Köttbullar mit Soße (einfach & ohne Fix!)“ wird „Köttbullar mit Soße“."""
    neu = re.sub(r"\s*\([^)]*\)", "", re.split(r"\s[–—|-]\s|:\s", titel)[0])
    neu = re.sub(r"\s+Rezept$", "", neu).strip(" ,!")
    return neu if len(neu) > 3 else titel


def taugt(rezept: dict) -> bool:
    """Ein vollständiges herzhaftes Gericht?"""
    if len(rezept["zutaten"]) < 4 or not rezept["schritte"] or UNPASSEND.search(rezept["titel"]):
        return False
    return not rezept["mahlzeit"] or "Hauptspeise" in rezept["mahlzeit"] or "Abendbrot" in rezept["mahlzeit"]
