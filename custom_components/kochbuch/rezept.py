"""Rezepte erkennen und prüfen. Reines Python, ohne Home Assistant testbar."""
from __future__ import annotations

from html import unescape
import json
import re
from urllib.parse import urljoin

BRUCH = {"¼": .25, "½": .5, "¾": .75, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": .125, "⅕": .2}
EINHEITEN = {
    "g": "g", "gr": "g", "gramm": "g", "kg": "kg", "kilo": "kg", "kilogramm": "kg", "mg": "mg",
    "ml": "ml", "milliliter": "ml", "cl": "cl", "dl": "dl", "l": "l", "liter": "l",
    "el": "EL", "esslöffel": "EL", "eßlöffel": "EL", "tl": "TL", "teelöffel": "TL",
    "prise": "Prise", "prisen": "Prise", "prise(n)": "Prise", "msp": "Msp.", "messerspitze": "Msp.",
    "bund": "Bund", "stange": "Stange", "stangen": "Stange", "stange(n)": "Stange",
    "zehe": "Zehe", "zehen": "Zehe", "zehe(n)": "Zehe", "dose": "Dose", "dosen": "Dose", "dose(n)": "Dose",
    "pck": "Pck.", "pkt": "Pck.", "päckchen": "Pck.", "packung": "Pck.", "packungen": "Pck.", "pkg": "Pck.",
    "becher": "Becher", "tasse": "Tasse", "tassen": "Tasse", "tasse(n)": "Tasse", "glas": "Glas", "gläser": "Glas",
    "stück": "Stück", "stücke": "Stück", "stk": "Stück", "st": "Stück", "scheibe": "Scheibe", "scheiben": "Scheibe",
    "scheibe(n)": "Scheibe", "handvoll": "Handvoll", "würfel": "Würfel", "blatt": "Blatt", "blätter": "Blatt",
    "zweig": "Zweig", "zweige": "Zweig", "zweig(e)": "Zweig", "kopf": "Kopf", "köpfe": "Kopf", "knolle": "Knolle",
    "spritzer": "Spritzer", "schuss": "Schuss", "tropfen": "Tropfen", "cm": "cm", "kugel": "Kugel", "kugeln": "Kugel",
    "tbsp": "EL", "tsp": "TL", "cup": "Cup", "cups": "Cup", "oz": "oz", "lb": "lb",
}
ZAHL = r"(?:\d{1,3}(?:\.\d{3})+|\d+(?:[.,]\d+)?)"
MENGE = re.compile(rf"^(?:(?:ca\.?|etwa|circa)\s*)?(?:(?P<g>{ZAHL})\s*(?P<gb>[¼½¾⅓⅔⅛⅕]|\d+\s*/\s*\d+)|(?P<b>[¼½¾⅓⅔⅛⅕]|\d+\s*/\s*\d+)|(?P<z>{ZAHL}))", re.I)
FELDER = ("mahlzeit", "ernaehrung", "kategorie", "eigenschaften", "ordner")


def text(wert, laenge=500):
    """HTML entfernen und Leerraum glätten."""
    if wert is None or isinstance(wert, (dict, list)):
        return ""
    wert = unescape(unescape(str(wert)))
    wert = re.sub(r"<\s*(?:br|/p|/li|/div)\s*/?>", "\n", wert, flags=re.I)
    wert = re.sub(r"</?[a-z!][^>]*>", "", wert, flags=re.I).replace("\xa0", " ").replace("\u200b", "")
    wert = re.sub(r"[^\S\n]+", " ", wert)
    return re.sub(r"\s*\n\s*", "\n", wert).strip()[:laenge]


def zahl(wert, unten=0.0, oben=100000.0):
    if isinstance(wert, bool) or wert in (None, ""):
        return None
    try:
        wert = float(str(wert).replace(",", "."))
    except ValueError:
        return None
    return round(wert, 3) if unten <= wert <= oben else None


def _teil(roh):
    roh = roh.strip()
    if roh in BRUCH:
        return BRUCH[roh]
    if "/" in roh:
        oben, unten = roh.split("/")
        return int(oben) / int(unten) if int(unten) else 0
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", roh):
        return float(roh.replace(".", ""))
    return float(roh.replace(",", "."))


def _lies_menge(zeile):
    treffer = MENGE.match(zeile)
    if not treffer:
        return None, zeile
    if treffer["g"]:
        wert = _teil(treffer["g"]) + _teil(treffer["gb"])
    else:
        wert = _teil(treffer["b"] or treffer["z"])
    return round(wert, 3), zeile[treffer.end():].lstrip()


HINTEN = re.compile(rf"^(?P<n>.*[^\W\d_][^\d]*?)\s+(?P<m>(?:{ZAHL}\s*)?[¼½¾⅓⅔⅛⅕]|{ZAHL})\s*(?P<e>[A-Za-zÄÖÜäöüß]+(?:\([a-zäöü]+\))?\.?)?$")


def _menge_hinten(zeile):
    """„Zucchini 200g“ in „200 g Zucchini“ drehen, so schreibt es zum Beispiel Choosy."""
    treffer = HINTEN.match(zeile)
    if not treffer or _lies_menge(zeile)[0] is not None or re.search(r"\b(?:type|typ|nr\.?|no\.?)$", treffer["n"], re.I):
        return None
    if treffer["e"] and treffer["e"].rstrip(".").lower() not in EINHEITEN:
        return None
    return " ".join(x for x in (treffer["m"], treffer["e"], treffer["n"]) if x)


def zutat(zeile):
    """„1 ½ EL Öl“ in Menge, Einheit und Name zerlegen."""
    zeile = re.sub(r"^[\s•·▪️▢☐*✔✅–—-]+", "", text(zeile, 300)).replace("\n", " ")
    zeile = _menge_hinten(zeile) or zeile
    menge, rest = _lies_menge(zeile)
    bis = None
    if menge is not None:
        weiter = re.match(r"^(?:-|–|—|bis\s)\s*", rest)
        if weiter:
            bis, neu = _lies_menge(rest[weiter.end():])
            if bis is not None:
                rest = neu
        wort = re.match(r"^([A-Za-zÄÖÜäöüß]+(?:\([a-zäöü]+\))?)\.?(?=\s|$)", rest)
        einheit = EINHEITEN.get(wort[1].lower(), "") if wort else ""
        if einheit:
            nach = rest[wort.end():].strip()
            if nach:
                rest = nach
            else:
                einheit = ""
        # „1 Zwiebel(n)“ und „1 Ei(er)“ wie auf vielen Rezeptseiten
        rest = re.sub(r"^((?:[A-ZÄÖÜa-zäöüß-]+\s)?[A-ZÄÖÜa-zäöüß-]+)\((n|en|e|er|s)\)",
                      lambda m: m[1] + (m[2] if menge > 1 else ""), rest)
    else:
        einheit = ""
    return {"menge": menge, "bis": bis, "einheit": einheit, "name": rest.strip(" ,;") or zeile}


def dauer(wert):
    """ISO-8601-Dauer (PT1H30M) in Minuten."""
    treffer = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:[\d.]+S)?)?", str(wert or "").strip(), re.I)
    if not treffer:
        return None
    tage, stunden, minuten = (float(x or 0) for x in treffer.groups())
    return int(tage * 1440 + stunden * 60 + minuten) or None


