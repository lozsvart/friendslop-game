"""Phase 4 API behaviour: versioning, the OpenAPI spec, error shapes, validation,
paging, scoreboard, health and rate limits. Skipped without Flask."""

import importlib.util
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import service_with_logins

HAS_FLASK = importlib.util.find_spec("flask") is not None


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@unittest.skipUnless(HAS_FLASK, "Flask isn't installed: uv sync --all-extras")
class ApiTestCase(unittest.TestCase):
    limits = None  # Limits(...) for this test class; default: no practical limit

    def setUp(self):
        from friendslop.server import Limits, create_app

        self.tmp = tempfile.TemporaryDirectory()
        self.service, self.secrets, self.admin_secret = service_with_logins(Path(self.tmp.name) / "game.db")
        self.clock = Clock()
        limits = self.limits or Limits(burst=10_000, login_burst=10_000)
        limits.clock = self.clock
        self.client = create_app(self.service, limits).test_client()
        self._tokens = {}

    def tearDown(self):
        self.service.close()
        self.tmp.cleanup()

    def auth(self, who="alice"):
        if who == "admin":
            token = self.admin_secret
        else:
            if who not in self._tokens:
                self._tokens[who] = self.client.post(
                    "/v1/auth", json={"secret": self.secrets[who]}
                ).get_json()["token"]
            token = self._tokens[who]
        return {"Authorization": f"Bearer {token}"}

    def get(self, path, who="alice"):
        return self.client.get(path, headers=self.auth(who))

    def post(self, path, json=None, who="alice"):
        return self.client.post(path, json=json, headers=self.auth(who))


class OpenApiTest(ApiTestCase):
    def setUp(self):
        super().setUp()
        self.spec = self.client.get("/v1/openapi.json").get_json()

    def assertMatches(self, schema_name, data):
        """data must be valid against a schema of the served spec."""
        from jsonschema import Draft202012Validator

        schema = {"$ref": f"#/components/schemas/{schema_name}", "components": self.spec["components"]}
        errors = [e.message for e in Draft202012Validator(schema).iter_errors(data)]
        self.assertEqual(errors, [], f"{schema_name}: {data}")

    def test_the_spec_is_valid_openapi(self):
        from openapi_spec_validator import validate

        validate(self.spec)
        self.assertEqual(self.spec["openapi"], "3.1.0")

    def test_every_route_is_documented(self):
        from friendslop.server import create_app

        app = create_app(self.service)
        routes = {
            r.rule.replace("<", "{").replace(">", "}")
            for r in app.url_map.iter_rules()
            if r.endpoint != "static"
        }
        self.assertEqual(routes, set(self.spec["paths"]))

    def test_responses_match_the_spec(self):
        self.assertMatches(
            "AuthResult", self.client.post("/v1/auth", json={"secret": self.secrets["bob"]}).get_json()
        )
        self.assertMatches("Me", self.get("/v1/me").get_json())
        self.assertMatches("TeamMap", self.get("/v1/map").get_json())
        self.service.game.players["erin"] = (1, 1)  # an enemy in view: listed without AP
        self.assertMatches("TeamMap", self.get("/v1/map").get_json())
        self.assertMatches(
            "MoveResult", self.post("/v1/players/alice/move", {"steps": ["se", "n", "n"]}).get_json()
        )
        self.assertMatches(
            "Error", self.post("/v1/players/alice/move", {"steps": ["n", "n", "n"]}).get_json()
        )
        self.assertMatches("Error", self.post("/v1/players/alice/drop").get_json())
        self.assertMatches("ActionResult", self.post("/v1/turn", who="admin").get_json())
        self.assertMatches("EventsPage", self.get("/v1/events?limit=1").get_json())
        self.assertMatches("Scoreboard", self.get("/v1/scoreboard").get_json())
        news = self.get("/v1/news", "bob").get_json()
        self.assertMatches("News", news)
        self.assertMatches(
            "NewsSeen", self.post("/v1/news/seen", {"version": news["version"]}, "bob").get_json()
        )
        self.assertMatches("Health", self.client.get("/healthz").get_json())
        self.assertMatches("Error", self.client.get("/v1/me").get_json())
        self.assertMatches("Error", self.post("/v1/players/alice/move", {"steps": ["up"]}).get_json())


class VersioningTest(ApiTestCase):
    def test_unversioned_paths_are_gone(self):
        for path in ("/auth", "/me", "/teams/a/map", "/events", "/v1/teams/a/map"):
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_every_response_names_the_app_version(self):
        from friendslop.openapi import APP_VERSION

        for response in (self.client.get("/healthz"), self.get("/v1/me"), self.client.get("/nope")):
            self.assertEqual(response.headers["X-Friendslop-Version"], APP_VERSION)


