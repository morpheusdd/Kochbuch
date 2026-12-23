"""python3 -m unittest discover tests"""
import json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "kochbuch"))
import rezept as r


class Zutaten(unittest.TestCase):
    def pruef(self, zeile, menge, einheit, name, bis=None):
        self.assertEqual(r.zutat(zeile), {"menge": menge, "bis": bis, "einheit": einheit, "name": name}, zeile)

    def test_formen(self):
        self.pruef("500 g Mehl", 500, "g", "Mehl")
        self.pruef("500g Mehl", 500, "g", "Mehl")
        self.pruef("1.000 g Kartoffeln", 1000, "g", "Kartoffeln")
        self.pruef("1,5 kg Äpfel", 1.5, "kg", "Äpfel")
        self.pruef("1 ½ EL Öl", 1.5, "EL", "Öl")
        self.pruef("1 1/2 TL Salz", 1.5, "TL", "Salz")
        self.pruef("½ Bund Petersilie", .5, "Bund", "Petersilie")
        self.pruef("2-3 Möhren", 2, "", "Möhren", 3)
        self.pruef("2 bis 3 EL Zucker", 2, "EL", "Zucker", 3)
        self.pruef("1 Zwiebel(n)", 1, "", "Zwiebel")
        self.pruef("2 Zwiebel(n)", 2, "", "Zwiebeln")
        self.pruef("2 Zehe/n Knoblauch", 2, "", "Zehe/n Knoblauch")
        self.pruef("Salz und Pfeffer", None, "", "Salz und Pfeffer")
        self.pruef("• 1 Dose stückige Tomaten (400 g)", 1, "Dose", "stückige Tomaten (400 g)")
        self.pruef("3 Eier", 3, "", "Eier")
        self.pruef("1 Glas", 1, "", "Glas")
        self.pruef("ca. 200 ml Milch", 200, "ml", "Milch")

    def test_zeiten(self):
        self.assertEqual(r.dauer("PT1H30M"), 90)
        self.assertEqual(r.dauer("P0DT0H45M"), 45)
        self.assertEqual(r.schritt_minuten("Bei 180 °C 10 bis 12 Minuten backen"), 10)
        self.assertEqual(r.schritt_minuten("1 ½ Std. ruhen lassen"), 90)
        self.assertEqual(r.schritt_minuten("mindestens 2 Stunden kalt stellen"), 120)
        self.assertIsNone(r.schritt_minuten("mit 200 ml Milch und 3 handvoll Mehl"))

    def test_verknuepfen(self):
        z = [r.zutat(x) for x in ("500 g Hackfleisch, gemischt", "2 Zwiebeln", "1 Ei", "400 g gehackte Tomaten", "1 EL Öl", "Salz")]
        self.assertEqual(r.verknuepfe(z, "Die Zwiebel würfeln und in Öl anbraten."), [1, 4])
        self.assertEqual(r.verknuepfe(z, "Hackfleisch mit dem Ei verkneten und salzen."), [0, 2, 5])
        self.assertEqual(r.verknuepfe([r.zutat("1 kg Äpfel")], "Den Apfel reiben."), [0])
        self.assertEqual(r.verknuepfe(z, "Tomaten zugeben, dabei einrühren."), [3])


