"""Angebote der gewählten Kaufland-Filiale. Reines Python, ohne Home Assistant testbar.

Kaufland bietet keine offizielle Schnittstelle an. Gelesen wird die öffentliche Angebotsseite,
die alle Angebote als JSON mitliefert (Aufbau nach dev-ath0m/ha-kaufland, MIT).
"""
from __future__ import annotations

from datetime import datetime, timezone
from html import unescape
import json
import re

SEITE = "https://filiale.kaufland.de/angebote/uebersicht.html"
FILIALEN = "https://filiale.kaufland.de/.klstorefinder.json"
ESSEN = re.compile(r"gemüse|fleisch|fisch|molkerei|tiefkühl|feinkost|grundnahrung", re.I)
KEIN_ESSEN = re.compile(r"drogerie|tiernahrung|elektro|büro|medien|haus|bekleidung|auto|spiel|textil|styling|pflege|weihnachtsbaum|heimwerker|stylisch|spirituosen|getränke|kaffee|blumen", re.I)

# Angebote ab nächster Woche kommen ohne Warengruppe. Dann entscheidet der Name; was nicht erkennbar Essen ist, bleibt weg.
FREMD = re.compile(r"[®»«]|feuerwerk|rakete|batterie|schüssel|servier|leuchte|gerät|messer|spiel|bräter|pfannenset|futter|katze|hund", re.I)
PFLANZE = re.compile(r"pflanzen?\b|topfpflanze|strauß|(?<!sonnen)blume(?!nkohl)|orchidee|glücksklee|begonie|chrysantheme|\blilie|\brose\b|bamboo|bubikopf|übertopf|stern oder|weihnachtsstern|weihnachtliche|rosen\b|tanne|tulpe|amaryllis|gesteck|arrangement", re.I)
RATEN = [(name, re.compile(muster, re.I)) for name, muster in (
    ("Tiefkühlkost", r"\biglo\b|frosta|tiefk|pommes|steinofen|\btk\b|gemüsepfanne|rahmspinat|fischstäbchen"),
    ("Fisch", r"lachs(?!schinken)|forelle|fischfilet|garnele|kabeljau|matjes|hering|thunfisch|seelachs|dorade|zander"),
    ("Fleisch, Geflügel, Wurst", r"purland|wertschätze|wiesenhof|fleisch|hähnchen|\bputen?|rinder|schwein|steak|schnitzel|gulasch|roulade|kotelett|wurst|würst|schinken|salami|kasseler|braten|\bente\b|\bgans\b|leberkäse|frikadelle|hacksteak|\bmett\b"),
    ("Molkereiprodukte, Fette", r"käse|gouda|mozzarella|emmentaler|butter|milch|sahne|schmand|joghurt|quark|\bfeta|crème|frische? eier|\beier\b|margarine|parmesan"),
    ("Grundnahrungsmittel", r"nudel|pasta\b|\breis\b|mehl\b|spaghetti|barilla|speiseöl|olivenöl|sonnenblumenöl|rapsöl|ketchup|brot\b|toast|sauce|soße|linsen|knödel|klöße|gnocchi|passata"),
    ("Obst, Gemüse, Pflanzen", r"kartoffel|tomate|gurke|paprika|möhre|karotte|zwiebel|salat|kohl\b|kohlrabi|brokkoli|zucchini|champignon|pilze|äpfel|apfel|birne|traube|orange|clementine|mandarine|banane|beere|zitrone|spargel|lauch|porree|sellerie|avocado|mango|melone|kiwi|spinat|kürbis|aubergine|\bmais\b|bohnen|ananas|knoblauch"),
)]


def _datum(*werte):
    for wert in werte:
        if isinstance(wert, (int, float)) and wert > 10**9:
            return datetime.fromtimestamp(wert / 1000 if wert > 10**11 else wert, timezone.utc).date().isoformat()
        treffer = re.match(r"(\d{4}-\d{2}-\d{2})", str(wert or ""))
        if treffer:
            return treffer[1]
        treffer = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", str(wert or ""))
        if treffer:
            return f"{treffer[3]}-{int(treffer[2]):02d}-{int(treffer[1]):02d}"
    return ""


def _bild(wert):
    """Nur Produktbilder vom Bildserver, ohne Zusätze. Die Größe hängt die Oberfläche selbst an."""
    treffer = re.match(r"(?:https:)?//(?:[a-z0-9-]+\.)*(?:media\.schwarz|kaufland\.(?:com|de|net))/[\w/%.~,-]+", str(wert or ""))
    return "https:" + treffer[0].removeprefix("https:")[:200] if treffer else ""


