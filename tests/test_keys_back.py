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

        with mock.patch.dict(os.environ, env, clear=True), \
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

    def test_lend_in_workos_mode_sends_invitation_first(self):
        tmp, house = fresh_house()
        env = {"WORKOS_API_KEY": "sk_test", "WORKOS_CLIENT_ID": "client_1",
               "WORKOS_ORG_ID": "org_house"}
        today = dt.date.today()
        with mock.patch.dict(os.environ, env, clear=True), \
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
        with mock.patch.dict(os.environ, env, clear=True), \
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
        with mock.patch.dict(os.environ, env, clear=True), \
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
        self.assertIn("KEYS BACK", page)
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

        with mock.patch.dict(os.environ, env, clear=True), \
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
        with mock.patch.dict(os.environ, env, clear=True), \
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
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(workos_client, "create_membership",
                                  return_value={"id": "om_maya"}) as create, \
                mock.patch.object(workos_client, "send_invitation") as send:
            status, result = self.house.lend(
                "Maya R.", "maya@example.com", "cat_sitter", ["cat", "wifi"],
                today.isoformat(),
                (today + dt.timedelta(days=2)).isoformat(), "",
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
        with mock.patch.dict(os.environ, env, clear=True), \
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


if __name__ == "__main__":
    unittest.main()
