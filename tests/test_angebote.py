"""Aufbau der Kaufland-Seite, nachgestellt."""
import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "kochbuch"))
import angebote as a

DATEN = {"component": "OfferTemplate", "props": {"offerData": {"cycles": [{"categories": [
    {"displayName": "Fleisch, Geflügel, Wurst", "offers": [
        {"title": "K-WERTSCHÄTZE", "subtitle": "Rinderhackfleisch vom Jungbullen", "price": 1.19, "formattedOldPrice": "1.59", "unit": "je 100 g", "dateFrom": "2026-12-21", "dateTo": "2026-12-24"},
        {"title": "Ohne Preis", "dateFrom": "2026-12-21", "dateTo": "2026-12-24"}]},
    {"displayName": "Topartikel", "offers": [
        {"title": "K-WERTSCHÄTZE", "subtitle": "Rinderhackfleisch vom Jungbullen", "price": 1.19, "dateFrom": "2026-12-21", "dateTo": "2026-12-24"},
        {"title": "Dtsch. Möhren {frisch}", "formattedPrice": "0,99", "salesFrom": "2026-12-28", "dateFrom": "2026-12-21", "dateTo": "2027-01-02"}]},
    {"displayName": "Drogerie, Tiernahrung", "offers": [{"title": "Seife", "price": 1, "dateTo": "2026-12-24"}]}]}]}}}


class Angebote(unittest.TestCase):
    def test_lesen(self):
        html = "<script>window.SSR['x'] = {\"component\":\"Other\"};window.SSR['y'] = " + json.dumps(DATEN) + ";</script>"
        l = a.lies_angebote(html)
        self.assertEqual([(x["a"], x["p"], x["alt"], x["von"]) for x in l],
                         [("Rinderhackfleisch vom Jungbullen", 1.19, 1.59, "2026-12-21"), ("Dtsch. Möhren {frisch}", .99, None, "2026-12-28")])

    def test_naechste_woche(self):
        o = lambda t, s="": {"title": t, "subtitle": s, "price": 2, "dateFrom": "2026-12-28", "dateTo": "2027-01-02"}
        d = {"component": "OfferTemplate", "props": {"offerData": {"cycles": [{"categories": [{"displayName": "Nächste Woche", "offers": [
            o("IGLO", "Fischstäbchen"), o("K-PURLAND", "Rinderhackfleisch"), o("Dtsch. Speisekartoffeln"), o("BARILLA", "Pasta"),
            o("WECO", "Raketen »Dimension«"), o("Salatschüssel"), o("SILVERCREST® Raclette-Grill"), o("Weihnachtsstern"), o("Partycontainer")]}]}]}}}
        l = a.lies_angebote("<script>window.SSR['y'] = " + json.dumps(d) + "</script>")
        self.assertEqual([(x["a"], x["g"][:5]) for x in l], [("Fischstäbchen", "Tiefk"), ("Rinderhackfleisch", "Fleis"), ("Dtsch. Speisekartoffeln", "Obst,"), ("Pasta", "Grund")])

    def test_kaputt(self):
        with self.assertRaises(ValueError):
            a.lies_angebote("<html>Wartung</html>")

    def test_filialen(self):
        roh = json.dumps([{"n": "DE1234", "cn": "Kaufland Musterstadt", "sn": "Weg 1", "pc": "01234", "t": "Musterstadt"}, {"n": "DE9", "cn": "x", "t": "Musterstadt"}, {"n": "DE5678", "t": "Anderswo"}])
        self.assertEqual(a.lies_filialen(roh, "muster"), [{"id": "DE1234", "name": "Kaufland Musterstadt", "ort": "Weg 1, 01234 Musterstadt"}])
        self.assertEqual(a.lies_filialen(roh, ""), [])


if __name__ == "__main__":
    unittest.main()
