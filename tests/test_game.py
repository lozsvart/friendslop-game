import unittest
from collections import deque

from friendslop import game as g
from friendslop.rules import DIRECTIONS, find_bases, try_step
from tests.helpers import (
    BOOTS,
    BRIDGE_KIT,
    FOREST,
    GRID,
    LENS,
    PICKAXE,
    PLAINS,
    RELIC,
    ROPE,
    SATCHEL,
    give,
    new_game,
    snapshot,
)

BASE_A, BASE_B = find_bases(GRID)["a"], find_bases(GRID)["b"]


def reachable(game, start, goal):
    """Can a player walk from start to goal with team A's current unlocks?"""
    todo, seen = deque([start]), {start}
    while todo:
        pos = todo.popleft()
        if pos == goal:
            return True
        for delta in DIRECTIONS.values():
            nxt, refused = try_step(game.grid, pos, delta, game.teams["a"].unlocked)
            if not refused and nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return False


class RefusalTestCase(unittest.TestCase):
    def assertRefused(self, game, error_type, action):
        """action() must raise error_type and leave the game exactly as it was."""
        before = snapshot(game)
        with self.assertRaises(error_type) as ctx:
            action()
        self.assertEqual(snapshot(game), before, "a refused action changed the game")
        return ctx.exception


class NewGameTest(unittest.TestCase):
    def test_two_teams_of_four_start_at_their_bases_with_20_ap(self):
        game = new_game()
        self.assertEqual(game.members("a"), ["alice", "bob", "carol", "dave"])
        self.assertEqual(game.members("b"), ["erin", "frank", "grace", "heidi"])
        self.assertEqual({game.players[p] for p in game.members("a")}, {BASE_A})
        self.assertEqual({game.players[p] for p in game.members("b")}, {BASE_B})
        self.assertEqual(set(game.ap.values()), {20})
        self.assertEqual((game.day, game.winner), (1, None))
        self.assertEqual(len(game.items), 25)
        self.assertEqual(set(game.carrying.values()), {None})

    def test_each_team_starts_seeing_around_its_own_base(self):
        game = new_game()
        self.assertEqual(game.teams["a"].seen, {(x, y) for x in range(3) for y in range(3)})
        self.assertEqual(game.teams["b"].seen, {(x, y) for x in range(22, 25) for y in range(22, 25)})


class MoveTest(RefusalTestCase):
    def test_move_costs_terrain_and_reveals(self):
        game = new_game()
        result = game.move("alice", "se")
        self.assertEqual(result, g.Moved("alice", (1, 1), cost=1, ap_left=19))
        self.assertEqual(game.players["alice"], (1, 1))
        self.assertIn((3, 3), game.teams["a"].seen)

    def test_forest_costs_two_and_carrying_adds_weight(self):
        game = new_game(alice=(FOREST[0] - 1, FOREST[1]))
        give(game, "alice", "relic")
        result = game.move("alice", "e")
        self.assertEqual((result.cost, result.ap_left), (5, 15))

    def test_reports_item_on_new_tile(self):
        game = new_game(alice=(2, 2))
        self.assertEqual(game.move("alice", "e").item_here["name"], "rope")

    def test_blocked_by_obstacle(self):
        game = new_game(alice=(6, 0))
        e = self.assertRefused(game, g.Blocked, lambda: game.move("alice", "e"))
        self.assertEqual((e.reason, e.target, e.obstacle), ("obstacle", (7, 0), ":"))

    def test_blocked_by_edge(self):
        game = new_game()
        e = self.assertRefused(game, g.Blocked, lambda: game.move("alice", "n"))
        self.assertEqual(e.reason, "edge")

    def test_not_enough_ap(self):
        game = new_game(alice=(FOREST[0] - 1, FOREST[1]))
        game.ap["alice"] = 1
        e = self.assertRefused(game, g.NotEnoughAp, lambda: game.move("alice", "e"))
        self.assertEqual((e.cost, e.have, e.action, e.target), (2, 1, "move", FOREST))

    def test_ap_off_makes_moves_free(self):
        game = new_game(ap_enabled=False)
        game.ap["alice"] = 0
        self.assertEqual(game.move("alice", "se").cost, 0)
        self.assertEqual(game.ap["alice"], 0)

    def test_unknown_player(self):
        game = new_game()
        self.assertRefused(game, g.UnknownPlayer, lambda: game.move("zed", "e"))


