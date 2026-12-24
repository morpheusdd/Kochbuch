"""Seiten und Bilder laden. Adressen im Heimnetz sind gesperrt."""
from __future__ import annotations

import asyncio
import ipaddress
import random
import re
import socket
from urllib.parse import urljoin, urlsplit

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .angebote import FILIALEN, SEITE, lies_angebote, lies_filialen
from .const import MAX_BILD, MAX_SEITE
from .rezept import aus_html, seitentitel
from .vorschlaege import SEITEN, enthaelt, kurz, lies_treffer, such_adresse, taugt, themen

KOPF = {"User-Agent": "Mozilla/5.0 (compatible; HomeAssistant-Kochbuch)", "Accept-Language": "de-DE,de;q=0.9,en;q=0.5"}
SOZIAL = ("instagram.com", "tiktok.com", "facebook.com", "youtube.com", "youtu.be", "pinterest.de", "pinterest.com", "pin.it")


class KeinRezept(ValueError):
    """Die Seite ist erreichbar, enthält aber kein lesbares Rezept."""

    def __init__(self, meldung: str, titel: str = "") -> None:
        super().__init__(meldung)
        self.titel = titel


def finde_link(inhalt: str) -> str:
    treffer = re.search(r"https?://[^\s<>\"']+", str(inhalt or ""))
    return treffer[0].rstrip(".,;)") if treffer else ""


async def _pruefe_ziel(hass: HomeAssistant, adresse: str) -> None:
    teile = urlsplit(adresse)
    if teile.scheme not in ("http", "https") or not teile.hostname or teile.username:
        raise ValueError("Bitte einen vollständigen Link einfügen, der mit https:// beginnt.")
    try:
        treffer = await hass.async_add_executor_job(socket.getaddrinfo, teile.hostname, None)
    except (OSError, UnicodeError) as fehler:
        raise ValueError("Diese Internetadresse wurde nicht gefunden.") from fehler
    if not treffer or any(not ipaddress.ip_address(t[4][0].split("%")[0]).is_global for t in treffer):
        raise ValueError("Adressen im Heimnetz sind hier nicht erlaubt.")


async def _hole(hass: HomeAssistant, adresse: str, grenze: int, kopf: dict | None = None) -> tuple[bytes, str, str | None]:
    sitzung = async_get_clientsession(hass)
    try:
        async with asyncio.timeout(25):
            for _ in range(6):
                await _pruefe_ziel(hass, adresse)
                async with sitzung.get(adresse, headers={**KOPF, **(kopf or {})}, allow_redirects=False) as antwort:
                    if antwort.status in (301, 302, 303, 307, 308) and antwort.headers.get("Location"):
                        adresse = urljoin(adresse, antwort.headers["Location"])
                        continue
                    if antwort.status != 200:
                        raise KeinRezept(f"Die Seite lässt sich nicht auslesen (Antwort {antwort.status}).")
                    daten = bytearray()
                    async for teil in antwort.content.iter_chunked(65536):
                        daten += teil
                        if len(daten) > grenze:
                            raise ValueError("Die Datei hinter dem Link ist zu groß.")
                    return bytes(daten), adresse, antwort.charset
            raise ValueError("Der Link leitet zu oft weiter.")
    except TimeoutError as fehler:
        raise ValueError("Die Seite antwortet nicht. Bitte später noch einmal versuchen.") from fehler
    except aiohttp.ClientError as fehler:
        raise ValueError("Die Seite ist gerade nicht erreichbar.") from fehler