def schritt_minuten(inhalt):
    """Erste Zeitangabe im Schritt. Bei „10 bis 12 Minuten“ zählt die kürzere Zeit."""
    treffer = re.search(r"(\d+(?:[.,]\d+)?|½|\d+\s?½)\s*(?:(?:-|–|bis)\s*(?:zu\s*)?\d+(?:[.,]\d+)?\s*)?(min(?:\.|uten?)?|std\.?|stunden?|h)(?![a-zäöü])", inhalt, re.I)
    if not treffer:
        return None
    roh = treffer[1].replace(" ", "")
    wert = (float(roh[:-1] or 0) + .5) if roh.endswith("½") else float(roh.replace(",", "."))
    if not treffer[2].lower().startswith("min"):
        wert *= 60
    return int(wert) if 1 <= wert <= 1440 else None


FUELL = {"frisch", "frische", "frischer", "große", "großer", "kleine", "kleiner", "rote", "roter", "rotes", "gelbe", "grüne",
         "gehackte", "gehackter", "stückige", "getrocknete", "etwas", "nach", "geriebener", "mittelgroße", "warme", "warmes",
         "kalte", "weiche", "optional", "sowie", "oder", "und", "mehlig", "festkochend", "gemischt", "zum", "für"}


def _stamm(wort):
    wort = wort.lower().translate(str.maketrans("äöü", "aou"))
    for ende in ("en", "er", "n", "e", "s"):
        if wort.endswith(ende) and len(wort) - len(ende) >= 4:
            return wort[:-len(ende)]
    return wort


