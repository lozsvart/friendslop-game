import json
import tempfile
import unittest
from datetime import UTC, datetime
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
        game.teams["a"].delivered += ["rope", "satchel"]
        game.teams["a"].unlocked.add("~")
        game.teams["b"].delivered.append("relic")
        game.teams["b"].seen.add((10, 10))
        game.ap.update(alice=7, erin=3)
        game.day = 4
        game.winner = "b"
        game.ap_updated_at = datetime(2026, 12, 7, 9, 30, tzinfo=UTC)
        storage.save(game, self.path)
        loaded = self.load()
        self.assertEqual(storage.to_dict(loaded), storage.to_dict(game))
        self.assertEqual(loaded.carrying["bob"]["weight"], 3)
        self.assertEqual(
            (loaded.team_of["erin"], loaded.winner, loaded.ap_updated_at), ("b", "b", game.ap_updated_at)
        )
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
        self.assertEqual(set(game.ap.values()), {20})
        self.assertEqual((game.day, game.teams["a"].delivered, game.teams["a"].unlocked), (1, [], set()))
        self.assertEqual(game.players["alice"], (1, 1))
        self.assertIsNone(game.ap_updated_at)

    def test_one_team_save_becomes_team_a_and_the_roster_is_filled_in(self):
        # The format from before teams: one list each for seen/unlocked/delivered.
        self.path.write_text(
            json.dumps(
                {
                    "players": {"alice": [4, 4], "bob": [8, 8]},
                    "seen": [[0, 0], [4, 4]],
                    "delivered": ["rope", "relic", "relic", "relic", "relic"],
                    "unlocked": ["~"],
                    "ap": {"alice": 13, "bob": 8},
                    "day": 8,
                }
            )
        )
        game = self.load()
        self.assertEqual((game.players["alice"], game.ap["alice"], game.day), ((4, 4), 13, 8))
        a, b = game.teams["a"], game.teams["b"]
        self.assertEqual((a.seen, a.unlocked, a.relics_delivered), ({(0, 0), (4, 4)}, {"~"}, 4))
        self.assertEqual(game.winner, "a")  # 4 relics in the old format meant a win
        self.assertEqual((game.players["carol"], game.players["erin"]), ((0, 0), (24, 24)))
        self.assertEqual(game.team_of["erin"], "b")
        self.assertIn((22, 22), b.seen)  # team B sees around its base, as in a new game
        self.assertEqual((b.delivered, b.unlocked), ([], set()))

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
        for name, xy in raw["players"].items():  # nobody moves when an older save is upgraded
            self.assertEqual(game.players[name], tuple(xy))
        self.assertEqual(game.day, raw["day"])
        upgraded = json.loads(json.dumps(storage.to_dict(game)))
        again = storage.to_dict(storage.from_dict(upgraded, GRID, MAP_ITEMS))
        self.assertEqual(json.loads(json.dumps(again)), upgraded)  # the new format round-trips


if __name__ == "__main__":
    unittest.main()
