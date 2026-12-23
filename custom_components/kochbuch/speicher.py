"""Gemeinsamer Speicher: Rezepte, Ordner und Merkliste liegen in Home Assistant."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from pathlib import Path
import re
import uuid

from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, MAX_BILD, SIGNAL
from .rezept import pruefe, text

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


class Speicher:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, DOMAIN)
        self.lock = asyncio.Lock()
        self.ordner_bilder = Path(hass.config.path(DOMAIN, "bilder"))
        self.daten = {"rezepte": {}, "ordner": list(STANDARD_ORDNER), "merkliste": [], "papierkorb": []}

    async def laden(self) -> None:
        gespeichert = await self.store.async_load()
        if isinstance(gespeichert, dict):
            self.daten.update(gespeichert)
        await self.hass.async_add_executor_job(lambda: self.ordner_bilder.mkdir(parents=True, exist_ok=True))

    def ansicht(self) -> dict:
        return {"rezepte": list(self.daten["rezepte"].values()), "ordner": self.daten["ordner"], "merkliste": self.daten["merkliste"]}

    async def _schreiben(self, neu: dict) -> None:
        await self.store.async_save(neu)
        self.daten = neu
        async_dispatcher_send(self.hass, SIGNAL)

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
        benutzt = {r.get("bild") for r in [*self.daten["rezepte"].values(), *self.daten["papierkorb"]]}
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
            neu["merkliste"] = [m for m in neu["merkliste"] if m["id"] != nummer]
            await self._schreiben(neu)

    async def bild_sichern(self, daten: bytes) -> str:
        art = bildart(daten)
        if art is None:
            raise ValueError("Bitte ein Bild als JPG, PNG oder WebP verwenden.")
        if len(daten) > MAX_BILD:
            raise ValueError("Das Bild ist zu groß.")
        name = f"{uuid.uuid4().hex}.{art}"
        await self.hass.async_add_executor_job((self.ordner_bilder / name).write_bytes, daten)
        return name