def verknuepfe(zutaten, inhalt):
    """Welche Zutaten kommen in diesem Schritt vor?"""
    worte = [_stamm(w) for w in re.findall(r"[A-Za-zÄÖÜäöüß]+", inhalt)]
    gefunden = []
    for nummer, eintrag in enumerate(zutaten):
        kern = re.sub(r"\(.*?\)", "", eintrag["name"]).split(",")[0]
        namen = [_stamm(w) for w in re.findall(r"[A-Za-zÄÖÜäöüß]+", kern) if len(w) > 1 and w.lower() not in FUELL]
        for name in namen:
            if any(w == name or (len(name) >= 5 and (w.endswith(name) or w.startswith(name)))
                   or (len(w) >= 5 and name.endswith(w)) for w in worte):
                gefunden.append(nummer)
                break
    return gefunden


def pruefe(roh):
    """Beliebige Eingaben in einen sauberen Datensatz überführen."""
    if not isinstance(roh, dict):
        raise ValueError("Ungültiges Rezept.")
    titel = text(roh.get("titel"), 160).replace("\n", " ")
    if not titel:
        raise ValueError("Bitte einen Namen für das Rezept eingeben.")
    zutaten = []
    for eintrag in (roh.get("zutaten") or [])[:120]:
        if isinstance(eintrag, str):
            eintrag = zutat(eintrag)
        if isinstance(eintrag, dict) and text(eintrag.get("name")):
            zutaten.append({"menge": zahl(eintrag.get("menge")), "bis": zahl(eintrag.get("bis")),
                            "einheit": text(eintrag.get("einheit"), 20), "name": text(eintrag["name"], 200).replace("\n", " ")})
    schritte = []
    for eintrag in (roh.get("schritte") or [])[:80]:
        if isinstance(eintrag, str):
            eintrag = {"text": eintrag}
        if not isinstance(eintrag, dict):
            continue
        inhalt = text(eintrag.get("text"), 3000)
        if not inhalt:
            continue
        minuten = zahl(eintrag["minuten"], 1, 1440) if "minuten" in eintrag else schritt_minuten(inhalt)
        schritte.append({"titel": text(eintrag.get("titel"), 100), "text": inhalt,
                         "minuten": int(minuten) if minuten else None, "zutaten": verknuepfe(zutaten, inhalt)})
    quelle = str(roh.get("quelle") or "").strip()[:1500]
    if quelle and not re.match(r"https?://", quelle, re.I):
        quelle = ""
    zeit, kcal = zahl(roh.get("zeit"), 1, 5000), zahl(roh.get("kcal"), 1, 5000)
    ergebnis = {
        "titel": titel, "portionen": zahl(roh.get("portionen"), .5, 100) or 4,
        "zeit": int(zeit) if zeit else None, "kcal": int(kcal) if kcal else None,
        "zutaten": zutaten, "schritte": schritte, "quelle": quelle,
        "notiz": text(roh.get("notiz"), 3000), "favorit": roh.get("favorit") is True,
    }
    for feld in FELDER:
        werte = roh.get(feld) or []
        if isinstance(werte, str):
            werte = [werte]
        ergebnis[feld] = list(dict.fromkeys(w for w in (text(x, 60) for x in werte[:30]) if w))
    return ergebnis


# --- Webseiten -------------------------------------------------------------

def _knoten(daten):
    if isinstance(daten, list):
        for eintrag in daten:
            yield from _knoten(eintrag)
    elif isinstance(daten, dict):
        yield daten
        for schluessel in ("@graph", "mainEntity", "mainEntityOfPage"):
            if isinstance(daten.get(schluessel), (dict, list)):
                yield from _knoten(daten[schluessel])