class ErrorShapeTest(ApiTestCase):
    def test_codes(self):
        cases = [
            (self.client.get("/v1/me"), 401, "unauthorized"),
            (self.get("/v1/map?team=b"), 403, "forbidden"),
            (self.get("/v1/map?team=x", "admin"), 404, "not_found"),
            (self.client.delete("/v1/me"), 405, "method_not_allowed"),
            (self.post("/v1/players/alice/move", {"steps": []}), 400, "bad_request"),
            (self.post("/v1/players/alice/drop"), 409, "refused"),
        ]
        for response, status, code in cases:
            body = response.get_json()
            self.assertEqual((response.status_code, body["ok"], body["code"]), (status, False, code))
            self.assertIsInstance(body["error"], str)

    def test_refusals_say_why(self):
        body = self.post("/v1/players/alice/drop").get_json()
        self.assertEqual((body["reason"], body["error"]), ("not_carrying", "alice isn't carrying anything."))
        body = self.post("/v1/players/alice/move", {"steps": ["n"]}).get_json()
        self.assertEqual((body["reason"], body["error"]), ("blocked", "alice can't move: edge of the map."))

    def test_validation_details(self):
        body = self.post("/v1/players/alice/move", {"steps": ["se", "up"], "speed": 3}).get_json()
        fields = [d["field"] for d in body["details"]]
        self.assertEqual(fields, ["steps.1", "speed"])
        self.assertIn("steps.1:", body["error"])

    def test_bad_json_and_bad_queries(self):
        response = self.client.post(
            "/v1/players/alice/move",
            data="{not json",
            headers={**self.auth(), "Content-Type": "application/json"},
        )
        self.assertEqual((response.status_code, response.get_json()["error"]), (400, "the body must be JSON"))
        for query in ("since=-1", "since=x", "limit=0", "limit=501", "colour=red"):
            self.assertEqual(self.get(f"/v1/events?{query}").status_code, 400, query)

    def test_steps_ignore_case_and_are_limited(self):
        self.assertEqual(self.post("/v1/players/alice/move", {"steps": ["SE"]}).status_code, 200)
        self.assertEqual(self.post("/v1/players/alice/move", {"steps": ["s"] * 100}).status_code, 400)

    def test_unexpected_errors_are_json_500_without_details(self):
        with mock.patch.object(self.service, "scoreboard", side_effect=RuntimeError("secret internals")):
            with self.assertLogs("friendslop.server", "ERROR"):
                response = self.get("/v1/scoreboard")
        body = response.get_json()
        self.assertEqual((response.status_code, body["code"]), (500, "internal_error"))
        self.assertNotIn("secret internals", response.get_data(as_text=True))


class NewEndpointTest(ApiTestCase):
    def test_scoreboard_is_for_everyone_logged_in(self):
        self.service.game.teams["b"].delivered += ["relic", "satchel"]
        for who in ("alice", "erin", "admin"):
            board = self.get("/v1/scoreboard", who).get_json()
            self.assertEqual(
                [(t["team"], t["relics"], t["items_delivered"]) for t in board["teams"]],
                [("a", 0, 0), ("b", 1, 2)],
            )
        self.assertEqual(self.client.get("/v1/scoreboard").status_code, 401)

    def test_events_come_in_pages(self):
        for _ in range(5):
            self.post("/v1/turn", who="admin")
        page = self.get("/v1/events?since=0&limit=2").get_json()
        versions = [e["version"] for e in page["events"]]
        while page["more"]:
            page = self.get(f"/v1/events?since={page['next_since']}&limit=2").get_json()
            versions += [e["version"] for e in page["events"]]
        self.assertEqual(versions, [1, 2, 3, 4, 5])
        self.assertEqual(page["next_since"], None)

    def test_health_needs_no_login(self):
        body = self.client.get("/healthz").get_json()
        from friendslop.db import latest_version

        self.assertEqual(
            (body["ok"], body["schema_version"], body["game_version"]), (True, latest_version(), 0)
        )

    def test_health_reports_a_broken_database(self):
        with mock.patch.object(self.service, "health", side_effect=RuntimeError("disk gone")):
            with self.assertLogs("friendslop.server", "ERROR"):
                response = self.client.get("/healthz")
        self.assertEqual((response.status_code, response.get_json()["ok"]), (503, False))


