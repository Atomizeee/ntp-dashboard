import json
import os
import unittest

LAND = os.path.join(os.path.dirname(__file__), "..", "app", "static", "land.json")


class LandData(unittest.TestCase):
    def test_outlines_are_well_formed(self):
        rings = json.load(open(LAND))["rings"]
        self.assertGreater(len(rings), 50)
        for r in rings:
            self.assertEqual(len(r) % 2, 0)
            self.assertGreaterEqual(len(r) // 2, 3)
            for lon, lat in zip(r[0::2], r[1::2]):
                self.assertTrue(-180 <= lon <= 180 and -90 <= lat <= 90, (lon, lat))


if __name__ == "__main__":
    unittest.main()