async def rezept_von(hass: HomeAssistant, adresse: str) -> dict:
    host = (urlsplit(adresse).hostname or "").lower()
    if any(host == s or host.endswith("." + s) for s in SOZIAL):
        raise KeinRezept("Links aus sozialen Netzwerken kann das Kochbuch noch nicht selbst auslesen. Kopiere die Beschreibung und füge sie unter „Text“ ein.")
    if host == "choosy.de" or host.endswith(".choosy.de"):
        raise KeinRezept("Choosy lässt automatisches Auslesen nicht zu. Öffne den Link im Browser, markiere und kopiere das Rezept und füge es unter „Text“ ein.")
    daten, ziel, zeichensatz = await _hole(hass, adresse, MAX_SEITE)
    try:
        html = daten.decode(zeichensatz or "utf-8", "replace")
    except LookupError:
        html = daten.decode("utf-8", "replace")
    ergebnis = await hass.async_add_executor_job(aus_html, html, ziel)
    if ergebnis is None:
        raise KeinRezept("Auf der Seite steht kein automatisch lesbares Rezept. Kopiere den Rezepttext und füge ihn unter „Text“ ein.", seitentitel(html))
    ergebnis["quelle"] = adresse if len(adresse) <= len(ziel) else ziel
    return ergebnis


async def vorschlaege_von(hass: HomeAssistant, vorlieben: list, angebote: list, bekannt: set, wunsch: str, passt, anzahl: int = 10) -> list[dict]:
    """Neue Gerichte aus den Kochblogs, gemischt nach Geschmack, Angeboten und Abwechslung."""
    bremse, belegt = asyncio.Semaphore(5), set(bekannt)

    async def suche(seite: str, wort: str) -> list:
        async with bremse:
            try:
                daten, _, _ = await _hole(hass, such_adresse(seite, wort), MAX_SEITE, {"Accept": "application/json"})
            except ValueError:
                return []
        return lies_treffer(daten.decode("utf-8", "replace"), seite)

    async def thema(wort: str, grund: str, streng: bool, wieviele: int, seiten: list) -> list[dict]:
        listen = await asyncio.gather(*(suche(s, wort) for s in seiten))
        funde = []
        for liste in listen:
            # Treffer mit dem Wort im Titel zuerst, sonst zufällig, damit jedes Mal etwas anderes kommt.
            random.shuffle(liste)
            liste.sort(key=lambda t: not enthaelt({"titel": t[1], "zutaten": []}, wort))
        for runde in range(4 if len(seiten) > 2 else 6):
            for liste in listen:
                if runde < len(liste):
                    funde.append(liste[runde])
        ergebnis = []
        for link, titel in funde:
            if len(ergebnis) >= wieviele:
                break
            if link in belegt or titel.casefold() in belegt:
                continue
            belegt.add(link)
            async with bremse:
                try:
                    rezept = await rezept_von(hass, link)
                    rezept["titel"] = kurz(rezept["titel"])
                except ValueError:
                    continue
            if not taugt(rezept) or rezept["titel"].casefold() in belegt or (streng and not enthaelt(rezept, wort)) or not passt(rezept):
                continue
            belegt.add(rezept["titel"].casefold())
            ergebnis.append({**rezept, "grund": grund})
        return ergebnis

    liste = themen(vorlieben, angebote, wunsch)
    try:
        async with asyncio.timeout(75):
            if wunsch.strip():
                gruppen = [await thema(*liste[0], anzahl, list(SEITEN))]
            else:
                gruppen = await asyncio.gather(*(thema(*t, 2, random.sample(SEITEN, 2)) for t in liste))
    except TimeoutError as fehler:
        raise ValueError("Die Rezeptseiten antworten gerade zu langsam. Bitte später noch einmal versuchen.") from fehler
    # Reihum aus jedem Thema, damit nicht zweimal dasselbe hintereinander steht.
    return [g[i] for i in range(anzahl) for g in gruppen if i < len(g)][:anzahl]


async def angebote_von(hass: HomeAssistant, filiale: str) -> list[dict]:
    daten, _, _ = await _hole(hass, SEITE, 3 * MAX_SEITE, {"Cookie": f"x-aem-variant={filiale}"})
    return await hass.async_add_executor_job(lies_angebote, daten.decode("utf-8", "replace"))


async def filialen_von(hass: HomeAssistant, suche: str) -> list[dict]:
    daten, _, _ = await _hole(hass, FILIALEN, 3 * MAX_SEITE, {"Accept": "application/json"})
    return await hass.async_add_executor_job(lies_filialen, daten.decode("utf-8", "replace"), suche)


async def bild_von(hass: HomeAssistant, adresse: str) -> bytes:
    return (await _hole(hass, adresse, MAX_BILD))[0]
