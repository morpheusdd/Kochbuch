"""Gemeinsamer Speicher: Rezepte, Ordner und Merkliste liegen in Home Assistant."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from datetime import date, timedelta
from pathlib import Path
import re
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EREIGNIS_PLAN, MAX_BILD, SIGNAL
from .rezept import pruefe, text, zahl

BILD_ID = re.compile(r"^[0-9a-f]{32}\.(?:jpg|png|webp)$")
STANDARD_ORDNER = ["Abendessen", "Brot & Brötchen", "Eis", "Frühstück"]


def bildart(daten: bytes) -> str | None:
    """Dateiendung anhand des Inhalts, nicht anhand des Namens."""
    if daten[:3] == b"\xff\xd8\xff":
        return "jpg"
    if daten[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if daten[:4] == b"RIFF" and daten[8:12] == b"WEBP":
        return "webp"
    return None


def gleich(titel: str) -> str:
    """Gerichtename zum Vergleichen, ohne Groß/Klein und unsichtbare Zeichen."""
    return " ".join(re.sub(r"[\ufeff\u200b\u00ad]", "", str(titel or "")).casefold().split())


def _plan_ansicht(daten: dict, von: str = "", bis: str = "9999") -> dict:
    fertig = {}
    for tag, eintrag in daten["plan"].items():
        if von <= tag <= bis:
            rezept = daten["rezepte"].get(eintrag["rezept"])
            fertig[tag] = {"rezept": rezept["id"] if rezept else "", "titel": rezept["titel"] if rezept else eintrag["titel"], "portionen": eintrag["portionen"]}
    return fertig


class Speicher:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, DOMAIN)
        self.lock = asyncio.Lock()
        self.ordner_bilder = Path(hass.config.path(DOMAIN, "bilder"))
        self.daten = {"rezepte": {}, "ordner": list(STANDARD_ORDNER), "merkliste": [], "papierkorb": [],
                      "plan": {}, "personen": 4, "abneigungen": [], "vorlieben": [], "ideen": [], "abgelehnt": [], "gesehen": [], "ideen_vorher": [], "erledigt": [], "extra": [],
                      "filter_aus": [], "filter_dazu": [], "filiale": None, "uebertragen": {}}
        self.angebote_store = Store(hass, 1, f"{DOMAIN}_angebote")
        self.sucht = False
        self.angebote = {"filiale": "", "stand": "", "fehler": "", "liste": []}

    async def laden(self) -> None:
        gespeichert = await self.store.async_load()
        if isinstance(gespeichert, dict):
            self.daten.update(gespeichert)
        angebote = await self.angebote_store.async_load()
        if isinstance(angebote, dict):
            self.angebote.update(angebote)
        await self.hass.async_add_executor_job(lambda: self.ordner_bilder.mkdir(parents=True, exist_ok=True))

    def ansicht(self) -> dict:
        return {"rezepte": list(self.daten["rezepte"].values()), "ordner": self.daten["ordner"], "merkliste": self.daten["merkliste"],
                **{k: self.daten[k] for k in ("plan", "personen", "abneigungen", "vorlieben", "ideen", "erledigt", "extra", "filter_aus", "filter_dazu", "filiale", "uebertragen")},
                "abgelehnt": [{"id": a, "titel": a} if isinstance(a, str) else {"id": a["id"], "titel": a["titel"]}
                              for a in reversed(self.daten["abgelehnt"]) if not (isinstance(a, str) and a.startswith("http"))],
                "angebote_stand": self.angebote["stand"], "angebote_fehler": self.angebote["fehler"]}

    def plan_ansicht(self, von: str = "", bis: str = "9999") -> dict:
        """Belegte Tage mit dem aktuellen Namen des Rezepts."""
        return _plan_ansicht(self.daten, von, bis)

    async def _schreiben(self, neu: dict) -> None:
        await self.store.async_save(neu)
        alt, self.daten = self.daten, neu
        async_dispatcher_send(self.hass, SIGNAL)
        if _plan_ansicht(alt) != _plan_ansicht(neu):
            self.hass.bus.async_fire(EREIGNIS_PLAN)

    async def sichern(self, roh: dict) -> dict:
        """Rezept neu anlegen oder ändern."""
        sauber = pruefe(roh)
        nummer = str(roh.get("id") or "")
        bild = str(roh.get("bild") or "")
        if bild and not BILD_ID.match(bild):
            bild = ""
        async with self.lock:
            neu = deepcopy(self.daten)
            jetzt = dt_util.utcnow().isoformat()
            alt = neu["rezepte"].get(nummer)
            if nummer and alt is None:
                raise ValueError("Dieses Rezept gibt es nicht mehr.")
            if alt is None:
                nummer = uuid.uuid4().hex[:12]
            eintrag = {**sauber, "id": nummer, "bild": bild,
                       "erstellt": alt["erstellt"] if alt else jetzt, "geaendert": jetzt}
            neu["rezepte"][nummer] = eintrag
            for name in eintrag["ordner"]:
                if name not in neu["ordner"]:
                    neu["ordner"].append(name)
            await self._schreiben(neu)
            return eintrag

    async def aendern(self, nummer: str, felder: dict) -> dict:
        """Nur Favorit oder Notiz ändern, ohne andere Änderungen zu überschreiben."""
        async with self.lock:
            neu = deepcopy(self.daten)
            eintrag = neu["rezepte"].get(nummer)
            if eintrag is None:
                raise ValueError("Dieses Rezept gibt es nicht mehr.")
            if "favorit" in felder:
                eintrag["favorit"] = felder["favorit"] is True
            if "notiz" in felder:
                eintrag["notiz"] = text(felder["notiz"], 3000)
            await self._schreiben(neu)
            return eintrag

    async def bilder_setzen(self, zuordnung: dict) -> int:
        """Mehreren Rezepten auf einmal ein hochgeladenes Bild geben."""
        async with self.lock:
            neu, weg, anzahl = deepcopy(self.daten), [], 0
            for nummer, bild in zuordnung.items():
                eintrag = neu["rezepte"].get(nummer)
                if eintrag is None or not BILD_ID.match(str(bild or "")):
                    continue
                weg.append({"bild": eintrag["bild"]})
                eintrag["bild"] = bild
                eintrag["geaendert"] = dt_util.utcnow().isoformat()
                anzahl += 1
            if not anzahl:
                raise ValueError("Es wurde kein Foto zugeordnet.")
            await self._schreiben(neu)
        await self._bilder_aufraeumen(weg)
        return anzahl

    async def loeschen(self, nummer: str) -> None:
        """In den Papierkorb legen. Die letzten 50 bleiben wiederherstellbar."""
        async with self.lock:
            neu = deepcopy(self.daten)
            eintrag = neu["rezepte"].pop(nummer, None)
            if eintrag is None:
                raise ValueError("Dieses Rezept gibt es nicht mehr.")
            neu["papierkorb"].append(eintrag)
            weg = neu["papierkorb"][:-50]
            neu["papierkorb"] = neu["papierkorb"][-50:]
            await self._schreiben(neu)
        await self._bilder_aufraeumen(weg)

    async def _bilder_aufraeumen(self, weg: list) -> None:
        benutzt = {r.get("bild") for r in [*self.daten["rezepte"].values(), *self.daten["papierkorb"], *self.daten["ideen"], *self.daten["ideen_vorher"],
                                           *(m["idee"] for m in self.daten["merkliste"] if m.get("idee")),
                                           *(a["idee"] for a in self.daten["abgelehnt"] if isinstance(a, dict) and a.get("idee"))]}
        for alt in weg:
            if BILD_ID.match(alt.get("bild") or "") and alt["bild"] not in benutzt:
                await self.hass.async_add_executor_job(lambda n=alt["bild"]: (self.ordner_bilder / n).unlink(missing_ok=True))

    async def wiederherstellen(self, nummer: str) -> dict:
        async with self.lock:
            neu = deepcopy(self.daten)
            eintrag = next((r for r in neu["papierkorb"] if r["id"] == nummer), None)
            if eintrag is None:
                raise ValueError("Das Rezept liegt nicht mehr im Papierkorb.")
            neu["papierkorb"].remove(eintrag)
            neu["rezepte"][nummer] = eintrag
            await self._schreiben(neu)
            return eintrag

    async def ordner_setzen(self, namen: list, umbenannt: dict | None = None) -> None:
        """Ordnerliste ersetzen. Gelöschte Ordner verschwinden aus den Rezepten, die Rezepte bleiben."""
        sauber = list(dict.fromkeys(n for n in (text(x, 60).replace("\n", " ") for x in namen[:60]) if n))
        umbenannt = {str(a): text(b, 60) for a, b in (umbenannt or {}).items()}
        async with self.lock:
            neu = deepcopy(self.daten)
            neu["ordner"] = sauber
            for eintrag in neu["rezepte"].values():
                eintrag["ordner"] = [n for n in dict.fromkeys(umbenannt.get(o, o) for o in eintrag["ordner"]) if n in sauber]
            await self._schreiben(neu)

    async def merken(self, url: str, titel: str = "", grund: str = "") -> dict:
        async with self.lock:
            neu = deepcopy(self.daten)
            vorhanden = next((m for m in neu["merkliste"] if m["url"] == url), None)
            if vorhanden:
                return vorhanden
            eintrag = {"id": uuid.uuid4().hex[:12], "url": url[:1500], "titel": text(titel, 160), "grund": text(grund, 300),
                       "erstellt": dt_util.utcnow().isoformat()}
            neu["merkliste"] = [*neu["merkliste"], eintrag][-200:]
            await self._schreiben(neu)
            return eintrag

    async def vergessen(self, nummer: str) -> None:
        async with self.lock:
            neu = deepcopy(self.daten)
            weg = [m["idee"] for m in neu["merkliste"] if m["id"] == nummer and m.get("idee")]
            neu["merkliste"] = [m for m in neu["merkliste"] if m["id"] != nummer]
            await self._schreiben(neu)
        await self._bilder_aufraeumen(weg)

    async def idee_merken(self, nummer: str) -> None:
        """Einen Vorschlag samt Rezept auf die Merkliste legen."""
        async with self.lock:
            neu = deepcopy(self.daten)
            idee = next((i for i in neu["ideen"] if i["id"] == nummer), None)
            if idee is None:
                raise ValueError("Diesen Vorschlag gibt es nicht mehr.")
            neu["ideen"].remove(idee)
            neu["merkliste"].append({"id": idee["id"], "url": idee["quelle"], "titel": idee["titel"], "grund": idee["grund"],
                                     "erstellt": dt_util.utcnow().isoformat(), "idee": idee})
            await self._schreiben(neu)

    async def planen(self, eintraege: dict) -> None:
        """Tage setzen oder leeren: {"2026-12-24": {"rezept": id, "portionen": 4}} oder {"2026-12-24": None}."""
        async with self.lock:
            neu = deepcopy(self.daten)
            for tag, wert in list(eintraege.items())[:60]:
                date.fromisoformat(tag)
                if not wert:
                    neu["plan"].pop(tag, None)
                    continue
                rezept = neu["rezepte"].get(str(wert.get("rezept") or ""))
                titel = rezept["titel"] if rezept else text(wert.get("titel"), 160).replace("\n", " ")
                if not titel:
                    raise ValueError("Dieses Rezept gibt es nicht mehr.")
                neu["plan"][tag] = {"rezept": rezept["id"] if rezept else "", "titel": titel,
                                    "portionen": zahl(wert.get("portionen"), .5, 100) or neu["personen"]}
            grenze = (dt_util.now().date() - timedelta(days=1100)).isoformat()
            neu["plan"] = {t: w for t, w in sorted(neu["plan"].items()) if t >= grenze}
            await self._schreiben(neu)

    async def plan_von_aussen(self, eintraege: dict) -> None:
        """Änderungen aus dem Family Hub. Dort gibt es nur Namen, deshalb hier Rezept und Portionen dazu suchen."""
        d, fertig = self.daten, {}
        namen = {gleich(r["titel"]): r["id"] for r in reversed(list(d["rezepte"].values()))}
        vorher = [d["plan"][t] for t in eintraege if t in d["plan"]]
        for tag, wert in eintraege.items():
            if not wert or not gleich(wert.get("titel")):
                fertig[tag] = None
                continue
            name = gleich(wert["titel"])
            rezept = d["rezepte"].get(str(wert.get("rezept") or ""))
            nummer = rezept["id"] if rezept and gleich(rezept["titel"]) == name else namen.get(name, "")
            # Beim Verschieben und Tauschen wandern die Portionen mit dem Gericht.
            alt = next((e for e in vorher if (e["rezept"] == nummer if nummer else not e["rezept"] and gleich(e["titel"]) == name)), None)
            fertig[tag] = {"rezept": nummer, "titel": wert["titel"], "portionen": alt["portionen"] if alt else d["personen"]}
        tage = list(fertig.items())
        for i in range(0, len(tage), 50):
            await self.planen(dict(tage[i:i + 50]))

    async def einstellen(self, felder: dict) -> None:
        async with self.lock:
            neu = deepcopy(self.daten)
            if "personen" in felder:
                neu["personen"] = zahl(felder["personen"], 1, 50) or 4
            for feld in ("abneigungen", "vorlieben", "filter_aus", "filter_dazu"):
                if feld in felder:
                    neu[feld] = list(dict.fromkeys(n for n in (text(x, 80) for x in list(felder[feld])[:200]) if n))
            await self._schreiben(neu)

    async def filiale_setzen(self, filiale: dict | None) -> None:
        async with self.lock:
            neu = deepcopy(self.daten)
            neu["filiale"] = {k: text(filiale.get(k), 120) for k in ("id", "name", "ort")} if filiale else None
            if filiale and not re.fullmatch(r"[A-Z]{2}\d{3,6}", neu["filiale"]["id"]):
                raise ValueError("Unbekannte Filiale.")
            self.angebote = {"filiale": "", "stand": "", "fehler": "", "liste": []}
            await self._schreiben(neu)

    async def angebote_setzen(self, filiale: str, liste: list | None, fehler: str = "") -> None:
        """Bei einem Fehler bleiben die letzten Angebote stehen; abgelaufene blendet die Oberfläche aus."""
        if not self.daten["filiale"] or self.daten["filiale"]["id"] != filiale:
            return
        if liste is not None:
            self.angebote = {"filiale": filiale, "stand": dt_util.utcnow().isoformat(), "fehler": "", "liste": liste}
        else:
            self.angebote = {**self.angebote, "fehler": fehler}
        await self.angebote_store.async_save(self.angebote)
        async_dispatcher_send(self.hass, SIGNAL)

    async def haken(self, schluessel: str, an: bool) -> None:
        async with self.lock:
            neu = deepcopy(self.daten)
            neu["erledigt"] = [s for s in neu["erledigt"] if s != schluessel]
            if an:
                neu["erledigt"] = [*neu["erledigt"], str(schluessel)[:300]][-800:]
            await self._schreiben(neu)

    async def uebertragen(self, eintraege: dict) -> None:
        """Merken, welche Mengen schon auf der To-do-Liste stehen, damit nichts doppelt gezählt wird."""
        async with self.lock:
            neu = deepcopy(self.daten)
            for schluessel, mengen in eintraege.items():
                neu["uebertragen"].pop(str(schluessel)[:300], None)
                neu["uebertragen"][str(schluessel)[:300]] = {str(u)[:20]: float(a) for u, a in dict(mengen).items()}
            neu["uebertragen"] = dict(list(neu["uebertragen"].items())[-800:])
            await self._schreiben(neu)

    async def extra(self, name: str, weg: bool = False) -> None:
        name = text(name, 120).replace("\n", " ")
        async with self.lock:
            neu = deepcopy(self.daten)
            neu["extra"] = [e for e in neu["extra"] if e != name]
            if name and not weg:
                neu["extra"] = [*neu["extra"], name][-200:]
            neu["erledigt"] = [s for s in neu["erledigt"] if s != "+" + name]
            neu["uebertragen"].pop("+" + name, None)
            await self._schreiben(neu)

    async def ideen_setzen(self, ideen: list, ergaenzen: bool = False) -> int:
        """Neue Vorschläge ersetzen die alten oder kommen dazu, zusammen höchstens zwölf. Abgelehntes, Vorhandenes und ungeliebte Zutaten fallen heraus."""
        async with self.lock:
            neu = deepcopy(self.daten)
            alte, liste = neu["ideen"], list(neu["ideen"]) if ergaenzen else []
            vorher = len(liste)
            bekannt = {i[k].casefold() if k == "titel" else i[k] for i in liste for k in ("titel", "quelle")} - {""}
            bekannt |= {r["titel"].casefold() for r in neu["rezepte"].values()} | {r["quelle"] for r in neu["rezepte"].values() if r["quelle"]}
            for a in neu["abgelehnt"]:
                bekannt |= {a} if isinstance(a, str) else {a["titel"].casefold(), a["quelle"]} - {""}
            for roh in ideen[:12]:
                eintrag = pruefe(roh)
                worte = [w.casefold() for z in eintrag["zutaten"] for w in re.split(r"[^\wäöüß]+", z["name"])]
                if eintrag["titel"].casefold() in bekannt or (eintrag["quelle"] and eintrag["quelle"] in bekannt) \
                        or any(w.startswith(a.casefold()) for a in neu["abneigungen"] for w in worte):
                    continue
                bild = str(roh.get("bild") or "")
                liste.append({**eintrag, "id": uuid.uuid4().hex[:12], "bild": bild if BILD_ID.match(bild) else "", "grund": text(roh.get("grund"), 160)})
            neu["ideen"] = liste = liste[:12]
            await self._schreiben(neu)
        await self._bilder_aufraeumen(alte)
        return len(liste) - vorher

    def bekannt(self) -> set:
        """Titel und Links, die nicht noch einmal vorgeschlagen werden sollen."""
        d = self.daten
        eintraege = [*d["rezepte"].values(), *d["ideen"], *(a for a in d["abgelehnt"] if isinstance(a, dict)),
                     *({"titel": m["titel"], "quelle": m["url"]} for m in d["merkliste"])]
        return ({e["titel"].casefold() for e in eintraege} | {e["quelle"] for e in eintraege} | {a for a in d["abgelehnt"] if isinstance(a, str)} | set(d["gesehen"])) - {""}

    def schmeckt(self, rezept: dict) -> bool:
        worte = [w.casefold() for z in rezept["zutaten"] for w in re.split(r"[^\wäöüß]+", z["name"])]
        return not any(w.startswith(a.casefold()) for a in self.daten["abneigungen"] for w in worte)

    async def ideen_tauschen(self, ideen: list) -> int:
        """Alle Vorschläge gegen neue tauschen. Die alten bleiben für „Rückgängig“ liegen."""
        async with self.lock:
            neu = deepcopy(self.daten)
            weg, neu["ideen_vorher"] = neu["ideen_vorher"], neu["ideen"]
            neu["gesehen"] = [*neu["gesehen"], *(x for i in neu["ideen"] for x in (i["titel"].casefold(), i["quelle"]) if x)][-600:]
            neu["ideen"] = [{**pruefe(i), "id": uuid.uuid4().hex[:12], "bild": i.get("bild") if BILD_ID.match(str(i.get("bild") or "")) else "",
                             "grund": text(i.get("grund"), 160)} for i in ideen]
            await self._schreiben(neu)
        await self._bilder_aufraeumen(weg)
        return len(ideen)

    async def ideen_zurueck(self) -> None:
        async with self.lock:
            neu = deepcopy(self.daten)
            if not neu["ideen_vorher"]:
                raise ValueError("Es gibt keine vorherigen Vorschläge mehr.")
            weg, neu["ideen"], neu["ideen_vorher"] = neu["ideen"], neu["ideen_vorher"], []
            await self._schreiben(neu)
        await self._bilder_aufraeumen(weg)

    async def idee_uebernehmen(self, nummer: str) -> dict:
        idee = next((i for i in [*self.daten["ideen"], *(m["idee"] for m in self.daten["merkliste"] if m.get("idee"))] if i["id"] == nummer), None)
        if idee is None:
            raise ValueError("Diesen Vorschlag gibt es nicht mehr.")
        eintrag = await self.sichern({k: v for k, v in idee.items() if k not in ("id", "grund")})
        async with self.lock:
            neu = deepcopy(self.daten)
            neu["ideen"] = [i for i in neu["ideen"] if i["id"] != nummer]
            neu["merkliste"] = [m for m in neu["merkliste"] if m["id"] != nummer]
            await self._schreiben(neu)
        return eintrag

    async def idee_ablehnen(self, nummer: str) -> None:
        async with self.lock:
            neu = deepcopy(self.daten)
            weg = [i for i in neu["ideen"] if i["id"] == nummer]
            neu["ideen"] = [i for i in neu["ideen"] if i["id"] != nummer]
            for idee in weg:
                neu["abgelehnt"] = [*neu["abgelehnt"], {"id": idee["id"], "titel": idee["titel"], "quelle": idee["quelle"], "idee": idee}][-300:]
            # Die letzten 30 bleiben vollständig, damit man sie zurückholen kann. Von älteren genügt der Name.
            for alt in neu["abgelehnt"][:-30]:
                if isinstance(alt, dict) and alt.get("idee"):
                    weg.append(alt.pop("idee"))
            await self._schreiben(neu)
        await self._bilder_aufraeumen(weg)

    async def idee_erlauben(self, nummer: str) -> bool:
        """Ablehnung zurücknehmen. True, wenn der Vorschlag gleich wieder bei den Ideen steht."""
        async with self.lock:
            neu = deepcopy(self.daten)
            eintrag = next((a for a in neu["abgelehnt"] if (a if isinstance(a, str) else a["id"]) == nummer), None)
            if eintrag is None:
                raise ValueError("Das Gericht steht nicht mehr auf der Liste.")
            neu["abgelehnt"].remove(eintrag)
            idee = eintrag.get("idee") if isinstance(eintrag, dict) else None
            if idee:
                neu["ideen"].append(idee)
            await self._schreiben(neu)
        return bool(idee)

    async def bild_sichern(self, daten: bytes) -> str:
        art = bildart(daten)
        if art is None:
            raise ValueError("Bitte ein Bild als JPG, PNG oder WebP verwenden.")
        if len(daten) > MAX_BILD:
            raise ValueError("Das Bild ist zu groß.")
        name = f"{uuid.uuid4().hex}.{art}"
        await self.hass.async_add_executor_job((self.ordner_bilder / name).write_bytes, daten)
        return name