class PickAndDropTest(RefusalTestCase):
    def test_pick_costs_one_ap(self):
        game = new_game(alice=ROPE)
        result = game.pick("alice")
        self.assertEqual((result.item["name"], result.cost, result.ap_left), ("rope", 1, 19))
        self.assertEqual(game.carrying["alice"]["name"], "rope")
        self.assertNotIn(ROPE, game.items)

    def test_nothing_to_pick(self):
        game = new_game(alice=PLAINS)
        self.assertRefused(game, g.NothingHere, lambda: game.pick("alice"))

    def test_one_item_at_a_time(self):
        game = new_game(alice=ROPE)
        give(game, "alice", "relic")
        e = self.assertRefused(game, g.AlreadyCarrying, lambda: game.pick("alice"))
        self.assertEqual(e.item["name"], "relic")

    def test_pick_needs_ap(self):
        game = new_game(alice=ROPE)
        game.ap["alice"] = 0
        self.assertRefused(game, g.NotEnoughAp, lambda: game.pick("alice"))

    def test_drop_is_free(self):
        game = new_game(alice=PLAINS)
        give(game, "alice", "rope")
        result = game.drop("alice")
        self.assertEqual((result.pos, result.cost, result.ap_left), (PLAINS, 0, 20))
        self.assertEqual(game.items[PLAINS]["name"], "rope")
        self.assertIsNone(game.carrying["alice"])

    def test_drop_needs_an_item(self):
        game = new_game()
        e = self.assertRefused(game, g.NotCarrying, lambda: game.drop("alice"))
        self.assertEqual(e.action, "drop")

    def test_one_item_per_tile(self):
        game = new_game(alice=ROPE)
        give(game, "alice", "relic")
        self.assertRefused(game, g.TileOccupied, lambda: game.drop("alice"))


class ThrowTest(RefusalTestCase):
    def test_throw_to_teammate(self):
        game = new_game(alice=(3, 2), bob=(9, 2))
        give(game, "alice", "rope")  # range 6
        result = game.throw("alice", "bob")
        self.assertEqual((result.distance, result.cost, result.ap_left), (6, 2, 18))
        self.assertIsNone(result.delivery)
        self.assertEqual(game.carrying["bob"]["name"], "rope")
        self.assertIsNone(game.carrying["alice"])

    def test_range_depends_on_weight(self):
        game = new_game(alice=(10, 1), bob=(15, 1))
        give(game, "alice", "relic")  # range 4, bob is 5 away
        e = self.assertRefused(game, g.OutOfRange, lambda: game.throw("alice", "bob"))
        self.assertEqual((e.distance, e.reach), (5, 4))

    def test_catcher_must_have_empty_hands(self):
        game = new_game(alice=(3, 2), bob=(4, 2))
        give(game, "alice", "rope")
        give(game, "bob", "relic")
        self.assertRefused(game, g.CatcherBusy, lambda: game.throw("alice", "bob"))

    def test_cannot_throw_to_yourself(self):
        game = new_game()
        give(game, "alice", "rope")
        self.assertRefused(game, g.SelfThrow, lambda: game.throw("alice", "alice"))

    def test_needs_an_item(self):
        game = new_game()
        e = self.assertRefused(game, g.NotCarrying, lambda: game.throw("alice", "bob"))
        self.assertEqual(e.action, "throw")

    def test_needs_ap(self):
        game = new_game(alice=(3, 2), bob=(4, 2))
        give(game, "alice", "rope")
        game.ap["alice"] = 1
        self.assertRefused(game, g.NotEnoughAp, lambda: game.throw("alice", "bob"))

    def test_catching_on_base_delivers(self):
        game = new_game(alice=(3, 3))  # bob is on base
        give(game, "alice", "rope")
        result = game.throw("alice", "bob")
        self.assertEqual(result.delivery.effect, g.Unlocked("~"))
        self.assertIsNone(game.carrying["bob"])

    def test_throw_onto_base(self):
        game = new_game(alice=(4, 4))
        give(game, "alice", "relic")
        result = game.throw("alice", g.BASE)
        self.assertEqual((result.target, result.distance), (g.BASE, 4))
        self.assertEqual(game.teams["a"].relics_delivered, 1)

    def test_throw_onto_base_out_of_range(self):
        game = new_game(alice=(5, 5))
        give(game, "alice", "relic")
        e = self.assertRefused(game, g.OutOfRange, lambda: game.throw("alice", g.BASE))
        self.assertEqual(e.target, g.BASE)


