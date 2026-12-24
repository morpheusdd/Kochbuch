import json, random, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parents[1] / "custom_components" / "kochbuch"))
import vorschlaege as v

R = lambda t, *z, m=("Hauptspeise",): {"titel": t, "zutaten": [{"name": x} for x in z], "schritte": [1], "mahlzeit": list(m)}


class Vorschlaege(unittest.TestCase):
    def test_themen(self):
        l = v.themen(["Hackfleisch", "Hähnchen"], ["Norweg. Lachsfilet", "Span./ital. Broccoli", "K-PURLAND Rinderhackfleisch"], "", random.Random(1))
        worte = [w for w, _, _ in l]
        self.assertTrue({"Hackfleisch", "Hähnchen", "Lachs", "Brokkoli"} <= set(worte)); self.assertEqual(len(worte), len(set(worte))); self.assertGreaterEqual(len(l), 9)
        self.assertEqual(v.themen(["x"], [], " Lasagne "), [("Lasagne", "passt zu „Lasagne“", True)])

    def test_treffer(self):
        e = lambda l, t: {"link": l, "title": {"rendered": t}}
        roh = json.dumps([e("https://instakoch.de/a/", "Schupfnudel-Hack-Pfanne"), e("https://instakoch.de/b/", "20 einfache Silvester-Rezepte"), e("https://boese.example/c/", "Gulasch"),
                          e("https://instakoch.de/d/", "Suppe einfrieren: so geht&#8217;s"), e("https://instakoch.de/e/", "Zupfkuchen"), e("https://www.instakoch.de/f/", "Käse &amp; Lauch")])
        self.assertEqual(v.lies_treffer(roh, "instakoch.de"), [("https://instakoch.de/a/", "Schupfnudel-Hack-Pfanne"), ("https://www.instakoch.de/f/", "Käse & Lauch")])
        self.assertEqual(v.lies_treffer("<html>", "instakoch.de"), []); self.assertEqual(v.lies_treffer('{"code":1}', "instakoch.de"), [])

    def test_passt(self):
        self.assertTrue(v.enthaelt(R("Pfanne", "Rinderhack"), "Hackfleisch")); self.assertTrue(v.enthaelt(R("X", "Hähnchenbrust", "Reis"), "hähnchen reis"))
        self.assertFalse(v.enthaelt(R("X", "Tofu"), "Hähnchen")); self.assertTrue(v.enthaelt({**R("X", "Tofu"), "ernaehrung": ["Vegetarisch"]}, "vegetarisch"))
        self.assertTrue(v.taugt(R("Auflauf", *"abcd"))); self.assertFalse(v.taugt(R("Tiramisu", *"abcd"))); self.assertFalse(v.taugt(R("Creme", *"abcd", m=("Dessert",)))); self.assertTrue(v.taugt(R("Flammkuchen Elsässer Art", *"abcd")))

        self.assertEqual([v.kurz(t) for t in ("Köttbullar mit Soße (einfach & ohne Fix!)", "Hackbällchen Toskana – Schnell", "One-Pot-Pasta", "Chili con Carne Rezept")], ["Köttbullar mit Soße", "Hackbällchen Toskana", "One-Pot-Pasta", "Chili con Carne"])


if __name__ == "__main__":
    unittest.main()