def _liste(wert):
    return wert if isinstance(wert, list) else [] if wert is None else [wert]


def _bild(wert, basis):
    for eintrag in _liste(wert):
        if isinstance(eintrag, dict):
            eintrag = eintrag.get("url") or eintrag.get("contentUrl")
            if isinstance(eintrag, list):
                eintrag = eintrag[0] if eintrag else None
        if isinstance(eintrag, str) and eintrag.strip():
            adresse = urljoin(basis, unescape(eintrag.strip()))
            if adresse.startswith(("http://", "https://")):
                return adresse
    return ""


def _schritte(wert):
    ergebnis = []
    for eintrag in _liste(wert):
        if isinstance(eintrag, str):
            ergebnis += [{"text": re.sub(r"^\s*(?:schritt\s*)?\d+\s*[.):]\s+", "", z, flags=re.I)} for z in text(eintrag, 20000).split("\n") if z.strip()]
        elif isinstance(eintrag, dict):
            if eintrag.get("itemListElement"):
                ergebnis += _schritte(eintrag["itemListElement"])
                continue
            inhalt, titel = text(eintrag.get("text") or eintrag.get("description"), 3000), text(eintrag.get("name"), 100)
            if inhalt or titel:
                doppelt = not inhalt or titel.rstrip(".… ")[:40] in inhalt or re.fullmatch(r"(?:schritt|step)?\s*\d*", titel, re.I)
                ergebnis.append({"text": inhalt or titel, "titel": "" if doppelt else titel})
    return ergebnis


def _portionen(wert):
    for eintrag in _liste(wert):
        treffer = re.search(r"\d+(?:[.,]\d+)?", str(eintrag))
        if treffer:
            return zahl(treffer[0], .5, 100)
    return None


MERKMALE = {
    "vegetarisch": ("ernaehrung", "Vegetarisch"), "vegetarian": ("ernaehrung", "Vegetarisch"), "vegan": ("ernaehrung", "Vegan"),
    "glutenfrei": ("ernaehrung", "Glutenfrei"), "laktosefrei": ("ernaehrung", "Laktosefrei"),
    "hauptspeise": ("mahlzeit", "Hauptspeise"), "hauptgericht": ("mahlzeit", "Hauptspeise"), "abendessen": ("mahlzeit", "Hauptspeise"),
    "frühstück": ("mahlzeit", "Frühstück"), "abendbrot": ("mahlzeit", "Abendbrot"), "snack": ("mahlzeit", "Snack"),
    "dessert": ("mahlzeit", "Dessert"), "nachtisch": ("mahlzeit", "Dessert"),
    "auflauf": ("kategorie", "Auflauf / Ofen"), "backen": ("kategorie", "Backen"), "kuchen": ("kategorie", "Backen"),
    "brot": ("kategorie", "Backen"), "curry": ("kategorie", "Curry"), "fisch": ("kategorie", "Fisch"), "geflügel": ("kategorie", "Geflügel"),
    "pasta": ("kategorie", "Pasta"), "nudeln": ("kategorie", "Pasta"), "pizza": ("kategorie", "Pizza"), "salat": ("kategorie", "Salat"),
    "rind": ("kategorie", "Rindfleisch"), "schwein": ("kategorie", "Schweinefleisch"), "suppe": ("kategorie", "Suppe / Eintopf"),
    "eintopf": ("kategorie", "Suppe / Eintopf"), "süßspeise": ("kategorie", "Süßspeise"),
    "einfach": ("eigenschaften", "Wenig Aufwand"), "günstig": ("eigenschaften", "Günstig"), "preiswert": ("eigenschaften", "Günstig"),
}


def _merkmale(rezept):
    """Nur übernehmen, was die Seite selbst angibt. Nichts wird aus Zutaten geraten."""
    ergebnis = {}
    for feld in ("keywords", "recipeCategory"):
        for eintrag in _liste(rezept.get(feld)):
            for wort in re.split(r"[,;|]", text(eintrag, 2000)):
                ziel = MERKMALE.get(wort.strip().lower())
                if ziel and ziel[1] not in ergebnis.setdefault(ziel[0], []):
                    ergebnis[ziel[0]].append(ziel[1])
    return ergebnis