class DeliveryTest(unittest.TestCase):
    def deliver(self, game, name, player="alice"):
        """Walk onto base carrying an item; returns the delivery."""
        game.players[player] = (1, 1)
        give(game, player, name)
        return game.move(player, "nw").delivery

    def test_walking_home_delivers(self):
        game = new_game()
        delivery = self.deliver(game, "rope")
        self.assertEqual(delivery.item["name"], "rope")
        self.assertEqual(game.teams["a"].delivered, ["rope"])
        self.assertIsNone(game.carrying["alice"])

    def test_keys_unlock_their_obstacles(self):
        game = new_game()
        for key, obstacle in [("rope", "~"), ("pickaxe", "#"), ("bridge kit", ":")]:
            self.assertEqual(self.deliver(game, key).effect, g.Unlocked(obstacle))
        self.assertEqual(game.teams["a"].unlocked, {"~", "#", ":"})

    def test_vision_lens_widens_vision_and_reveals(self):
        game = new_game(bob=(10, 10))
        self.assertNotIn((13, 13), game.teams["a"].seen)
        self.assertEqual(self.deliver(game, "vision lens").effect, g.VisionUp(3))
        self.assertEqual(game.teams["a"].vision_radius, 3)
        self.assertIn((13, 13), game.teams["a"].seen)  # around bob, straight away

    def test_satchel_raises_ap_cap(self):
        game = new_game()
        self.assertEqual(self.deliver(game, "satchel").effect, g.ApCapUp(45))
        self.assertEqual(game.teams["a"].ap_cap, 45)

    def test_boots_have_no_effect_yet(self):
        game = new_game()
        self.assertEqual(self.deliver(game, "boots").effect, g.NoEffect())

    def test_fourth_relic_wins(self):
        game = new_game()
        effects = [self.deliver(game, "relic").effect for _ in range(5)]
        self.assertEqual([e.count for e in effects], [1, 2, 3, 4, 5])
        self.assertEqual([e.won_now for e in effects], [False, False, False, True, False])
        self.assertEqual([e.winner for e in effects], [None, None, None, "a", "a"])
        self.assertEqual(game.winner, "a")

    def test_key_chain_opens_the_map_step_by_step(self):
        game = new_game()
        self.assertTrue(reachable(game, BASE_A, ROPE))
        self.assertFalse(reachable(game, BASE_A, PICKAXE))
        self.deliver(game, "rope")
        self.assertTrue(reachable(game, BASE_A, PICKAXE))
        self.assertFalse(reachable(game, BASE_A, BRIDGE_KIT))
        self.deliver(game, "pickaxe")
        self.assertTrue(reachable(game, BASE_A, BRIDGE_KIT))
        self.assertFalse(reachable(game, BASE_A, RELIC))
        self.deliver(game, "bridge kit")
        for relic in [(10, 1), (1, 9), (3, 18)]:
            self.assertTrue(reachable(game, BASE_A, relic))

    def test_items_on_open_ground_are_reachable_from_the_start(self):
        game = new_game()
        for pos in [ROPE, SATCHEL, LENS, (12, 12)]:
            self.assertTrue(reachable(game, BASE_A, pos), pos)
        self.assertFalse(reachable(game, BASE_A, BOOTS))  # in the river pocket


