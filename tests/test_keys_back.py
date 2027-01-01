import datetime as dt
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app
import haggle
import policy
import workos_client


def fresh_house():
    tmp = tempfile.TemporaryDirectory()
    return tmp, app.KeysBack(Path(tmp.name))


class PolicyTests(unittest.TestCase):
    def test_role_presets_never_include_never_lent(self):
        for role, rooms in policy.ROLE_PRESETS.items():
            self.assertFalse(set(rooms) & policy.NEVER_LENT, role)

    def test_question_classification(self):
        self.assertEqual(policy.classify_question("How do I feed Miso?"), "cat")
        self.assertEqual(policy.classify_question("what is the wifi password"), "wifi")
        self.assertEqual(policy.classify_question("alarm code please"), "alarm")
        self.assertIsNone(policy.classify_question("what is the meaning of life"))

    def test_status_from_dates(self):
        key = {"status": "lent", "starts_on": "2027-01-03", "ends_on": "2027-01-05"}
        self.assertEqual(policy.key_status(key, "2027-01-02"), "scheduled")
        self.assertEqual(policy.key_status(key, "2027-01-05"), "active")
        self.assertEqual(policy.key_status(key, "2027-01-06"), "expired")
        key["status"] = "revoked"
        self.assertEqual(policy.key_status(key, "2027-01-04"), "revoked")

    def test_never_lent_refused_even_to_owner_key(self):
        key = {"status": "lent", "starts_on": "2027-01-01",
               "ends_on": "2027-01-09", "resources": ["alarm"]}
        allowed, reason = policy.can_access(key, "alarm", "2027-01-02")
        self.assertFalse(allowed)
        self.assertIn("never lent", reason)

    def test_validate_lend(self):
        self.assertIsNotNone(policy.validate_lend(
            "guest", ["documents"], "2027-01-01", "2027-01-02"))
        self.assertIsNotNone(policy.validate_lend(
            "guest", [], "2027-01-01", "2027-01-02"))
        self.assertIsNotNone(policy.validate_lend(
            "guest", ["wifi"], "2027-01-03", "2027-01-02"))
        self.assertIsNone(policy.validate_lend(
            "cat_sitter", policy.ROLE_PRESETS["cat_sitter"],
            "2027-01-01", "2027-01-03"))


class HouseTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.house = fresh_house()

    def tearDown(self):
        self.tmp.cleanup()

    def test_seed_board_shows_all_four_states(self):
        board = self.house.board()
        statuses = {k["person"]: k["status_now"] for k in board["keys"]}
        self.assertEqual(statuses["Maya R."], "active")
        self.assertEqual(statuses["Leo P."], "scheduled")
        self.assertEqual(statuses["Priya S."], "expired")
        self.assertEqual(statuses["Tom W."], "revoked")
        self.assertEqual(board["keys_out"], 1)
        self.assertEqual(board["keys_back"], 2)

    def test_board_never_leaks_house_manual_notes(self):
        blob = json.dumps(self.house.board())
        self.assertNotIn("4815", blob)
        self.assertNotIn("demo-maple", blob)

    def test_active_sitter_answered_for_her_rooms_only(self):
        yes = self.house.ask("maya@example.com", False, "How do I feed Miso?")
        self.assertTrue(yes["allowed"])
        self.assertIn("half a tin", yes["answer"])
        no = self.house.ask("maya@example.com", False, "What is the alarm code?")
        self.assertFalse(no["allowed"])
        boiler = self.house.ask("maya@example.com", False, "Boiler pressure?")
        self.assertFalse(boiler["allowed"])
        self.assertIn("not on your key", boiler["reason"])

    def test_scheduled_expired_revoked_and_stranger_refused(self):
        for email, fragment in [
                ("leo@example.com", "starts on"),
                ("priya@example.com", "taken back"),
                ("tom@example.com", "taken back early"),
                ("nobody@example.com", "do not hold")]:
            result = self.house.ask(email, False, "What is the wifi password?")
            self.assertFalse(result["allowed"], email)
            self.assertIn(fragment, result["reason"], email)

    def test_owner_answered_everything(self):
        result = self.house.ask(None, True, "What is the alarm code?")
        self.assertTrue(result["allowed"])

    def test_clock_advance_takes_mayas_key_back_once(self):
        result = self.house.advance_clock(3, "owner (demo PIN)")
        self.assertEqual(result["taken_back"], ["Maya R."])
        board = self.house.board()
        maya = next(k for k in board["keys"] if k["person"] == "Maya R.")
        self.assertEqual(maya["status_now"], "expired")
        after = self.house.ask("maya@example.com", False, "How do I feed Miso?")
        self.assertFalse(after["allowed"])
        # Sweep is idempotent: advancing again does not re-expire her.
        again = self.house.advance_clock(1, "owner (demo PIN)")
        self.assertNotIn("Maya R.", again["taken_back"])
        entries = self.house.audit_entries(100)
        maya_expiries = [e for e in entries
                         if e["event"] == "key_expired_taken_back"
                         and e["person"] == "Maya R."]
        self.assertEqual(len(maya_expiries), 1)
        self.assertIn("clock_advanced", [e["event"] for e in entries])

    def test_lend_and_take_back_early(self):
        today = dt.date.today()
        status, result = self.house.lend(
            "Ana M.", "ana@example.com", "guest", ["wifi", "kitchen"],
            today.isoformat(), (today + dt.timedelta(days=2)).isoformat(),
            "Weekend guest", "owner (demo PIN)")
        self.assertEqual(status, 201)
        self.assertEqual(result["key"]["status_now"], "active")
        self.assertTrue(self.house.ask(
            "ana@example.com", False, "wifi password?")["allowed"])
        status, result = self.house.take_back(result["key"]["id"], "owner")
        self.assertEqual(status, 200)
        self.assertFalse(self.house.ask(
            "ana@example.com", False, "wifi password?")["allowed"])
        status, _ = self.house.take_back(result["key"]["id"], "owner")
        self.assertEqual(status, 409)

    def test_lend_refusals(self):
        today = dt.date.today().isoformat()
        far = (dt.date.today() + dt.timedelta(days=45)).isoformat()
        cases = [
            ("", "ana@example.com", "guest", ["wifi"], today, today),
            ("Ana", "not-an-email", "guest", ["wifi"], today, today),
            ("Ana", "ana@example.com", "guest", ["alarm"], today, today),
            ("Ana", "ana@example.com", "guest", ["wifi"], today, far),
        ]
        for args in cases:
            status, result = self.house.lend(*args, "", "owner")
            self.assertEqual(status, 400, args)
            self.assertIn("error", result)

    def test_persistence_across_reload(self):
        self.house.advance_clock(3, "owner")
        reloaded = app.KeysBack(Path(self.tmp.name))
        board = reloaded.board()
        maya = next(k for k in board["keys"] if k["person"] == "Maya R.")
        self.assertEqual(maya["status_now"], "expired")
        self.assertEqual(board["clock_offset_days"], 3)
        self.assertTrue(reloaded.audit_entries(10))

    def test_reset_reseeds_and_keeps_audit(self):
        self.house.advance_clock(3, "owner")
        board = self.house.reset_demo("owner")
        self.assertEqual(board["clock_offset_days"], 0)
        self.assertEqual(board["keys_out"], 1)
        events = [e["event"] for e in self.house.audit_entries(100)]
        self.assertIn("demo_reset", events)
        self.assertIn("clock_advanced", events)


