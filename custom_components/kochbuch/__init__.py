"""Kochbuch: gemeinsame Rezeptsammlung mit Kochmodus für Home Assistant."""
from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from pathlib import Path
import re

from aiohttp import web
import voluptuous as vol

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, ServiceCall, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.util import dt as dt_util

from .const import DOMAIN, EREIGNIS_PLAN, MAX_BILD, SIGNAL, VERSION
from .netz import KeinRezept, angebote_von, bild_von, filialen_von, finde_link, rezept_von, vorschlaege_von
from .rezept import aus_text
from .speicher import BILD_ID, Speicher

_LOGGER = logging.getLogger(__name__)
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
FRONTEND = Path(__file__).parent / "frontend"

LISTE = vol.All(cv.ensure_list, [cv.string])
REZEPT_SCHEMA = vol.Schema({
    vol.Required("titel"): cv.string,
    vol.Optional("portionen"): vol.Coerce(float),
    vol.Optional("zeit"): vol.Coerce(int),
    vol.Optional("kcal"): vol.Coerce(int),
    vol.Optional("zutaten"): vol.All(cv.ensure_list, [vol.Any(cv.string, dict)]),
    vol.Optional("schritte"): vol.All(cv.ensure_list, [vol.Any(cv.string, dict)]),
    vol.Optional("ordner"): LISTE,
    vol.Optional("mahlzeit"): LISTE,
    vol.Optional("ernaehrung"): LISTE,
    vol.Optional("kategorie"): LISTE,
    vol.Optional("eigenschaften"): LISTE,
    vol.Optional("quelle"): cv.string,
    vol.Optional("notiz"): cv.string,
    vol.Optional("bild_url"): cv.string,
})
IDEEN_SCHEMA = vol.Schema({vol.Required("ideen"): vol.All(cv.ensure_list, [dict]), vol.Optional("ergaenzen", default=False): cv.boolean})
PLAN_SCHEMA = vol.Schema({vol.Optional("von"): cv.date, vol.Optional("tage", default=7): vol.All(vol.Coerce(int), vol.Range(min=1, max=60))})
PLAN_SETZEN_SCHEMA = vol.Schema({vol.Required("eintraege"): dict})
LINK_SCHEMA = vol.Schema({vol.Required("url"): cv.string})


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Teile registrieren, die sich nicht wieder abmelden lassen."""
    hass.http.register_view(OberflaecheView())
    hass.http.register_view(BildView())
    hass.http.register_view(HochladenView())
    for befehl in (ws_daten, ws_abo, ws_aktion):
        websocket_api.async_register_command(hass, befehl)

    async def rezept_anlegen(call: ServiceCall) -> dict:
        try:
            eintrag = await sichern_mit_bild(hass, _speicher(hass), dict(call.data))
        except ValueError as fehler:
            raise HomeAssistantError(str(fehler)) from fehler
        return {"id": eintrag["id"], "titel": eintrag["titel"], "pfad": f"/kochbuch/rezept/{eintrag['id']}",
                "zutaten": len(eintrag["zutaten"]), "schritte": len(eintrag["schritte"]), "bild": bool(eintrag["bild"])}

    async def link_speichern(call: ServiceCall) -> dict:
        try:
            return await link_uebernehmen(hass, _speicher(hass), call.data["url"])
        except ValueError as fehler:
            raise HomeAssistantError(str(fehler)) from fehler

    hass.services.async_register(DOMAIN, "rezept_anlegen", rezept_anlegen, REZEPT_SCHEMA, SupportsResponse.OPTIONAL)
    async def ideen_setzen(call: ServiceCall) -> dict:
        """Wöchentliche Vorschläge eintragen, zum Beispiel durch Claude."""
        speicher, ideen = _speicher(hass), []
        for roh in call.data["ideen"][:12]:
            ideen.append(await mit_bild(hass, speicher, dict(roh)))
        try:
            return {"eingetragen": await speicher.ideen_setzen(ideen, call.data["ergaenzen"])}
        except ValueError as fehler:
            raise HomeAssistantError(str(fehler)) from fehler

    async def plan_lesen(call: ServiceCall) -> dict:
        """Geplante Gerichte je Tag mit Direktlink, etwa für den Family Hub."""
        speicher = _speicher(hass)
        start = call.data.get("von") or dt_util.now().date()
        tage = []
        for i in range(call.data["tage"]):
            tag = (start + timedelta(days=i)).isoformat()
            eintrag = speicher.daten["plan"].get(tag)
            rezept = speicher.daten["rezepte"].get(eintrag["rezept"]) if eintrag else None
            tage.append({"datum": tag, "titel": rezept["titel"] if rezept else eintrag["titel"] if eintrag else "",
                         "portionen": eintrag["portionen"] if eintrag else None,
                         "pfad": f"/kochbuch/kochen/{rezept['id']}" if rezept else "",
                         "bild": f"/api/kochbuch/bild/{rezept['bild']}" if rezept and rezept["bild"] else ""})
        return {"tage": tage}

    async def plan_setzen(call: ServiceCall) -> dict:
        """Tage ändern oder leeren, etwa aus dem Family Hub. Ohne Einträge nur den ganzen Plan lesen."""
        speicher = _speicher(hass)
        try:
            if call.data["eintraege"]:
                await speicher.plan_von_aussen(call.data["eintraege"])
        except (ValueError, AttributeError, TypeError) as fehler:
            raise HomeAssistantError(str(fehler)) from fehler
        return {"plan": speicher.plan_ansicht()}

    async def uebersicht(call: ServiceCall) -> dict:
        """Kurzfassung für passende Vorschläge: was es gibt, was beliebt ist und was nicht."""
        d = _speicher(hass).daten
        return {"rezepte": [{k: r[k] for k in ("id", "titel", "zeit", "favorit", "ordner", "mahlzeit", "ernaehrung", "kategorie", "quelle")} for r in d["rezepte"].values()],
                "plan": d["plan"], "personen": d["personen"], "abneigungen": d["abneigungen"], "vorlieben": d["vorlieben"], "filiale": d["filiale"],
                "angebote": [f"{a['t']} {a['p']} EUR {a['e']} ({a['von']} bis {a['bis']})" for a in _speicher(hass).angebote["liste"] if re.search(r"fleisch|gefl|fisch|gem|molkerei", a["g"], re.I)][:250],
                "abgelehnt": [a if isinstance(a, str) else a["titel"] for a in d["abgelehnt"]],
                "ideen": [i["titel"] for i in d["ideen"]], "merkliste": [{k: m[k] for k in ("url", "titel", "grund")} for m in d["merkliste"]]}

    hass.services.async_register(DOMAIN, "ideen_setzen", ideen_setzen, IDEEN_SCHEMA, SupportsResponse.OPTIONAL)
    async def geschmack_setzen(call: ServiceCall) -> dict:
        """Was die Familie gern isst und was nicht. Nicht genannte Listen bleiben, wie sie sind."""
        speicher = _speicher(hass)
        await speicher.einstellen(dict(call.data))
        return {k: speicher.daten[k] for k in ("vorlieben", "abneigungen")}

    hass.services.async_register(DOMAIN, "geschmack_setzen", geschmack_setzen,
                                 vol.Schema({vol.Optional(k): vol.All(cv.ensure_list, [cv.string]) for k in ("vorlieben", "abneigungen")}), SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "plan_lesen", plan_lesen, PLAN_SCHEMA, SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "plan_setzen", plan_setzen, PLAN_SETZEN_SCHEMA, SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "uebersicht", uebersicht, vol.Schema({}), SupportsResponse.ONLY)
    hass.services.async_register(DOMAIN, "link_speichern", link_speichern, LINK_SCHEMA, SupportsResponse.OPTIONAL)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    speicher = Speicher(hass)
    await speicher.laden()
    hass.data[DOMAIN] = speicher

    async def geteilt(event: Event) -> None:
        """„Teilen“ in der Home-Assistant-App: Link direkt übernehmen."""
        link = finde_link(event.data.get("url")) or finde_link(event.data.get("text"))
        if not link:
            return
        try:
            await link_uebernehmen(hass, speicher, link)
        except ValueError as fehler:
            await speicher.merken(link, str(event.data.get("subject") or ""), str(fehler))

    entry.async_on_unload(hass.bus.async_listen("mobile_app.share", geteilt))

    async def auffrischen(_jetzt=None) -> None:
        stand = dt_util.parse_datetime(speicher.angebote["stand"]) if speicher.angebote["stand"] else None
        # Angebote aus der Zeit vor den Bildern gleich neu laden.
        alt = any("b" not in a for a in speicher.angebote["liste"])
        if alt or stand is None or dt_util.utcnow() - stand > timedelta(hours=10):
            await angebote_holen(hass, speicher)

    # Zweimal am Tag reicht. Nach dem Start kurz warten, damit Home Assistant in Ruhe hochfährt.
    entry.async_on_unload(async_call_later(hass, 90, auffrischen))
    entry.async_on_unload(async_track_time_interval(hass, auffrischen, timedelta(hours=12)))
    await panel_custom.async_register_panel(
        hass, frontend_url_path=DOMAIN, webcomponent_name="kochbuch-panel",
        sidebar_title="Kochbuch", sidebar_icon="mdi:chef-hat",
        module_url=f"/kochbuch-oberflaeche/kochbuch.js?v={VERSION}",
        embed_iframe=False, require_admin=False,
    )
    # Der Family Hub gleicht seinen Essensplan ab, sobald das Kochbuch bereit ist.
    hass.bus.async_fire(EREIGNIS_PLAN)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    frontend.async_remove_panel(hass, DOMAIN)
    hass.data.pop(DOMAIN, None)
    return True


def _speicher(hass: HomeAssistant) -> Speicher:
    speicher = hass.data.get(DOMAIN)
    if speicher is None:
        raise HomeAssistantError("Kochbuch ist nicht geladen.")
    return speicher


async def mit_bild(hass: HomeAssistant, speicher: Speicher, roh: dict) -> dict:
    """Ein Bild aus dem Netz lokal ablegen. Klappt das nicht, bleibt das Rezept ohne Bild."""
    adresse = str(roh.pop("bild_url", "") or "")
    if adresse and not roh.get("bild"):
        try:
            roh["bild"] = await speicher.bild_sichern(await bild_von(hass, adresse))
        except ValueError as fehler:
            _LOGGER.info("Bild nicht übernommen: %s", fehler)
    return roh


async def sichern_mit_bild(hass: HomeAssistant, speicher: Speicher, roh: dict) -> dict:
    return await speicher.sichern(await mit_bild(hass, speicher, roh))


async def angebote_holen(hass: HomeAssistant, speicher: Speicher) -> str:
    """Angebote der gewählten Filiale laden. Gibt im Fehlerfall die Meldung zurück."""
    filiale = speicher.daten["filiale"]
    if not filiale:
        return ""
    try:
        liste = await angebote_von(hass, filiale["id"])
    except ValueError as fehler:
        _LOGGER.info("Angebote nicht geladen: %s", fehler)
        await speicher.angebote_setzen(filiale["id"], None, str(fehler))
        return str(fehler)
    await speicher.angebote_setzen(filiale["id"], liste)
    return ""


async def vorschlaege_holen(hass: HomeAssistant, speicher: Speicher, wunsch: str) -> int:
    """Auf Knopfdruck neue Vorschläge suchen und die alten ersetzen."""
    if speicher.sucht:
        raise ValueError("Es wird schon nach neuen Vorschlägen gesucht.")
    speicher.sucht = True
    try:
        heute = dt_util.now().date().isoformat()
        angebote = [a["t"] for a in speicher.angebote["liste"] if a["bis"] >= heute]
        funde = await vorschlaege_von(hass, speicher.daten["vorlieben"], angebote, speicher.bekannt(), wunsch, speicher.schmeckt)
        if not funde:
            raise ValueError(f"Zu „{wunsch}“ wurde nichts Neues gefunden. Probiert ein anderes Stichwort." if wunsch else "Gerade wurden keine neuen Gerichte gefunden. Bitte später noch einmal versuchen.")
        ideen = await asyncio.gather(*(mit_bild(hass, speicher, {**f, "ordner": ["Abendessen"] if "Abendessen" in speicher.daten["ordner"] else []}) for f in funde))
        return await speicher.ideen_tauschen(list(ideen))
    finally:
        speicher.sucht = False


async def link_uebernehmen(hass: HomeAssistant, speicher: Speicher, eingabe: str) -> dict:
    """Rezept speichern oder den Link auf die Merkliste legen."""
    link = finde_link(eingabe)
    if not link:
        raise ValueError("Darin steckt kein Link.")
    vorhanden = next((r for r in speicher.daten["rezepte"].values() if r["quelle"] == link), None)
    if vorhanden:
        return {"gespeichert": True, "id": vorhanden["id"], "titel": vorhanden["titel"], "neu": False}
    try:
        eintrag = await sichern_mit_bild(hass, speicher, await rezept_von(hass, link))
    except KeinRezept as fehler:
        await speicher.merken(link, fehler.titel, str(fehler))
        return {"gespeichert": False, "merkliste": True, "grund": str(fehler)}
    return {"gespeichert": True, "id": eintrag["id"], "titel": eintrag["titel"], "neu": True}


@websocket_api.websocket_command({vol.Required("type"): "kochbuch/daten"})
@callback
def ws_daten(hass, connection, msg):
    speicher = hass.data.get(DOMAIN)
    if speicher is None:
        connection.send_error(msg["id"], "not_loaded", "Kochbuch ist nicht geladen.")
        return
    connection.send_result(msg["id"], speicher.ansicht())


@websocket_api.websocket_command({vol.Required("type"): "kochbuch/abo"})
@callback
def ws_abo(hass, connection, msg):
    """Andere Geräte sofort über Änderungen informieren."""
    @callback
    def melden():
        connection.send_message(websocket_api.event_message(msg["id"], {"geaendert": True}))

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL, melden)
    connection.send_result(msg["id"])


@websocket_api.websocket_command({
    vol.Required("type"): "kochbuch/aktion",
    vol.Required("aktion"): str,
    vol.Optional("daten", default={}): dict,
})
@websocket_api.async_response
async def ws_aktion(hass, connection, msg):
    speicher = hass.data.get(DOMAIN)
    if speicher is None:
        connection.send_error(msg["id"], "not_loaded", "Kochbuch ist nicht geladen.")
        return
    aktion, daten = msg["aktion"], msg["daten"]
    nummer = str(daten.get("id") or "")
    try:
        if aktion == "link":
            link = finde_link(daten.get("url"))
            if not link:
                raise ValueError("Bitte einen vollständigen Link einfügen, der mit https:// beginnt.")
            ergebnis = await rezept_von(hass, link)
        elif aktion == "text":
            ergebnis = await hass.async_add_executor_job(aus_text, daten.get("text"), finde_link(daten.get("quelle")))
        elif aktion == "sichern":
            ergebnis = await sichern_mit_bild(hass, speicher, dict(daten))
        elif aktion == "aendern":
            ergebnis = await speicher.aendern(nummer, daten)
        elif aktion == "bilder":
            ergebnis = await speicher.bilder_setzen(dict(daten.get("zuordnung") or {}))
        elif aktion == "loeschen":
            ergebnis = await speicher.loeschen(nummer)
        elif aktion == "wiederherstellen":
            ergebnis = await speicher.wiederherstellen(nummer)
        elif aktion == "ordner":
            ergebnis = await speicher.ordner_setzen(list(daten.get("namen") or []), daten.get("umbenannt"))
        elif aktion == "merken":
            link = finde_link(daten.get("url"))
            if not link:
                raise ValueError("Darin steckt kein Link.")
            ergebnis = await speicher.merken(link, str(daten.get("titel") or ""), str(daten.get("grund") or ""))
        elif aktion == "plan":
            ergebnis = await speicher.planen(dict(daten.get("eintraege") or {}))
        elif aktion == "einstellen":
            ergebnis = await speicher.einstellen(daten)
        elif aktion == "angebote":
            ergebnis = speicher.angebote
        elif aktion == "angebote_holen":
            await angebote_holen(hass, speicher)
            ergebnis = speicher.angebote
        elif aktion == "filialen":
            ergebnis = await filialen_von(hass, str(daten.get("suche") or "")[:80])
        elif aktion == "filiale":
            await speicher.filiale_setzen(daten.get("filiale"))
            await angebote_holen(hass, speicher)
            ergebnis = speicher.angebote
        elif aktion == "haken":
            ergebnis = await speicher.haken(str(daten.get("schluessel") or ""), daten.get("an") is True)
        elif aktion == "uebertragen":
            ergebnis = await speicher.uebertragen(dict(daten.get("eintraege") or {}))
        elif aktion == "extra":
            ergebnis = await speicher.extra(str(daten.get("name") or ""), daten.get("weg") is True)
        elif aktion == "ideen_holen":
            ergebnis = await vorschlaege_holen(hass, speicher, str(daten.get("wunsch") or "").strip()[:60])
        elif aktion == "ideen_zurueck":
            ergebnis = await speicher.ideen_zurueck()
        elif aktion == "idee_merken":
            ergebnis = await speicher.idee_merken(nummer)
        elif aktion == "idee_erlauben":
            ergebnis = await speicher.idee_erlauben(nummer)
        elif aktion == "idee_uebernehmen":
            ergebnis = await speicher.idee_uebernehmen(nummer)
        elif aktion == "idee_ablehnen":
            ergebnis = await speicher.idee_ablehnen(nummer)
        elif aktion == "vergessen":
            ergebnis = await speicher.vergessen(nummer)
        else:
            raise ValueError("Unbekannte Aktion.")
    except (ValueError, TypeError) as fehler:
        connection.send_error(msg["id"], "kein_rezept" if isinstance(fehler, KeinRezept) else "ungueltig", str(fehler))
        return
    connection.send_result(msg["id"], ergebnis)


class OberflaecheView(HomeAssistantView):
    """Die Oberfläche enthält keine Rezepte, deshalb ohne Anmeldung wie jede HA-Karte."""
    url = "/kochbuch-oberflaeche/{datei}"
    name = "kochbuch:oberflaeche"
    requires_auth = False

    async def get(self, request: web.Request, datei: str) -> web.StreamResponse:
        if datei != "kochbuch.js":
            raise web.HTTPNotFound
        return web.FileResponse(FRONTEND / datei, headers={"Cache-Control": "no-cache", "Content-Type": "text/javascript; charset=utf-8"})


class BildView(HomeAssistantView):
    """Bilder über eine nicht erratbare Kennung, wie bei den Profilbildern von Home Assistant."""
    url = "/api/kochbuch/bild/{name}"
    name = "api:kochbuch:bild"
    requires_auth = False

    async def get(self, request: web.Request, name: str) -> web.StreamResponse:
        speicher = request.app[KEY_HASS].data.get(DOMAIN)
        if speicher is None or not BILD_ID.match(name):
            raise web.HTTPNotFound
        pfad = speicher.ordner_bilder / name
        if not await speicher.hass.async_add_executor_job(pfad.is_file):
            raise web.HTTPNotFound
        return web.FileResponse(pfad, headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"})


class HochladenView(HomeAssistantView):
    url = "/api/kochbuch/bild"
    name = "api:kochbuch:hochladen"

    async def post(self, request: web.Request) -> web.Response:
        speicher = request.app[KEY_HASS].data.get(DOMAIN)
        if speicher is None:
            return self.json_message("Kochbuch ist nicht geladen.", 503)
        request._client_max_size = MAX_BILD + 1024  # noqa: SLF001 - wie bei anderen HA-Uploads
        try:
            return self.json({"bild": await speicher.bild_sichern(await request.read())})
        except web.HTTPRequestEntityTooLarge:
            return self.json_message("Das Bild ist zu groß.", 413)
        except ValueError as fehler:
            return self.json_message(str(fehler), 400)
