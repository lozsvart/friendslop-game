import json
import tempfile
import unittest
from pathlib import Path

from friendslop import storage
from tests.helpers import GRID, MAP_ITEMS, ROOT, ROPE, give, new_game


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "state.json"

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, ap_enabled=True):
        return storage.load(self.path, GRID, MAP_ITEMS, ap_enabled=ap_enabled)

    def test_round_trip(self):
        game = new_game(alice=(5, 5))
        give(game, "bob", "relic")
        del game.items[ROPE]
        game.delivered += ["rope", "satchel"]
        game.unlocked.add("~")
        game.ap.update(alice=7)
        game.day = 4
        game.seen.add((20, 20))
        storage.save(game, self.path)
        loaded = self.load()
        self.assertEqual(storage.to_dict(loaded), storage.to_dict(game))
        self.assertEqual(loaded.carrying["bob"]["weight"], 3)
        self.assertTrue(loaded.ap_enabled)

    def test_save_leaves_no_temporary_file(self):
        storage.save(new_game(), self.path)
        storage.save(new_game(), self.path)  # overwriting works too
        self.assertEqual([p.name for p in Path(self.tmp.name).iterdir()], ["state.json"])

    def test_ap_setting_comes_from_the_caller_not_the_file(self):
        storage.save(new_game(), self.path)
        self.assertFalse(self.load(ap_enabled=False).ap_enabled)

    def test_oldest_save_format_loads(self):
        # Before items, AP and days existed.
        self.path.write_text(
            json.dumps({"players": {"alice": [1, 1], "bob": [0, 0]}, "seen": [[0, 0], [1, 1]]})
        )
        game = self.load()
        self.assertEqual(len(game.items), 25)
        self.assertEqual(game.ap, {"alice": 20, "bob": 20})
        self.assertEqual((game.day, game.delivered, game.unlocked), (1, [], set()))
        self.assertEqual(game.players["alice"], (1, 1))

    def test_symbol_items_and_name_carrying_load(self):
        self.path.write_text(
            json.dumps(
                {
                    "players": {"alice": [0, 0], "bob": [0, 0]},
                    "seen": [[0, 0]],
                    "items": [[10, 1, "R"], [6, 5, "*"], [7, 7, "?"]],
                    "carrying": {"alice": "pickaxe", "bob": None},
                }
            )
        )
        game = self.load()
        self.assertEqual(
            {p: i["name"] for p, i in game.items.items()}, {(10, 1): "relic", (6, 5): "satchel"}
        )  # (7,7) isn't on the map: dropped
        self.assertEqual(game.carrying["alice"]["weight"], 2)

    def test_real_save_file_loads(self):
        real = ROOT / "friendslop-state.json"
        if not real.exists():
            self.skipTest("no friendslop-state.json")
        raw = json.loads(real.read_text())
        game = storage.from_dict(raw, GRID, MAP_ITEMS)
        self.assertEqual(json.loads(json.dumps(storage.to_dict(game))), raw)


if __name__ == "__main__":
    unittest.main()