class EndDayTest(unittest.TestCase):
    def test_adds_20_ap_up_to_the_cap(self):
        game = new_game()
        game.ap.update(alice=1, bob=38)
        result = game.end_day()
        self.assertEqual((result.day, result.days, result.gain, result.ap_enabled), (2, 1, 20, True))
        self.assertEqual((result.ap["alice"], result.ap["bob"], result.ap["erin"]), (21, 40, 40))
        self.assertEqual(game.day, 2)

    def test_each_team_has_its_own_cap(self):
        game = new_game()
        game.teams["a"].delivered.append("satchel")
        game.ap.update(alice=40, erin=40)
        ap = game.end_day().ap
        self.assertEqual((ap["alice"], ap["erin"]), (45, 40))

    def test_ap_off_only_advances_the_day(self):
        game = new_game(ap_enabled=False)
        game.ap.update(alice=3)
        result = game.end_day()
        self.assertEqual((result.day, result.ap_enabled, game.ap["alice"]), (2, False, 3))


class TeamTest(RefusalTestCase):
    def test_teams_have_separate_fog_of_war(self):
        game = new_game()
        game.move("alice", "se")
        self.assertIn((3, 3), game.teams["a"].seen)
        self.assertNotIn((3, 3), game.teams["b"].seen)
        game.move("erin", "nw")
        self.assertIn((21, 21), game.teams["b"].seen)
        self.assertNotIn((21, 21), game.teams["a"].seen)

    def test_unlocks_belong_to_the_team_that_delivered(self):
        game = new_game(alice=(1, 1), erin=(15, 0))
        give(game, "alice", "rope")
        game.move("alice", "nw")  # rope delivered to base A
        self.assertEqual(game.teams["a"].unlocked, {"~"})
        self.assertEqual(game.teams["b"].unlocked, set())
        self.assertRefused(game, g.Blocked, lambda: game.move("erin", "e"))  # river at (16,0)
        game.players["alice"] = (15, 0)
        self.assertEqual(game.move("alice", "e").to, (16, 0))

    def test_each_team_delivers_to_its_own_base_only(self):
        game = new_game(erin=(1, 1), alice=(23, 23))
        give(game, "erin", "relic")
        give(game, "alice", "relic")
        self.assertIsNone(game.move("erin", "nw").delivery)  # erin on base A: nothing happens
        self.assertIsNone(game.move("alice", "se").delivery)  # alice on base B: nothing happens
        self.assertEqual(game.carrying["erin"]["name"], "relic")
        game.players["erin"] = (23, 23)
        delivery = game.move("erin", "se").delivery
        self.assertEqual((delivery.team, game.teams["b"].relics_delivered), ("b", 1))
        self.assertEqual(game.teams["a"].relics_delivered, 0)

    def test_enemy_relics_count_for_the_team_that_brings_them_home(self):
        game = new_game(alice=(1, 1))
        give(game, "alice", "relic")  # e.g. a relic from team B's half
        self.assertEqual(game.move("alice", "nw").delivery.team, "a")

    def test_throw_onto_own_base(self):
        game = new_game(erin=(20, 20))
        give(game, "erin", "rope")
        result = game.throw("erin", g.BASE)
        self.assertEqual((result.distance, result.delivery.team), (4, "b"))
        self.assertEqual(game.teams["b"].unlocked, {"~"})

    def test_cannot_throw_to_the_other_team(self):
        game = new_game(alice=(5, 5), erin=(6, 6))
        give(game, "alice", "rope")
        e = self.assertRefused(game, g.NotTeammate, lambda: game.throw("alice", "erin"))
        self.assertEqual(e.target, "erin")

    def test_first_team_to_four_relics_wins(self):
        game = new_game()
        game.teams["b"].delivered += ["relic"] * 3
        game.teams["a"].delivered += ["relic"] * 3
        game.players["erin"] = (23, 23)
        give(game, "erin", "relic")
        effect = game.move("erin", "se").delivery.effect
        self.assertEqual((effect.won_now, effect.winner, game.winner), (True, "b", "b"))
        game.players["alice"] = (1, 1)
        give(game, "alice", "relic")
        effect = game.move("alice", "nw").delivery.effect
        self.assertEqual((effect.count, effect.won_now, effect.winner, game.winner), (4, False, "b", "b"))