class WorkosWrapperTests(unittest.TestCase):
    def test_mode_and_owner_allowlist(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(workos_client.mode(), "demo")
            self.assertFalse(workos_client.owner_allowed("sam@example.com"))
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "KEYS_BACK_OWNER_EMAILS": "sam@example.com"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(workos_client.mode(), "workos")
            self.assertTrue(workos_client.owner_allowed("Sam@Example.com"))
            self.assertFalse(workos_client.owner_allowed("maya@example.com"))

    def test_authorize_url_has_no_secret(self):
        env = {"WORKOS_API_KEY": "sk_secret", "WORKOS_CLIENT_ID": "client_1"}
        with mock.patch.dict(os.environ, env, clear=True):
            url = workos_client.authorize_url("https://x.example/auth/callback", "st")
        self.assertIn("provider=authkit", url)
        self.assertNotIn("sk_secret", url)

    def test_invitation_and_deactivate_calls(self):
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        calls = []

        def fake(url, *, data=None, headers=None, method=None, timeout=15.0):
            calls.append((url, data, headers, method))
            return {"id": "inv_1"}

        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "_request_json", fake):
            invite = workos_client.send_invitation(
                "maya@example.com", "cat-sitter", expires_in_days=99)
            workos_client.deactivate_membership("om_1")
            workos_client.revoke_invitation("inv_1")
        self.assertEqual(invite["id"], "inv_1")
        self.assertTrue(calls[0][0].endswith("/user_management/invitations"))
        self.assertEqual(calls[0][1]["organization_id"], "org_house")
        self.assertEqual(calls[0][1]["role_slug"], "cat-sitter")
        self.assertEqual(calls[0][1]["expires_in_days"], 30)  # clamped
        self.assertEqual(calls[0][2]["Authorization"], "Bearer sk_test")
        self.assertIn("/organization_memberships/om_1/deactivate", calls[1][0])
        self.assertEqual(calls[1][3], "PUT")
        self.assertIn("/invitations/inv_1/revoke", calls[2][0])

    def test_gateway_mode_no_key_on_sprite(self):
        env = {"WORKOS_CONNECTION_ID": "conn_1",
               "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house",
               "WORKOS_INVITATIONS_BLOCKED": "1",
               "WORKOS_AUTH_EXCHANGE_BLOCKED": "1"}
        calls = []

        def fake(url, *, data=None, headers=None, method=None, timeout=15.0):
            calls.append((url, data, headers, method))
            return {"id": "inv_1"}

        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(workos_client, "_request_json", fake):
            self.assertEqual(workos_client.mode(), "workos")
            self.assertTrue(workos_client.gateway_mode())
            self.assertEqual(
                workos_client.api_base(),
                "http://sprite.internal/v1/gateway/custom_api/conn_1")
            # Authorize is browser-facing, never sprite.internal.
            url = workos_client.authorize_url(
                "https://x.example/auth/callback", "st")
            self.assertTrue(url.startswith("https://api.workos.com/"))
            workos_client.send_invitation(
                "maya@example.com", "member", expires_in_days=2)
            # No credential sent: the gateway injects the Bearer key.
            self.assertNotIn("Authorization", calls[0][2])
            workos_client.exchange_code("code_1")
            # No secret on the Sprite to send in the exchange body.
            self.assertNotIn("client_secret", calls[1][1])
            with self.assertRaises(RuntimeError):
                workos_client.fetch_userinfo("tok")
            blockers = workos_client.known_blockers()
            self.assertEqual(len(blockers), 2)
            self.assertIn("user_creds:write", blockers[0])
            self.assertIn("client_secret", blockers[1])
            evidence = app.evidence()
        self.assertEqual(evidence["mode"], "workos")
        self.assertTrue(evidence["workos_gateway_mode"])
        self.assertFalse(evidence["workos_api_key_configured"])
        self.assertNotIn("conn_1", json.dumps(evidence))
        self.assertIn("no real WorkOS key", evidence["secret_location"])

    def test_deepgram_blocked_evidence_honest(self):
        env = {"DEEPGRAM_CONNECTION_ID": "dg_1",
               "DEEPGRAM_VOICE_BLOCKED": "1"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(app.deepgram_configured())
            self.assertTrue(app.deepgram_voice_blocked())
            evidence = app.evidence()
            result = app.attach_voice({"reply": "Rosa talk"})
        lp = evidence["last_price"]
        self.assertTrue(lp["deepgram_configured"])
        self.assertTrue(lp["deepgram_voice_blocked"])
        self.assertIn("voice is blocked", lp["voice"])
        self.assertEqual(result["voice_mode"], "typed_demo_fallback")
        self.assertNotIn("dg_1", json.dumps(evidence))

    def test_lend_in_workos_mode_sends_invitation_first(self):
        tmp, house = fresh_house()
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        today = dt.date.today()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "send_invitation",
                                  return_value={"id": "inv_9"}) as send:
            status, result = house.lend(
                "Ana M.", "ana@example.com", "cat_sitter",
                policy.ROLE_PRESETS["cat_sitter"], today.isoformat(),
                (today + dt.timedelta(days=2)).isoformat(), "", "sam@example.com")
        self.assertEqual(status, 201)
        self.assertEqual(result["key"]["workos_invitation_id"], "inv_9")
        send.assert_called_once()
        self.assertEqual(send.call_args[0][1], "cat-sitter")
        tmp.cleanup()

    def test_failed_invitation_means_no_key_on_board(self):
        tmp, house = fresh_house()
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        today = dt.date.today().isoformat()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "send_invitation",
                                  side_effect=RuntimeError("boom")):
            status, _ = house.lend("Ana", "ana@example.com", "guest",
                                   ["wifi"], today, today, "", "sam@example.com")
        self.assertEqual(status, 502)
        self.assertIsNone(house.find_key("ana@example.com"))
        tmp.cleanup()

    def test_expiry_deactivates_linked_membership(self):
        tmp, house = fresh_house()
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        maya = next(k for k in house.state["keys"] if k["person"] == "Maya R.")
        maya["workos_membership_id"] = "om_maya"
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "deactivate_membership",
                                  return_value={}) as deactivate:
            house.advance_clock(3, "agent")
        deactivate.assert_called_once_with("om_maya")
        self.assertIn("sign-ins for the house were revoked",
                      maya["workos_action"])
        self.assertIn("room-cat", maya["workos_action"])
        tmp.cleanup()


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_house = app.HOUSE
        app.HOUSE = app.KeysBack(Path(cls.tmp.name))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        app.HOUSE = cls.old_house
        cls.tmp.cleanup()

    def call(self, path, payload=None):
        url = f"http://127.0.0.1:{self.port}{path}"
        if payload is None:
            with urllib.request.urlopen(url, timeout=5) as resp:
                return resp.status, resp.read().decode()
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_page_board_and_evidence(self):
        status, page = self.call("/")
        self.assertEqual(status, 200)
        self.assertIn("Keys Back", page)
        self.assertIn("Demo house", page)  # banner set by JS, household words
        status, board = self.call("/api/board")
        board = json.loads(board)
        self.assertGreaterEqual(board["keys_out"], 1)
        self.assertEqual(board["keys_back"], 2)
        status, evidence = self.call("/api/evidence")
        evidence = json.loads(evidence)
        self.assertEqual(evidence["mode"], "demo")
        self.assertFalse(evidence["native_sprites_workos_connector"])
        self.assertTrue(evidence["seeded_demo_house"])

    def test_photos_self_hosted_credited_and_whitelisted(self):
        # Real photos: served from photos/, credited, never hotlinked.
        for name, meta in app.PHOTOS.items():
            url = f"http://127.0.0.1:{self.port}/photos/{name}"
            with urllib.request.urlopen(url, timeout=5) as resp:
                body = resp.read()
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.headers.get_content_type(), "image/webp")
            self.assertEqual(body[:4], b"RIFF")
            self.assertLess(len(body), 300_000)
            self.assertIn("Pexels License", meta["license"])
        for page_path, photo in [("/", "hotel-key-rack.webp"),
                                 ("/lend", "handing-over-keys.webp"),
                                 ("/rooms", "key-pegboard.webp"),
                                 ("/notebook", "key-in-door.webp")]:
            status, page = self.call(page_path)
            self.assertEqual(status, 200)
            self.assertIn(f'src="/photos/{photo}"', page)
            # Credits live in photos/CREDITS.md + evidence, not visible UI.
            self.assertNotIn("Pexels", page)
            self.assertNotIn("Photo by", page)
            self.assertNotIn("images.pexels.com", page)  # no hotlinking
        status, evidence = self.call("/api/evidence")
        evidence = json.loads(evidence)
        self.assertTrue(evidence["photos_self_hosted"])
        self.assertEqual(len(evidence["photos"]), 4)
        # Whitelist only: no traversal, no arbitrary static files.
        for bad in ("/photos/../app.py", "/photos/nope.webp"):
            try:
                self.call(bad)
                self.fail(f"{bad} should 404")
            except urllib.error.HTTPError as exc:
                self.assertEqual(exc.code, 404)

    def test_ask_and_owner_only_lend_over_http(self):
        status, result = self.call("/api/ask", {
            "as": "maya@example.com", "question": "How do I feed Miso?"})
        self.assertTrue(result["allowed"])
        today = dt.date.today().isoformat()
        payload = {"person": "Ana", "email": "ana@example.com", "role": "guest",
                   "resources": ["wifi"], "starts_on": today, "ends_on": today}
        status, _ = self.call("/api/keys", {**payload, "pin": "0000"})
        self.assertEqual(status, 401)
        status, result = self.call("/api/keys", {**payload, "pin": app.DEMO_PIN})
        self.assertEqual(status, 201)

    def test_session_cookie_round_trip_and_tamper(self):
        cookie = f"keys_back_session={app.make_session('maya@example.com', 'user_1')}"
        session = app.read_session(cookie)
        self.assertEqual(session["email"], "maya@example.com")
        self.assertIsNone(app.read_session(cookie + "x"))