class RateLimitTest(ApiTestCase):
    def setUp(self):
        from friendslop.server import Limits

        self.limits = Limits(burst=3, per_second=1, login_burst=2, login_per_second=0.1)
        super().setUp()

    def test_each_token_has_its_own_bucket(self):
        alice, bob = self.auth("alice"), self.auth("bob")
        for _ in range(3):
            self.assertEqual(self.client.get("/v1/me", headers=alice).status_code, 200)
        response = self.client.get("/v1/me", headers=alice)
        self.assertEqual((response.status_code, response.get_json()["code"]), (429, "rate_limited"))
        self.assertEqual(response.headers["Retry-After"], "1")
        self.assertEqual(self.client.get("/v1/me", headers=bob).status_code, 200)  # bob isn't affected
        self.clock.now += 1  # one request refills
        self.assertEqual(self.client.get("/v1/me", headers=alice).status_code, 200)
        self.assertEqual(self.client.get("/v1/me", headers=alice).status_code, 429)

    def test_logins_are_limited_per_address(self):
        for _ in range(2):
            self.assertEqual(self.client.post("/v1/auth", json={"secret": "ps_guess"}).status_code, 401)
        response = self.client.post("/v1/auth", json={"secret": self.secrets["carol"]})
        self.assertEqual((response.status_code, response.headers["Retry-After"]), (429, "10"))
        other = self.client.post(
            "/v1/auth", json={"secret": self.secrets["carol"]}, environ_base={"REMOTE_ADDR": "10.0.0.9"}
        )
        self.assertEqual(other.status_code, 200)
        self.clock.now += 10
        self.assertEqual(
            self.client.post("/v1/auth", json={"secret": self.secrets["carol"]}).status_code, 200
        )

    def test_health_and_spec_are_not_limited(self):
        for _ in range(10):
            self.assertEqual(self.client.get("/healthz").status_code, 200)
            self.assertEqual(self.client.get("/v1/openapi.json").status_code, 200)


class RateLimiterTest(unittest.TestCase):
    def test_bucket(self):
        from friendslop.ratelimit import RateLimiter

        clock = Clock()
        limiter = RateLimiter(burst=2, per_second=0.5, clock=clock)
        self.assertEqual([limiter.take("k") for _ in range(2)], [0, 0])
        self.assertAlmostEqual(limiter.take("k"), 2.0)  # one token takes 2 s at 0.5/s
        clock.now += 1
        self.assertAlmostEqual(limiter.take("k"), 1.0)
        clock.now += 100
        self.assertEqual([limiter.take("k") for _ in range(2)], [0, 0])  # refills only up to the burst
        self.assertGreater(limiter.take("k"), 0)
        self.assertEqual(RateLimiter.retry_after(0.2), 1)
        self.assertEqual(RateLimiter.retry_after(2.01), 3)

    def test_idle_keys_are_forgotten(self):
        from friendslop import ratelimit

        clock = Clock()
        limiter = ratelimit.RateLimiter(burst=1, per_second=1, clock=clock)
        with mock.patch.object(ratelimit, "MAX_KEYS", 3):
            for key in "abc":
                limiter.take(key)
            clock.now += 5
            limiter.take("d")
        self.assertEqual(set(limiter._buckets), {"d"})


if __name__ == "__main__":
    unittest.main()


class DocsPageTest(ApiTestCase):
    def test_docs_page(self):
        from friendslop.docs_page import SWAGGER_UI_VERSION

        response = self.client.get("/v1/docs")
        self.assertEqual((response.status_code, response.mimetype), (200, "text/html"))
        page = response.get_data(as_text=True)
        self.assertIn('url: "/v1/openapi.json"', page)
        self.assertIn(f"swagger-ui-dist@{SWAGGER_UI_VERSION}/swagger-ui-bundle.js", page)
        self.assertEqual(page.count('integrity="sha384-'), 2)  # the CDN files are pinned by hash

    def test_content_security_policy_allows_only_the_pinned_files_and_the_start_script(self):
        import base64
        import hashlib
        import re

        response = self.client.get("/v1/docs")
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("default-src 'none'", policy)
        self.assertIn("connect-src 'self'", policy)
        inline = re.search(r"<script>(.*?)</script>", response.get_data(as_text=True), re.S).group(1)
        digest = base64.b64encode(hashlib.sha256(inline.encode()).digest()).decode()
        self.assertIn(f"'sha256-{digest}'", policy)  # the inline script is allowed exactly as it is

    def test_short_address_redirects(self):
        response = self.client.get("/docs")
        self.assertEqual((response.status_code, response.headers["Location"]), (302, "/v1/docs"))

    def test_needs_no_login_and_is_not_rate_limited(self):
        from friendslop.server import Limits, create_app

        client = create_app(self.service, Limits(burst=1, per_second=0.001)).test_client()
        self.assertEqual({client.get("/v1/docs").status_code for _ in range(5)}, {200})