class DailyResetTest(unittest.TestCase):
    """AP arrives at 06:00 Budapest time (05:00 UTC in winter, 04:00 UTC in summer)."""

    def at(self, iso):
        from datetime import datetime

        return datetime.fromisoformat(iso)

    def game_at(self, iso):
        from friendslop.game import Game
        from tests.helpers import GRID, MAP_ITEMS

        return Game.new(GRID, MAP_ITEMS, now=self.at(iso))

    def test_nothing_happens_before_six(self):
        game = self.game_at("2026-12-07T09:00:00+00:00")
        self.assertIsNone(game.refresh_ap(self.at("2026-12-08T04:59:00+00:00")))
        self.assertEqual((game.day, game.ap["alice"]), (1, 20))

    def test_six_oclock_budapest_starts_a_new_day(self):
        game = self.game_at("2026-12-07T09:00:00+00:00")
        game.ap["alice"] = 5
        result = game.refresh_ap(self.at("2026-12-08T05:00:00+00:00"))
        self.assertEqual((result.day, result.days, result.gain), (2, 1, 20))
        self.assertEqual((game.day, game.ap["alice"], game.ap["erin"]), (2, 25, 40))
        self.assertIsNone(game.refresh_ap(self.at("2026-12-08T12:00:00+00:00")))  # same day: nothing more

    def test_several_quiet_days_add_up_to_the_cap(self):
        game = self.game_at("2026-12-07T09:00:00+00:00")
        game.ap["alice"] = 0
        result = game.refresh_ap(self.at("2026-12-10T09:00:00+00:00"))
        self.assertEqual((result.day, result.days, result.gain), (4, 3, 60))
        self.assertEqual(game.ap["alice"], 40)

    def test_summer_time(self):
        game = self.game_at("2026-07-01T03:00:00+00:00")
        self.assertIsNone(game.refresh_ap(self.at("2026-07-01T03:59:00+00:00")))
        self.assertIsNotNone(game.refresh_ap(self.at("2026-07-01T04:00:00+00:00")))

    def test_first_refresh_only_starts_the_clock(self):
        game = new_game()  # no start time, as in saves from before daily resets
        self.assertIsNone(game.refresh_ap(self.at("2026-12-07T09:00:00+00:00")))
        self.assertEqual(game.ap_updated_at, self.at("2026-12-07T09:00:00+00:00"))

    def test_clock_going_backwards_changes_nothing(self):
        game = self.game_at("2026-12-07T09:00:00+00:00")
        self.assertIsNone(game.refresh_ap(self.at("2026-12-06T09:00:00+00:00")))
        self.assertEqual(game.ap_updated_at, self.at("2026-12-07T09:00:00+00:00"))

    def test_ap_off_still_counts_days(self):
        game = self.game_at("2026-12-07T09:00:00+00:00")
        game.ap_enabled = False
        game.ap["alice"] = 3
        result = game.refresh_ap(self.at("2026-12-08T09:00:00+00:00"))
        self.assertEqual((result.day, game.ap["alice"]), (2, 3))


class AnySizeMapTest(unittest.TestCase):
    """A small rectangular map with the bases in the middle of the top and bottom edges."""

    GRID = [
        "...A....",
        "........",
        "........",
        "........",
        "....B...",
    ]

    def test_play_on_a_small_rectangular_map(self):
        game = g.Game.new(self.GRID, {(3, 1): "rope"})
        self.assertEqual((game.teams["a"].base, game.teams["b"].base), ((3, 0), (4, 4)))
        self.assertEqual(game.players["alice"], (3, 0))
        self.assertEqual(game.players["erin"], (4, 4))
        game.move("alice", "s")
        game.pick("alice")
        game.move("alice", "n")  # back on the base: the rope is delivered
        self.assertIn("~", game.teams["a"].unlocked)
        game.move("erin", "e")
        with self.assertRaises(g.Blocked):
            game.move("erin", "s")  # the bottom edge
        game.players["bob"] = (7, 3)
        give(game, "bob", "pickaxe")
        game.throw("bob", "base")  # 4 king-moves away, within the pickaxe's range of 5
        self.assertIn("#", game.teams["a"].unlocked)
        self.assertTrue(
            all(0 <= x < 8 and 0 <= y < 5 for x, y in game.teams["a"].seen)
        )  # vision stays on the map


if __name__ == "__main__":
    unittest.main()