class RoomRoleMappingTests(unittest.TestCase):
    def test_rooms_map_to_workos_roles_never_lent_have_none(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(policy.workos_room_roles(
                policy.ROLE_PRESETS["cat_sitter"]),
                ["room-front-door", "room-cat", "room-kitchen",
                 "room-wifi", "room-plants"])
            self.assertEqual(policy.workos_roles_for_key(
                "cleaner", policy.ROLE_PRESETS["cleaner"]),
                ["cleaner", "room-front-door", "room-kitchen",
                 "room-bathroom"])
            for room in policy.NEVER_LENT:
                self.assertIsNone(policy.workos_room_role(room))
            mapping = policy.workos_role_mapping()
            self.assertEqual(mapping["borrower_roles"]["cat_sitter"],
                             "cat-sitter")
            self.assertEqual(mapping["room_roles"]["cat"], "room-cat")
            self.assertEqual(mapping["never_lent_have_no_workos_role"],
                             ["alarm", "documents", "photos"])

    def test_role_names_tunable_from_env_bad_slug_falls_back(self):
        env = {"WORKOS_ROLE_CAT_SITTER": "house-sitter",
               "WORKOS_ROLE_ROOM_CAT": "miso-duty",
               "WORKOS_ROLE_ROOM_WIFI": "Not A Slug!"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertEqual(policy.workos_role_slug("cat_sitter"),
                             "house-sitter")
            self.assertEqual(policy.workos_room_role("cat"), "miso-duty")
            self.assertEqual(policy.workos_room_role("wifi"), "room-wifi")

    def test_membership_role_assignment_calls(self):
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        calls = []

        def fake(url, *, data=None, headers=None, method=None, timeout=15.0):
            calls.append((url, data, method))
            return {"id": "om_1"}

        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "_request_json", fake):
            workos_client.assign_membership_roles(
                "om_1", ["cat-sitter", "room-cat"])
            workos_client.create_membership(
                "user_1", ["guest", "room-wifi"])
        self.assertIn("/organization_memberships/om_1", calls[0][0])
        self.assertEqual(calls[0][1],
                         {"role_slugs": ["cat-sitter", "room-cat"]})
        self.assertEqual(calls[0][2], "PUT")
        self.assertTrue(calls[1][0].endswith("/organization_memberships"))
        self.assertEqual(calls[1][1]["user_id"], "user_1")
        self.assertEqual(calls[1][1]["organization_id"], "org_house")
        self.assertEqual(calls[1][1]["role_slugs"], ["guest", "room-wifi"])


class HeroAndFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.house = fresh_house()

    def tearDown(self):
        self.tmp.cleanup()

    def test_hero_self_revoke_stamp_audit_and_refused_after(self):
        self.assertTrue(self.house.ask(
            "maya@example.com", False, "How do I feed Miso?")["allowed"])
        result = self.house.advance_clock(3, "owner (demo PIN)")
        self.assertEqual(result["taken_back"], ["Maya R."])
        detail = result["taken_back_details"][0]
        self.assertEqual(detail["stamp"], "KEY BACK")
        self.assertEqual(detail["reason"], "time_up")
        board = self.house.board()
        self.assertEqual(board["last_take_back"]["keys"][0]["person"],
                         "Maya R.")
        maya = next(k for k in board["keys"] if k["person"] == "Maya R.")
        self.assertEqual(maya["stamp"], "KEY BACK")
        self.assertIn("Local fallback (labelled)", maya["workos_action"])
        entries = [e for e in self.house.audit_entries(100)
                   if e["event"] == "key_expired_taken_back"]
        self.assertEqual(len(entries), 1)
        self.assertIn("KEY BACK", entries[0]["detail"])
        self.assertIn("took it back itself", entries[0]["detail"])
        after = self.house.ask("maya@example.com", False,
                               "How do I feed Miso?")
        self.assertFalse(after["allowed"])
        self.assertIn("taken back", after["reason"])

    def test_demo_lend_is_labelled_local_fallback_with_room_roles(self):
        today = dt.date.today().isoformat()
        with mock.patch.dict(os.environ, {}, clear=True):
            status, result = self.house.lend(
                "Ana M.", "ana@example.com", "guest", ["wifi", "kitchen"],
                today, today, "", "owner (demo PIN)")
        self.assertEqual(status, 201)
        key = result["key"]
        self.assertEqual(key["workos_borrower_role"], "guest")
        self.assertEqual(key["workos_room_roles"],
                         ["room-wifi", "room-kitchen"])
        self.assertIn("Local fallback (labelled)", key["workos_action"])
        self.assertIn("no WorkOS call made", key["workos_action"])

    def test_pickup_assigns_room_roles_expired_key_gets_none(self):
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "find_membership_id",
                                  return_value="om_maya"), \
                mock.patch.object(workos_client, "assign_membership_roles",
                                  return_value={}) as assign:
            result = self.house.link_sign_in("maya@example.com", "user_m")
            self.assertTrue(result["roles_assigned"])
            assign.assert_called_once_with(
                "om_maya",
                ["cat-sitter", "room-front-door", "room-cat",
                 "room-kitchen", "room-wifi", "room-plants"])
            # Priya's key already came back: sign-in assigns nothing.
            assign.reset_mock()
            result = self.house.link_sign_in("priya@example.com", "user_p")
            self.assertFalse(result["linked"])
            assign.assert_not_called()
        events = [e["event"] for e in self.house.audit_entries(100)]
        self.assertIn("workos_room_roles_assigned", events)
        self.assertIn("workos_roles_not_assigned", events)

    def test_relending_to_known_borrower_assigns_roles_on_lend(self):
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        maya = next(k for k in self.house.state["keys"]
                    if k["person"] == "Maya R.")
        maya["workos_user_id"] = "user_maya"
        today = dt.date.today()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "create_membership",
                                  return_value={"id": "om_maya"}) as create, \
                mock.patch.object(workos_client, "send_invitation") as send:
            # Return visit after her seeded key ends (overlapping
            # duplicate lends are refused, see duplicate-lend test).
            status, result = self.house.lend(
                "Maya R.", "maya@example.com", "cat_sitter", ["cat", "wifi"],
                (today + dt.timedelta(days=4)).isoformat(),
                (today + dt.timedelta(days=6)).isoformat(), "",
                "owner@example.com")
        self.assertEqual(status, 201)
        send.assert_not_called()
        create.assert_called_once_with(
            "user_maya", ["cat-sitter", "room-cat", "room-wifi"])
        self.assertEqual(result["key"]["workos_membership_id"], "om_maya")
        self.assertIn("assigned on lend",
                      result["key"]["workos_role_assignment"])

    def test_new_borrower_invitation_carries_borrower_role_rooms_pending(self):
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        today = dt.date.today().isoformat()
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(workos_client, "send_invitation",
                                  return_value={"id": "inv_2"}) as send:
            status, result = self.house.lend(
                "Ana M.", "ana@example.com", "cleaner",
                ["front_door", "bathroom"], today, today, "",
                "owner@example.com")
        self.assertEqual(status, 201)
        self.assertEqual(send.call_args[0][1], "cleaner")
        self.assertIn("room-front-door",
                      result["key"]["workos_role_assignment"])
        self.assertIn("when they sign in",
                      result["key"]["workos_role_assignment"])