class Seiten(unittest.TestCase):
    def test_jsonld(self):
        daten = {"@context": "https://schema.org", "@graph": [{"@type": "WebPage"}, {"@type": ["Recipe"], "name": "Test &amp; Auflauf",
            "image": [{"url": "/bild.jpg"}], "recipeYield": ["4", "4 Portionen"], "prepTime": "PT15M", "cookTime": "PT30M",
            "keywords": "Vegetarisch, einfach, Auflauf", "nutrition": {"calories": "512 kcal"},
            "recipeIngredient": ["500 g Kartoffel(n)", "200 g Käse"],
            "recipeInstructions": [{"@type": "HowToSection", "itemListElement": [{"@type": "HowToStep", "text": "<p>Kartoffeln schälen.</p>"}]},
                                    {"@type": "HowToStep", "name": "Backen", "text": "Mit Käse 30 Minuten backen."}]}]}
        html = "<title>x</title><script type=\"application/ld+json\">kaputt</script><script type='application/ld+json'>" + json.dumps(daten) + "</script>"
        e = r.aus_html(html, "https://beispiel.de/rezept")
        self.assertEqual((e["titel"], e["portionen"], e["zeit"], e["kcal"]), ("Test & Auflauf", 4, 45, 512))
        self.assertEqual(e["bild_url"], "https://beispiel.de/bild.jpg")
        self.assertEqual([s["zutaten"] for s in e["schritte"]], [[0], [1]])
        self.assertEqual(e["schritte"][1], {"titel": "Backen", "text": "Mit Käse 30 Minuten backen.", "minuten": 30, "zutaten": [1]})
        self.assertEqual((e["ernaehrung"], e["kategorie"], e["eigenschaften"]), (["Vegetarisch"], ["Auflauf / Ofen"], ["Wenig Aufwand"]))

    def test_ohne(self):
        self.assertIsNone(r.aus_html("<html><title>Nur Text</title></html>", "https://x.de"))

    def test_text(self):
        e = r.aus_text("""🍝 Schnelle Tomatennudeln 😍

Für 2 Personen
Zutaten:
• 250 g Spaghetti
• 1 Dose Tomaten
• Salz

Zubereitung:
1. Nudeln 10 Minuten kochen.
2. Tomaten erhitzen und mischen.

#pasta #lecker""")
        self.assertEqual((e["titel"], e["portionen"], len(e["zutaten"]), len(e["schritte"])), ("Schnelle Tomatennudeln", 2, 3, 2))
        self.assertEqual(e["schritte"][0]["minuten"], 10)

    def test_text_ohne_koepfe(self):
        e = r.aus_text("Pfannkuchen\n250 g Mehl\n500 ml Milch\n3 Eier\nAlles zu einem glatten Teig verrühren und in der Pfanne ausbacken.")
        self.assertEqual((len(e["zutaten"]), len(e["schritte"])), (3, 1))

    def test_text_getrennte_zeilen(self):
        e = r.aus_text("Leberkäse-Auflauf\n4 Portionen\nZutaten\n500 g\nKartoffeln\n2\nZwiebeln\n200 ml\nSahne\nSalz\nZubereitung\n1. Kartoffeln kochen.\n2. Alles 30 Minuten backen.")
        self.assertEqual([(z["menge"], z["einheit"], z["name"]) for z in e["zutaten"]],
                         [(500, "g", "Kartoffeln"), (2, "", "Zwiebeln"), (200, "ml", "Sahne"), (None, "", "Salz")])
        self.assertEqual(len(e["schritte"]), 2)

    def test_menge_hinten(self):
        e = r.aus_text("""Buchweizen-Erdnusspfanne mit Hähnchen
30 min
903 kcal
Zutaten
für 2 Portionen
Zucchini 200g
Rapsöl 2 EL
Rote Zwiebel 1
Knoblauch 3 Zehe(n)
Stückige Tomaten (Dose)
200g
Pfeffer 0.5 TL
Mehl Type 405
Hähnchenbrustfilets
300g
Zubereitung
1. Hähnchen würfeln.
2. Alles 10 Minuten köcheln.""")
        self.assertEqual([(z["menge"], z["einheit"], z["name"]) for z in e["zutaten"]],
                         [(200, "g", "Zucchini"), (2, "EL", "Rapsöl"), (1, "", "Rote Zwiebel"), (3, "Zehe", "Knoblauch"),
                          (200, "g", "Stückige Tomaten (Dose)"), (.5, "TL", "Pfeffer"), (None, "", "Mehl Type 405"), (300, "g", "Hähnchenbrustfilets")])
        self.assertEqual((e["portionen"], e["zeit"], e["kcal"], len(e["schritte"])), (2, 30, 903, 2))

    def test_pruefe(self):
        with self.assertRaises(ValueError):
            r.pruefe({"titel": "  "})
        e = r.pruefe({"titel": "<b>A</b>", "quelle": "javascript:alert(1)", "zutaten": [{"name": "Mehl", "menge": "nan"}], "favorit": 1})
        self.assertEqual((e["titel"], e["quelle"], e["zutaten"][0]["menge"], e["favorit"]), ("A", "", None, False))


if __name__ == "__main__":
    unittest.main()