def _preis(*werte):
    for wert in werte:
        treffer = re.search(r"\d+(?:[.,]\d{1,2})?", str(wert if wert is not None else ""))
        if treffer and float(treffer[0].replace(",", ".")) > 0:
            return round(float(treffer[0].replace(",", ".")), 2)
    return None


def lies_angebote(html: str) -> list[dict]:
    """Alle Lebensmittel-Angebote der Seite. ValueError, wenn der Aufbau nicht mehr passt."""
    daten, stelle, leser = None, 0, json.JSONDecoder()
    while daten is None:
        stelle = html.find("window.SSR[", stelle)
        if stelle < 0:
            break
        anfang = html.find("{", stelle)
        stelle += 10
        if anfang < 0 or '"OfferTemplate"' not in html[anfang:anfang + 400]:
            continue
        try:
            wert = leser.raw_decode(html, anfang)[0]
        except ValueError:
            continue
        if isinstance(wert, dict) and wert.get("component") == "OfferTemplate":
            daten = wert
    zyklen = (((daten or {}).get("props") or {}).get("offerData") or {}).get("cycles") or []
    ergebnis, gesehen = [], set()
    gruppen = [(str(g.get("displayName") or g.get("name") or ""), zyklus, g) for zyklus in zyklen for g in zyklus.get("categories") or []]
    # „Topartikel“ und Aktionsseiten wiederholen Angebote. Die echte Warengruppe zählt, deshalb kommt sie zuerst.
    fremd = {(a.get("title"), a.get("subtitle")) for name, _, g in gruppen if KEIN_ESSEN.search(name) for a in g.get("offers") or []}
    gruppen.sort(key=lambda x: not ESSEN.search(x[0]))
    for name, zyklus, gruppe in gruppen:
        if not KEIN_ESSEN.search(name):
            for a in gruppe.get("offers") or []:
                if (a.get("title"), a.get("subtitle")) in fremd:
                    continue
                marke, artikel = unescape(str(a.get("title") or a.get("detailTitle") or "")).strip(), unescape(str(a.get("subtitle") or "")).strip()
                titel = marke if not artikel or artikel.casefold() in marke.casefold() else f"{marke} {artikel}"
                preis = _preis(a.get("price"), a.get("formattedPrice"))
                von = _datum(a.get("salesFrom"), a.get("dateFrom"), gruppe.get("dateFrom"), zyklus.get("dateFrom"))
                bis = _datum(a.get("salesTo"), a.get("dateTo"), gruppe.get("dateTo"), zyklus.get("dateTo"))
                gruppenname = name
                if not ESSEN.search(name):
                    gruppenname = "" if FREMD.search(titel) else next((g for g, muster in RATEN if muster.search(titel)), "")
                if not gruppenname or PFLANZE.search(titel):
                    continue
                schluessel = (titel, preis, von, bis)
                if not titel or preis is None or not bis or schluessel in gesehen:
                    continue
                gesehen.add(schluessel)
                ergebnis.append({"t": re.sub(r"\s+", " ", titel)[:120], "a": re.sub(r"\s+", " ", artikel or marke)[:120], "p": preis,
                                 "alt": _preis(a.get("formattedOldPrice"), a.get("oldPrice")),
                                 "e": re.sub(r"\s+", " ", str(a.get("unit") or ""))[:40], "b": _bild(a.get("listImage")), "g": gruppenname[:60], "von": von, "bis": bis})
    if not ergebnis:
        raise ValueError("Die Kaufland-Seite ließ sich nicht auslesen. Vielleicht hat sich ihr Aufbau geändert.")
    return ergebnis


def lies_filialen(roh: str, suche: str) -> list[dict]:
    try:
        liste = json.loads(roh)
    except ValueError as fehler:
        raise ValueError("Die Filialliste von Kaufland ließ sich nicht lesen.") from fehler
    begriffe = [b.casefold() for b in suche.split() if b]
    ergebnis = []
    for f in liste if isinstance(liste, list) else []:
        if not isinstance(f, dict) or not f.get("n") or f.get("eod"):
            continue
        text = " ".join(str(f.get(k) or "") for k in ("cn", "sn", "pc", "t"))
        if begriffe and all(b in text.casefold() for b in begriffe) and re.fullmatch(r"[A-Z]{2}\d{3,6}", str(f["n"])):
            ergebnis.append({"id": str(f["n"]), "name": str(f.get("cn") or f"Kaufland {f.get('t')}")[:80],
                             "ort": f"{f.get('sn') or ''}, {f.get('pc') or ''} {f.get('t') or ''}".strip(" ,")[:120]})
    return ergebnis[:20]