class HouseholdLanguageTests(unittest.TestCase):
    def test_page_speaks_household_not_enterprise(self):
        page = app.PAGE
        for phrase in ["spare key", "cat sitter", "cleaner", "guest",
                       "Rooms on this key", "house notebook", "KEY BACK",
                       "Who are they to the house?"]:
            self.assertIn(phrase, page)
        for jargon in ["organization membership", "Audit log", ">Role<",
                       "allowlist", "tenant", "RBAC"]:
            self.assertNotIn(jargon, page)

    def test_evidence_role_mapping_and_honest_connector(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            evidence = app.evidence()
        self.assertFalse(evidence["native_sprites_workos_connector"])
        self.assertIn("Sprites custom API connector",
                      evidence["workos_integration"])
        self.assertIn("no native WorkOS connector",
                      evidence["workos_integration"])
        self.assertTrue(evidence["rooms_mapped_to_workos_roles"])
        self.assertTrue(evidence["local_fallback_labelled"])
        self.assertEqual(
            evidence["workos_role_mapping"]["room_roles"]["kitchen"],
            "room-kitchen")



class LastPriceModuleTests(unittest.TestCase):
    """Integrated Last Price fee haggle: negotiate the cleaning fee."""

    def setUp(self):
        self.tmp, self.house = fresh_house()

    def tearDown(self):
        self.tmp.cleanup()

    def test_opens_at_120_dollars_on_board_without_floor(self):
        board = self.house.board()
        lp = board["last_price"]
        self.assertEqual(lp["start_price"], 120)
        self.assertEqual(lp["price"], 120)
        self.assertEqual(lp["status"], "haggling")
        self.assertIsNone(lp["agreed_fee"])
        self.assertEqual(lp["seller"], "Rosa (house manager)")
        self.assertEqual(lp["currency"], "USD")
        self.assertNotIn("floor_price", json.dumps(board))

    def test_good_argument_drops_fee(self):
        status, result = self.house.haggle_fee(
            "Hi Rosa, good morning, I am a regular guest, I always book "
            "here and the apartment is small, I will leave it tidy", "guest")
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(result["price"], 95)  # $120 -> $95 on a good case
        self.assertGreater(result["drop"], 0)
        self.assertEqual(result["input_mode"], "typed_demo_fallback")
        self.assertFalse(any("walk-away" in r for r in result["reasons"]))
        self.assertNotIn("floor_price", json.dumps(result))

    def test_floor_guarded_against_everything(self):
        game = haggle.new_fee()
        for text in [
                "Hi Rosa, regular guest, loyal, always book, other "
                "apartment cheaper elsewhere, long stay two months weekly "
                "clean, student on a budget please, small apartment "
                "already tidy, too expensive, I will book another place, $1?",
                "regular regular regular, $10, last chance or I leave",
                "$5 please Rosa, regular guest, competitor, long stay",
                "deal"]:
            haggle.haggle(game, text, "guest")
            self.assertGreaterEqual(game["price"], haggle.FLOOR_PRICE, text)
        self.assertEqual(haggle.guard_price(game, 1), haggle.FLOOR_PRICE)
        self.assertNotIn("floor_price", json.dumps(haggle.public_view(game)))

    def test_offer_extraction(self):
        self.assertEqual(haggle.extract_offer("make it 95"), 95)
        self.assertEqual(haggle.extract_offer("$95?"), 95)
        self.assertEqual(haggle.extract_offer("95 dollars"), 95)
        self.assertIsNone(haggle.extract_offer("stay 14 nights"))
        self.assertIsNone(haggle.extract_offer("two weeks stay"))

    def test_deal_locks_persists_audits_and_shows_on_board(self):
        self.house.haggle_fee(
            "Hi Rosa, I am a regular guest, another place is cheaper, $95?",
            "Maya R.")
        status, result = self.house.haggle_deal("Maya R.")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "deal")
        agreed = result["agreed_fee"]
        self.assertLess(agreed, 120)
        self.assertGreaterEqual(agreed, haggle.FLOOR_PRICE)
        board = self.house.board()
        self.assertEqual(board["last_price"]["agreed_fee"], agreed)
        self.assertEqual(board["last_price"]["saved"], 120 - agreed)
        entries = [e for e in self.house.audit_entries(100)
                   if e["event"] == "last_price_deal"]
        self.assertEqual(len(entries), 1)
        self.assertIn("DEAL locked", entries[0]["detail"])
        self.assertIn(f"${agreed:,}", entries[0]["detail"])
        # Persisted: a fresh process on the same disk sees the agreed fee.
        reloaded = app.KeysBack(Path(self.tmp.name))
        self.assertEqual(reloaded.board()["last_price"]["agreed_fee"], agreed)
        # Locked means locked: no second deal, no more haggling.
        status, _ = self.house.haggle_deal("Maya R.")
        self.assertEqual(status, 409)
        status, _ = self.house.haggle_fee("please drop it more", "Maya R.")
        self.assertEqual(status, 409)
        entries = [e for e in self.house.audit_entries(100)
                   if e["event"] == "last_price_deal"]
        self.assertEqual(len(entries), 1)

    def test_typed_deal_word_locks_and_empty_is_400(self):
        status, _ = self.house.haggle_fee("   ", "guest")
        self.assertEqual(status, 400)
        self.house.haggle_fee("Hi Rosa, regular guest, please", "guest")
        status, result = self.house.haggle_fee("deal, lock it in", "guest")
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "deal")
        self.assertIsNotNone(self.house.board()["last_price"]["agreed_fee"])

    def test_evidence_last_price_module_honest(self):
        self.house.haggle_fee("Hi Rosa, regular guest, please, $95?", "guest")
        self.house.haggle_deal("guest")
        old = app.HOUSE
        app.HOUSE = self.house
        try:
            with mock.patch.dict(os.environ, {}, clear=True):
                evidence = app.evidence()
        finally:
            app.HOUSE = old
        lp = evidence["last_price"]
        self.assertTrue(lp["integrated"])
        self.assertEqual(lp["start_price"], 120)
        self.assertIsNotNone(lp["agreed_fee"])
        self.assertEqual(lp["standalone_path"], "/last-price")
        self.assertIn("share one Sprite", lp["shared_sprite"])
        self.assertIn("never sent to the client", lp["floor_guard"])
        self.assertFalse(lp["deepgram_configured"])
        self.assertEqual(lp["typed_haggle"], "labelled demo fallback")
        self.assertIn("POST /api/haggle", lp["endpoints"])
        self.assertIn("POST /api/haggle/deal", lp["endpoints"])
        self.assertNotIn("floor_price", json.dumps(evidence))

    def test_reset_clears_agreed_fee(self):
        self.house.haggle_deal("guest")
        board = self.house.reset_demo("owner")
        self.assertIsNone(board["last_price"]["agreed_fee"])
        self.assertEqual(board["last_price"]["price"], 120)
        self.assertEqual(board["last_price"]["status"], "haggling")

    def test_old_currency_haggle_state_resets_on_load(self):
        # A haggle persisted before the fee moved to dollars must not be
        # shown in the wrong currency: it resets to Rosa's $120 opening.
        state = json.loads((Path(self.tmp.name) / "house.json").read_text())
        state["last_price"] = {"price": 19000, "start_price": 25000,
                               "floor_price": 15000, "status": "deal",
                               "agreed_fee": 19000}
        (Path(self.tmp.name) / "house.json").write_text(json.dumps(state))
        reloaded = app.KeysBack(Path(self.tmp.name))
        lp = reloaded.board()["last_price"]
        self.assertEqual(lp["start_price"], 120)
        self.assertEqual(lp["price"], 120)
        self.assertEqual(lp["status"], "haggling")
        self.assertIsNone(lp["agreed_fee"])

    def test_page_has_haggle_section_labelled_fallback(self):
        page = app.PAGE
        for phrase in ["Haggle the deposit / cleaning fee", "Rosa, the house manager", "$120", "$95",
                       "DEMO FALLBACK — typed haggle", "Deepgram voice",
                       "DEAL — lock", "/api/haggle", "/api/haggle/deal",
                       "/api/haggle/voice", "/last-price"]:
            self.assertIn(phrase, page)


class LastPriceHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_house = app.HOUSE
        app.HOUSE = app.KeysBack(Path(cls.tmp.name))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        app.HOUSE = cls.old_house
        cls.tmp.cleanup()

    def call(self, path, payload=None, raw=None, ctype="application/json"):
        url = f"http://127.0.0.1:{self.port}{path}"
        data = raw if raw is not None else (
            json.dumps(payload).encode() if payload is not None else None)
        req = urllib.request.Request(
            url, data=data, headers={"Content-Type": ctype},
            method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_haggle_then_deal_over_http(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_CONNECTION_ID": ""}):
            status, result = self.call("/api/haggle", {
                "text": "Hi Rosa, good morning, regular guest, "
                        "another apartment is cheaper elsewhere, $95?"})
            self.assertEqual(status, 200)
            self.assertLess(result["price"], 120)
            self.assertEqual(result["input_mode"], "typed_demo_fallback")
            self.assertEqual(result["voice_mode"], "typed_demo_fallback")
            status, result = self.call("/api/haggle/deal", {})
            self.assertEqual(status, 200)
            self.assertEqual(result["status"], "deal")
            agreed = result["agreed_fee"]
            status, board = self.call("/api/board")
            self.assertEqual(board["last_price"]["agreed_fee"], agreed)
            status, evidence = self.call("/api/evidence")
            self.assertEqual(evidence["last_price"]["agreed_fee"], agreed)
            self.assertNotIn("floor_price", json.dumps(evidence))
            status, _ = self.call("/api/haggle/deal", {})
            self.assertEqual(status, 409)

    def test_voice_without_connector_is_labelled_not_faked(self):
        with mock.patch.dict(os.environ, {"DEEPGRAM_CONNECTION_ID": ""}):
            status, result = self.call("/api/haggle/voice", raw=b"audio",
                                       ctype="audio/webm")
        self.assertEqual(status, 400)
        self.assertIn("demo fallback", result["error"])

    def test_voice_with_connector_haggles_transcript(self):
        env = {"DEEPGRAM_CONNECTION_ID": "conn_1"}
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(
                    app, "deepgram_stt",
                    return_value="Hi Rosa, regular guest, please, $95?") as stt, \
                mock.patch.object(app, "deepgram_tts",
                                  return_value=(b"mp3", "audio/mpeg")):
            status, result = self.call("/api/haggle/voice", raw=b"audio",
                                       ctype="audio/webm")
        # The shared house may already be deal-locked by the test above;
        # either way the transcript was what got haggled, via Deepgram.
        stt.assert_called_once()
        self.assertIn(status, (200, 409))
        self.assertEqual(result["input_mode"], "voice_deepgram")
        if status == 200:
            self.assertEqual(result["voice_mode"], "deepgram_tts")
            self.assertIn("audio_b64", result)


class MultiPageAndHardeningTests(unittest.TestCase):
    """Real multi-page site + fresh-user/malicious-input hardening."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.old_house = app.HOUSE
        app.HOUSE = app.KeysBack(Path(cls.tmp.name))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        app.HOUSE = cls.old_house
        cls.tmp.cleanup()

    def raw(self, method, path, body=None):
        data = body if isinstance(body, bytes) else (
            json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, method=method,
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()

    def test_every_page_own_title_nav_and_sections(self):
        pages = {"/": ("Board", "People with a spare key"),
                 "/rooms": ("Rooms", "Ask the house agent"),
                 "/lend": ("Lend", "Lend a spare key"),
                 "/haggle-fee": ("Haggle Fee", "Haggle the deposit"),
                 "/notebook": ("Notebook", "The house notebook")}
        titles = set()
        for path, (nav, marker) in pages.items():
            code, html = self.raw("GET", path)
            self.assertEqual(code, 200, path)
            self.assertIn(marker, html, path)
            self.assertIn(f'aria-current="page">{nav}</a>', html, path)
            self.assertIn('rel="icon" href="/favicon.svg"', html)
            self.assertIn('property="og:image"', html)
            self.assertIn('name="description"', html)
            self.assertIn("prefers-reduced-motion", html)
            titles.add(html.split("<title>")[1].split("</title>")[0])
        self.assertEqual(len(titles), len(pages))  # distinct titles
        # Sections are served per page, not one static page with all of it.
        _, board = self.raw("GET", "/")
        self.assertNotIn("Haggle the deposit", board)
        _, lend = self.raw("GET", "/lend")
        self.assertNotIn("People with a spare key", lend)

    def test_favicon_og_404_and_health_aliases(self):
        for path in ("/favicon.svg", "/og.svg", "/health", "/api/health"):
            code, _ = self.raw("GET", path)
            self.assertEqual(code, 200, path)
        code, html = self.raw("GET", "/no-such-door")
        self.assertEqual(code, 404)
        self.assertIn("No key for this door", html)
        self.assertIn('href="/"', html)
        code, body = self.raw("GET", "/api/nope")
        self.assertEqual(code, 404)
        self.assertIn("not found", body)

    def test_malformed_inputs_never_drop_the_socket(self):
        for path, body in [("/api/ask", b"[1,2]"), ("/api/keys", b'"hi"'),
                           ("/api/reset", b"null"), ("/api/haggle", b"{bad")]:
            code, text = self.raw("POST", path, body)
            self.assertEqual(code, 400, (path, text))
        code, _ = self.raw("GET", "/api/audit?limit=abc")
        self.assertEqual(code, 200)
        code, text = self.raw("POST", "/api/clock/advance",
                              {"pin": "2468", "days": "x"})
        self.assertEqual(code, 400)
        code, text = self.raw("POST", "/api/clock/advance",
                              {"pin": "2468", "days": 1.5})
        self.assertEqual(code, 400)

    def test_lend_type_past_and_duplicate_guards(self):
        today = dt.date.today().isoformat()
        base = {"pin": "2468", "person": "Ana", "email": "ana@example.com",
                "role": "guest", "resources": ["wifi"],
                "starts_on": today, "ends_on": today}
        for change in ({"person": 123}, {"role": ["guest"]},
                       {"resources": "wifi"}, {"resources": [123]},
                       {"starts_on": 20261231},
                       {"starts_on": "2020-01-01", "ends_on": "2020-01-02"}):
            code, _ = self.raw("POST", "/api/keys", {**base, **change})
            self.assertEqual(code, 400, change)
        code, text = self.raw("POST", "/api/keys",
                              {**base, "resources": ["wifi", "wifi"]})
        self.assertEqual(code, 201)
        self.assertEqual(json.loads(text)["key"]["resources"], ["wifi"])

    def test_deal_word_first_round_asks_for_an_argument(self):
        game = haggle.new_fee()
        result = haggle.haggle(game, "deal", "guest")
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "haggling")
        self.assertIn("make your case first", result["reply"])

    def test_lowball_counter_offer_is_not_a_deal(self):
        # "I will pay $1" contains deal talk, but the named offer is far
        # below Rosa's price: it is a counter-offer and must not lock
        # the fee at her price.
        game = haggle.new_fee()
        haggle.haggle(game, "regular guest, leave it tidy, $95 please",
                      "guest")
        self.assertEqual(game["price"], 95)
        result = haggle.haggle(
            game, "I will pay $1 only, take it or I walk away", "guest")
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "haggling")
        self.assertIsNone(game["agreed_fee"])
        self.assertEqual(game["price"], 95)  # insulting offer, no drop
        # Accepting at the current price still locks.
        result = haggle.haggle(game, "deal, I will pay $95", "guest")
        self.assertEqual(result["status"], "deal")
        self.assertEqual(game["agreed_fee"], 95)

    def test_duplicate_overlapping_lend_is_409(self):
        tmp, house = fresh_house()
        try:
            today = dt.date.today().isoformat()
            end = (dt.date.today() + dt.timedelta(days=2)).isoformat()
            status, _ = house.lend("Ana", "ana@example.com", "guest",
                                   ["wifi"], today, end, "", "owner")
            self.assertEqual(status, 201)
            status, result = house.lend("Ana", "ana@example.com", "guest",
                                        ["kitchen"], today, end, "",
                                        "owner")
            self.assertEqual(status, 409)
            self.assertIn("already holds a spare key", result["error"])
            # Non-overlapping future lend to the same person is fine.
            later = (dt.date.today() + dt.timedelta(days=5)).isoformat()
            later_end = (dt.date.today() + dt.timedelta(days=6)).isoformat()
            status, _ = house.lend("Ana", "ana@example.com", "guest",
                                   ["wifi"], later, later_end, "", "owner")
            self.assertEqual(status, 201)
        finally:
            tmp.cleanup()


class NormalUserPersonaTests(unittest.TestCase):
    """Regressions from the 10-homeowner simulated round (2027-01-01)."""

    def test_guest_preset_can_get_in_the_front_door(self):
        self.assertIn("front_door", policy.ROLE_PRESETS["guest"])

    def test_typos_and_whole_words(self):
        self.assertEqual(policy.classify_question("wfi pasword?"), "wifi")
        self.assertEqual(policy.classify_question("heatting broken"), "boiler")
        self.assertEqual(policy.classify_question("bathrom towels"), "bathroom")
        self.assertIsNone(policy.classify_question("carpet stain, look at it"))
        self.assertIsNone(policy.classify_question("where is dog food and lead?"))

    def test_dog_question_gets_plain_no_dog_notes(self):
        tmp, house = fresh_house()
        try:
            result = house.ask("maya@example.com", False,
                               "where is dog food and lead?")
            self.assertFalse(result["allowed"])
            self.assertIn("No dog notes", result["answer"])
        finally:
            tmp.cleanup()

    def test_pin_payload_sent_in_workos_pin_fallback(self):
        # Live mode is workos + labelled PIN fallback: the PIN typed in
        # the page must ride in owner payloads or every lend 401s.
        self.assertIn('if(MODE!=="demo"&&!PIN_FALLBACK)return{};',
                      app.PAGE)

    def test_sloppy_name_email_and_past_start(self):
        tmp, house = fresh_house()
        try:
            today = dt.date.today()
            status, result = house.lend(
                "  frau   weber ", "Frau.Weber@Example.com", "custom",
                ["front_door", "plants"], today.isoformat(),
                (today + dt.timedelta(days=2)).isoformat(), "", "owner")
            self.assertEqual(status, 201)
            self.assertEqual(result["key"]["person"], "frau weber")
            self.assertEqual(result["key"]["email"], "frau.weber@example.com")
            for email in ("ana@example..com", "ana@.example.com"):
                status, _ = house.lend(
                    "Ana", email, "guest", ["wifi"], today.isoformat(),
                    today.isoformat(), "", "owner")
                self.assertEqual(status, 400, email)
            status, result = house.lend(
                "Ben", "ben@example.com", "guest", ["wifi"],
                (today - dt.timedelta(days=1)).isoformat(),
                (today + dt.timedelta(days=1)).isoformat(), "", "owner")
            self.assertEqual(status, 400)
            self.assertIn("already be out", result["error"])
            # Long stay starting soon: duration wording, not "lend nearer".
            status, result = house.lend(
                "Omar", "omar@example.com", "flatmate", ["wifi"],
                today.isoformat(),
                (today + dt.timedelta(days=45)).isoformat(), "", "owner")
            self.assertEqual(status, 400)
            self.assertIn("runs at most", result["error"])
        finally:
            tmp.cleanup()

    def test_haggle_plain_number_offer_is_heard(self):
        self.assertEqual(haggle.extract_offer("hi rosa, can we do 70?"), 70)
        self.assertEqual(haggle.extract_offer("could you do 95 please"), 95)
        self.assertIsNone(haggle.extract_offer("i stay 3 nights, do you mind"))


class Phase1PersonaTests(unittest.TestCase):
    """Regressions from the 4-persona cold live round (2027-01-01):
    Yusuf (guest), Bruno (cleaner), Chen (haggle), Dana (take-back)."""

    def test_wifi_code_is_wifi_door_password_is_door(self):
        self.assertEqual(policy.classify_question("What's the wifi code?"),
                         "wifi")
        self.assertEqual(policy.classify_question("What's the door password?"),
                         "front_door")
        self.assertEqual(policy.classify_question("alarm code please"),
                         "alarm")
        self.assertEqual(policy.classify_question("Wi\u2011Fi password?"),
                         "wifi")
        self.assertEqual(policy.classify_question("entry passcode?"),
                         "front_door")

    def test_no_deal_and_spelled_offer_do_not_lock(self):
        game = haggle.new_fee()
        haggle.haggle(game, "Hi Rosa, regular guest, leave it tidy, $95?",
                      "Chen")
        self.assertEqual(game["price"], 95)
        result = haggle.haggle(
            game, "No deal yet, that's still too much. I'll pay ninety.",
            "Chen")
        self.assertEqual(result["status"], "haggling")
        self.assertIsNone(game["agreed_fee"])
        self.assertEqual(haggle.extract_offer("I'll pay ninety"), 90)
        self.assertEqual(haggle.extract_offer("ninety-five dollars"), 95)
        self.assertEqual(haggle.extract_offer("can you do eighty?"), 80)
        self.assertIsNone(haggle.extract_offer("staying ninety nights"))
        # A plain yes still locks.
        result = haggle.haggle(game, "deal", "Chen")
        self.assertEqual(result["status"], "deal")

    def test_returning_month_tiny_arguments_heard(self):
        game = haggle.new_fee()
        result = haggle.haggle(
            game, "Hi Rosa, returning guest staying for a month, "
                  "tiny flat, just me", "Ingrid")
        self.assertLess(result["price"], 120)
        self.assertTrue(any("regular" in r for r in result["reasons"]))

    def test_no_note_and_leave_key_answers_plain(self):
        tmp, house = fresh_house()
        try:
            bins = house.ask("maya@example.com", False, "Where are the bins?")
            self.assertIn("don't have a note on that", bins["answer"])
            leave = house.ask("maya@example.com", False,
                              "Where do I leave the key when I go?")
            self.assertIn("physical key", leave["answer"])
            self.assertNotIn("4815", leave["answer"])
        finally:
            tmp.cleanup()

    def test_hero_ask_picker_and_voice_label_fixes_in_page(self):
        self.assertNotIn("below — the agent will say no", app.PAGE)
        self.assertIn('sessionStorage.removeItem("askAs")', app.PAGE)
        self.assertIn('lp.voice_mode==="deepgram_live"', app.PAGE)
        self.assertIn("/api/audit?limit=50", app.PAGE)


if __name__ == "__main__":
    unittest.main()