def aus_html(html, adresse):
    """schema.org-Rezept aus einer Seite lesen. None, wenn keines da ist."""
    for block in re.findall(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", html, re.I | re.S):
        block = re.sub(r"^\s*(?:<!--|//\s*<!\[CDATA\[|<!\[CDATA\[)|(?:-->|//\s*\]\]>|\]\]>)\s*$", "", block.strip()).strip()
        try:
            daten = json.loads(block, strict=False)
        except ValueError:
            continue
        for knoten in _knoten(daten):
            arten = _liste(knoten.get("@type"))
            if not any(str(a).rsplit("/", 1)[-1] == "Recipe" for a in arten):
                continue
            naehr = knoten.get("nutrition")
            kcal = re.search(r"\d+(?:[.,]\d+)?", str(naehr.get("calories") or "")) if isinstance(naehr, dict) else None
            zeit = dauer(knoten.get("totalTime")) or ((dauer(knoten.get("prepTime")) or 0) + (dauer(knoten.get("cookTime")) or 0)) or None
            roh = {"titel": text(knoten.get("name"), 160), "portionen": _portionen(knoten.get("recipeYield")), "zeit": zeit,
                   "kcal": kcal[0] if kcal else None, "quelle": adresse,
                   "zutaten": [z for z in _liste(knoten.get("recipeIngredient") or knoten.get("ingredients")) if text(z)],
                   "schritte": _schritte(knoten.get("recipeInstructions")), **_merkmale(knoten)}
            if roh["titel"] and (roh["zutaten"] or roh["schritte"]):
                return {**pruefe(roh), "bild_url": _bild(knoten.get("image"), adresse)}
    return None


def seitentitel(html):
    for muster in (r"<meta[^>]+property=[\"']og:title[\"'][^>]+content=[\"']([^\"']+)", r"<title[^>]*>(.*?)</title>"):
        treffer = re.search(muster, html, re.I | re.S)
        if treffer:
            return text(treffer[1], 160).replace("\n", " ")
    return ""


# --- Freier Text -----------------------------------------------------------

KOPF_Z = re.compile(r"^\W*(?:zutaten|ingredients|du brauchst|ihr braucht|das brauchst du|was du brauchst)\b.{0,40}$", re.I)
KOPF_S = re.compile(r"^\W*(?:zubereitung|anleitung|so geht'?s|so geht’s|und so geht|instructions|schritte|rezept)\b.{0,25}$", re.I)


def _verbinde_mengen(zeilen):
    """Von Webseiten kopiert stehen Menge und Zutat oft in getrennten Zeilen: „500 g“, dann „Mehl“."""
    # Steht der Name vorn („Zucchini 200g“), gehört eine einzelne Menge zur Zeile davor.
    if sum(1 for z in zeilen if len(z) < 60 and (t := HINTEN.match(z)) and t["e"] and _menge_hinten(z)) >= 2:
        ergebnis = []
        for zeile in zeilen:
            menge, rest = _lies_menge(zeile)
            if ergebnis and menge is not None and (not rest or rest.rstrip(".").lower() in EINHEITEN) and _lies_menge(ergebnis[-1])[0] is None \
                    and not HINTEN.match(ergebnis[-1]) and not KOPF_Z.match(ergebnis[-1]):
                ergebnis[-1] += " " + zeile
            else:
                ergebnis.append(zeile)
        return ergebnis
    ergebnis, i = [], 0
    while i < len(zeilen):
        menge, rest = _lies_menge(zeilen[i])
        nur_menge = menge is not None and (not rest or rest.rstrip(".").lower() in EINHEITEN)
        if nur_menge and i + 1 < len(zeilen) and len(zeilen[i + 1]) < 60 and _lies_menge(zeilen[i + 1])[0] is None \
                and not KOPF_S.match(zeilen[i + 1]) and not KOPF_Z.match(zeilen[i + 1]) and ergebnis:
            ergebnis.append(f"{zeilen[i]} {zeilen[i + 1]}")
            i += 2
        else:
            ergebnis.append(zeilen[i])
            i += 1
    return ergebnis


def aus_text(roh, quelle=""):
    """Rezept aus eingefügtem Text lesen, zum Beispiel einer Instagram-Beschreibung."""
    roh = unescape(str(roh or ""))[:30000]
    zeilen = [re.sub(r"(?:#[\wäöüß]+\s*){2,}$", "", z).strip() for z in roh.splitlines()]
    zeilen = [z for z in zeilen if re.search(r"[0-9A-Za-zÄÖÜäöüß]", z) and not re.fullmatch(r"(?:#\S+\s*)+", z)]
    if not zeilen:
        raise ValueError("Es wurde kein Text eingefügt.")
    portionen = re.search(r"(\d+)\s*(?:Portion(?:en)?|Person(?:en)?|Stück\b)", roh, re.I)
    gesamt = re.search(r"(?:gesamtzeit|zubereitungszeit|dauer|zeit)\W{0,4}(?:ca\.?\s*)?(\d+)\s*min", roh, re.I)
    zeilen = _verbinde_mengen(zeilen)
    titel, zutaten, schritte, teil, gruppe = "", [], [], None, ""
    kcal = re.search(r"(\d{2,4})\s*kcal", roh, re.I)
    if not gesamt:
        gesamt = next((t for z in zeilen if (t := re.fullmatch(r"\W*(\d{1,3})\s*min(?:\.|uten)?", z, re.I))), None)
    zeilen = [z for z in zeilen if not re.fullmatch(r"\W*\d+\s*(?:min(?:\.|uten)?|kcal)", z, re.I)]
    for zeile in zeilen:
        if KOPF_Z.match(zeile) and (len(zeile) < 60):
            teil = "z"
            continue
        if KOPF_S.match(zeile) and teil:
            teil = "s"
            continue
        blank = re.sub(r"^[\s•·▪▢☐*✔✅–—-]+", "", zeile)
        nummer = re.match(r"^\s*(?:(?:schritt|step)\s*\d+\s*[.):]?|\d+\s*[.)]|\d️?⃣)\s+(?=\D)", zeile, re.I)
        ist_zutat = not nummer and MENGE.match(blank) and len(blank) < 110 and not re.match(r"^\d+\s*(?:portion|person|min|std|stunde)", blank, re.I)
        if not titel:
            if not ist_zutat:
                titel = re.sub(r"^[^\w„\"]+|[^\w)!?“\"]+$", "", re.sub(r"[*_]{2}", "", zeile))[:160]
                continue
            titel = "Neues Rezept"
        if re.match(r"^\W*(?:für\s+)?\d+\s*(?:portion|person)", zeile, re.I) and len(zeile) < 40:
            continue
        if nummer:
            teil = "s"
            schritte.append(zeile[nummer.end():].strip())
        elif teil == "s":
            if len(zeile) < 45 and zeile.endswith(":"):
                gruppe = zeile.rstrip(": ")
            else:
                schritte.append({"text": blank, "titel": gruppe} if gruppe else blank)
                gruppe = ""
        elif ist_zutat or (teil == "z" and len(blank) < 70 and not zeile.endswith(":")):
            zutaten.append(blank)
        elif teil is None and zutaten and len(blank) > 40:
            teil = "s"
            schritte.append(blank)
    if len(schritte) == 1 and isinstance(schritte[0], str) and len(schritte[0]) > 350:
        saetze, block = re.split(r"(?<=[.!])\s+(?=[A-ZÄÖÜ])", schritte[0]), []
        schritte = []
        for satz in saetze:
            block.append(satz)
            if len(" ".join(block)) > 160:
                schritte.append(" ".join(block))
                block = []
        if block:
            schritte.append(" ".join(block))
    if not zutaten and not schritte:
        raise ValueError("Im Text wurden weder Zutaten noch Schritte erkannt.")
    return pruefe({"titel": titel, "portionen": portionen[1] if portionen else None, "zeit": gesamt[1] if gesamt else None, "kcal": kcal[1] if kcal else None,
                   "zutaten": zutaten, "schritte": schritte, "quelle": quelle})
