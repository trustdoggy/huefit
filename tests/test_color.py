import os
import sys
import unittest

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from PIL import Image  # noqa: E402

from huefit import color  # noqa: E402
from huefit.seasons import SEASON_BY_ID, SEASONS  # noqa: E402

STATIC = os.path.join(APP_DIR, "static")


class ColorScienceTests(unittest.TestCase):
    def test_lab_roundtrip(self):
        for rgb in [(192, 86, 59), (39, 74, 142), (255, 255, 255), (20, 17, 13), (235, 215, 170)]:
            back = color.lab_to_rgb(color.rgb_to_lab(rgb))
            for a, b in zip(rgb, back):
                self.assertLessEqual(abs(a - b), 2, f"roundtrip failed for {rgb}: {back}")

    def test_ciede2000_reference_pairs(self):
        # Sharma, Wu & Dalal (2005) test data
        pairs = [
            ((50.0, 2.6772, -79.7751), (50.0, 0.0, -82.7485), 2.0425),
            ((50.0, 3.1571, -77.2803), (50.0, 0.0, -82.7485), 2.8615),
            ((50.0, 2.8361, -74.0200), (50.0, 0.0, -82.7485), 3.4412),
            ((50.0, -1.3802, -84.2814), (50.0, 0.0, -82.7485), 1.0000),
            ((50.0, -1.1848, -84.8006), (50.0, 0.0, -82.7485), 1.0000),
            ((50.0, 0.0, 0.0), (50.0, -1.0, 2.0), 2.3669),
            ((50.0, 2.49, -0.001), (50.0, -2.49, 0.0009), 7.1792),
            ((50.0, 2.49, -0.001), (50.0, -2.49, 0.0011), 7.2195),
            ((60.2574, -34.0099, 36.2677), (60.4626, -34.1751, 39.4387), 1.2644),
            ((35.0831, -44.1164, 3.7933), (35.0232, -40.0716, 1.5901), 1.8645),
            ((2.0776, 0.0795, -1.1350), (0.9033, -0.0636, -0.5514), 0.9082),
        ]
        for lab1, lab2, expected in pairs:
            got = color.ciede2000(lab1, lab2)
            self.assertAlmostEqual(got, expected, delta=1e-3, msg=f"{lab1} vs {lab2} -> {got}")

    def test_dominant_colors_terracotta_shirt(self):
        img = Image.open(os.path.join(STATIC, "img/catalog/terracotta-linen-shirt.jpg"))
        pal = color.dominant_colors(img, k=3)
        self.assertGreaterEqual(len(pal), 1)
        top = pal[0]
        r, g, b = top["rgb"]
        self.assertGreater(r, g)
        self.assertGreater(g, b)
        self.assertGreater(r - b, 60)  # clearly a warm terracotta, not the ivory backdrop
        self.assertGreater(top["share"], 0.4)

    def test_dominant_colors_cobalt_is_blue(self):
        img = Image.open(os.path.join(STATIC, "img/catalog/cobalt-silk-blouse.jpg"))
        top = color.dominant_colors(img, k=3)[0]
        r, g, b = top["rgb"]
        self.assertGreater(b, r)
        self.assertGreater(b, g)

    def test_deep_autumn_ranks_earthy_high_cool_low(self):
        pals = {}
        for item in ["terracotta-linen-shirt", "camel-wool-coat", "olive-utility-jacket", "cobalt-silk-blouse", "lilac-knit-cardigan"]:
            img = Image.open(os.path.join(STATIC, f"img/catalog/{item}.jpg"))
            pals[item] = color.dominant_colors(img, k=3)
        s = {k: color.score_palette(v, "deep-autumn")["score"] for k, v in pals.items()}
        self.assertGreater(s["terracotta-linen-shirt"], 70)
        self.assertGreater(s["terracotta-linen-shirt"], s["cobalt-silk-blouse"] + 30)
        self.assertGreater(s["camel-wool-coat"], s["lilac-knit-cardigan"] + 30)
        self.assertGreater(s["olive-utility-jacket"], s["cobalt-silk-blouse"])

    def test_light_spring_likes_butter_yellow_not_charcoal(self):
        pals = {}
        for item in ["butter-yellow-sundress", "charcoal-tailored-blazer"]:
            img = Image.open(os.path.join(STATIC, f"img/catalog/{item}.jpg"))
            pals[item] = color.dominant_colors(img, k=3)
        s = {k: color.score_palette(v, "light-spring")["score"] for k, v in pals.items()}
        self.assertGreater(s["butter-yellow-sundress"], s["charcoal-tailored-blazer"] + 30)

    def test_score_shape_and_bounds(self):
        pals = color.dominant_colors(Image.open(os.path.join(STATIC, "img/catalog/cherry-red-turtleneck.jpg")), k=3)
        for season in SEASONS:
            sc = color.score_palette(pals, season["id"])
            self.assertGreaterEqual(sc["score"], 0)
            self.assertLessEqual(sc["score"], 100)
            self.assertIn(sc["label"], ("In your palette", "Nearly there", "Off-palette"))
            self.assertIsNotNone(sc["anchor"])
            self.assertIsNotNone(sc["deltaE"])

    def test_season_data_is_well_formed(self):
        self.assertEqual(len(SEASONS), 12)
        ids = set()
        for s in SEASONS:
            ids.add(s["id"])
            self.assertGreaterEqual(len(s["anchors"]), 8)
            for name, hx in s["anchors"]:
                self.assertTrue(hx.startswith("#") and len(hx) == 7, hx)
                color.hex_to_lab(hx)
        self.assertEqual(len(ids), 12)
        self.assertIn("deep-autumn", SEASON_BY_ID)

    def test_portrait_analysis_fields(self):
        for name in ("model-a.jpg", "model-b.jpg"):
            prof = color.analyse_portrait(Image.open(os.path.join(STATIC, "img/people", name)))
            self.assertIn(prof["season"], SEASON_BY_ID)
            self.assertIn(prof["undertone"], ("warm", "cool", "neutral"))
            self.assertIn(prof["depth"], ("light", "medium", "deep"))
            self.assertIn(prof["contrast"], ("low", "medium", "high"))
            self.assertIn(prof["confidence"], ("high", "medium", "low"))
            self.assertTrue(prof["skinHex"].startswith("#"))
            r, g, b = color.hex_to_rgb(prof["skinHex"])
            self.assertGreater(r, g)
            self.assertGreater(g, b)

    def test_portrait_never_crashes_on_odd_image(self):
        blank = Image.new("RGB", (50, 60), (250, 250, 250))
        prof = color.analyse_portrait(blank)
        self.assertEqual(prof["confidence"], "low")
        self.assertIn(prof["season"], SEASON_BY_ID)


if __name__ == "__main__":
    unittest.main()
