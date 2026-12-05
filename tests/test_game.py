import unittest
from collections import deque

from friendslop import game as g
from friendslop.rules import BASE_A, DIRECTIONS
from tests.helpers import (
    BOOTS,
    BRIDGE_KIT,
    FOREST,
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


def reachable(game, start, goal):
    """Can a player walk from start to goal with the team's current unlocks?"""
    from friendslop.rules import try_step

    todo, seen = deque([start]), {start}
    while todo:
        pos = todo.popleft()
        if pos == goal:
            return True
        for delta in DIRECTIONS.values():
            nxt, reason = try_step(game.grid, pos, delta, game.unlocked)
            if not reason and nxt not in seen:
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
    def test_everyone_starts_at_base_with_20_ap(self):
        game = new_game()
        self.assertEqual(game.players, {"alice": BASE_A, "bob": BASE_A})
        self.assertEqual(game.ap, {"alice": 20, "bob": 20})
        self.assertEqual(game.day, 1)
        self.assertEqual(len(game.items), 25)
        self.assertEqual(game.carrying, {"alice": None, "bob": None})

    def test_starts_seeing_around_base(self):
        self.assertEqual(new_game().seen, {(x, y) for x in range(3) for y in range(3)})


class MoveTest(RefusalTestCase):
    def test_move_costs_terrain_and_reveals(self):
        game = new_game()
        result = game.move("alice", "se")
        self.assertEqual(result, g.Moved("alice", (1, 1), cost=1, ap_left=19))
        self.assertEqual(game.players["alice"], (1, 1))
        self.assertIn((3, 3), game.seen)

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
        self.assertRefused(game, g.UnknownPlayer, lambda: game.move("carol", "e"))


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
        self.assertEqual(game.relics_delivered, 1)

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
        self.assertEqual(game.delivered, ["rope"])
        self.assertIsNone(game.carrying["alice"])

    def test_keys_unlock_their_obstacles(self):
        game = new_game()
        for key, obstacle in [("rope", "~"), ("pickaxe", "#"), ("bridge kit", ":")]:
            self.assertEqual(self.deliver(game, key).effect, g.Unlocked(obstacle))
        self.assertEqual(game.unlocked, {"~", "#", ":"})

    def test_vision_lens_widens_vision_and_reveals(self):
        game = new_game(bob=(10, 10))
        self.assertNotIn((13, 13), game.seen)
        self.assertEqual(self.deliver(game, "vision lens").effect, g.VisionUp(3))
        self.assertEqual(game.vision_radius, 3)
        self.assertIn((13, 13), game.seen)  # around bob, straight away

    def test_satchel_raises_ap_cap(self):
        game = new_game()
        self.assertEqual(self.deliver(game, "satchel").effect, g.ApCapUp(45))
        self.assertEqual(game.ap_cap, 45)

    def test_boots_have_no_effect_yet(self):
        game = new_game()
        self.assertEqual(self.deliver(game, "boots").effect, g.NoEffect())

    def test_fourth_relic_wins(self):
        game = new_game()
        effects = [self.deliver(game, "relic").effect for _ in range(5)]
        self.assertEqual([e.count for e in effects], [1, 2, 3, 4, 5])
        self.assertEqual([e.won_now for e in effects], [False, False, False, True, False])
        self.assertEqual([e.already_won for e in effects], [False, False, False, False, True])
        self.assertTrue(game.won)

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
        self.assertEqual(result, g.DayStarted(2, {"alice": 21, "bob": 40}, 40, True))
        self.assertEqual(game.day, 2)

    def test_satchel_raises_the_cap(self):
        game = new_game()
        game.delivered.append("satchel")
        game.ap.update(alice=40, bob=40)
        self.assertEqual(game.end_day().ap, {"alice": 45, "bob": 45})

    def test_ap_off_only_advances_the_day(self):
        game = new_game(ap_enabled=False)
        game.ap.update(alice=3)
        result = game.end_day()
        self.assertEqual((result.day, result.ap_enabled, game.ap["alice"]), (2, False, 3))


if __name__ == "__main__":
    unittest.main()
