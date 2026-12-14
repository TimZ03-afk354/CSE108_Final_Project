import unittest

from werkzeug.security import check_password_hash

from app import create_app
from models import LoginSession, User, db


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
        self.http = self.app.test_client()
        self.socket = self.app.extensions["socketio"]
        self.credentials = {"username": "QuizFan", "password": "test-password"}
        response = self.http.post("/api/signup", json=self.credentials)
        self.assertEqual(response.status_code, 200)
        self.login = response.get_json()
        self.headers = {"Authorization": "Bearer " + self.login["token"]}

    def client(self):
        return self.socket.test_client(self.app)

    def command(self, client, action, **data):
        return client.emit("command", {"action": action, "data": data}, callback=True)

    def state(self, client):
        return client.get_received()[-1]["args"][0]

    def board_data(self):
        return dict(name="Practice", board={
            "categories": ["Science", "", "", "", ""],
            "clues": {"0-1": {"question": "Red planet?", "answer": "Mars"}},
            "final": {"category": "Math", "question": "5 + 5?", "answer": "10"}
        })

    def test_profile_stats_exclude_custom_games_but_history_keeps_both(self):
        def profile():
            return self.http.get("/api/profile", headers=self.headers).json

        def play(client, action, **data):
            self.assertEqual(self.command(client, action, **data), {"ok": True})

        host, player, guest = self.client(), self.client(), self.client()
        self.command(host, "create", name="Host")
        code = self.state(host)["code"]
        token = self.command(player, "join", code=code, loginToken=self.login["token"])["token"]
        self.command(guest, "join", code=code, name="Guest")
        self.assertEqual(profile()["matches"], [])
        play(host, "start_game")
        play(host, "select_clue", clueId="0-0")
        play(player, "buzz")
        play(host, "judge_answer", correct=True)
        player.disconnect()
        player = self.client()
        self.command(player, "resume", token=token)
        play(host, "next_clue")
        play(host, "start_final")
        play(player, "submit_wager", wager=50)
        play(player, "submit_final_answer", answer="Test")
        play(host, "judge_final", playerId=self.state(player)["me"], correct=True)
        play(host, "finish_game")
        play(host, "finish_game")
        first = profile()
        self.assertEqual(first["stats"], dict(games=1, wins=1, winRate=100, bestScore=250,
                                             averageScore=250, correct=1, attempts=1, accuracy=100))
        self.assertEqual(len(first["matches"]), 1)

        play(host, "update_settings", useCustom=True, answerSeconds=10, customBoard=self.board_data()["board"])
        play(host, "start_game")
        play(host, "select_clue", clueId="0-1")
        play(player, "buzz")
        play(host, "judge_answer", correct=True)
        play(host, "next_clue")
        play(host, "start_final")
        play(player, "submit_wager", wager=400)
        play(player, "submit_final_answer", answer="10")
        play(host, "judge_final", playerId=self.state(player)["me"], correct=True)
        play(host, "finish_game")
        after_custom = profile()
        self.assertEqual(after_custom["stats"], first["stats"])
        self.assertEqual([(m["mode"], m["score"]) for m in after_custom["matches"]],
                         [("Custom", 800), ("Random", 250)])

        play(host, "update_settings", useCustom=False, answerSeconds=10)
        play(host, "start_game")
        play(host, "select_clue", clueId="1-0")
        play(player, "buzz")
        play(host, "judge_answer", correct=False)
        play(host, "end_clue")
        play(host, "next_clue")
        play(host, "start_final")
        play(host, "finish_game")
        play(host, "leave")
        result = profile()
        self.assertEqual(result["matches"][0]["place"], 2)
        self.assertEqual(result["matches"][0]["players"], 2)
        self.assertEqual(result["stats"], dict(games=2, wins=1, winRate=50, bestScore=250,
                                              averageScore=25, correct=1, attempts=2, accuracy=50))

    def test_history_ignores_hosts_and_cancelled_games_and_marks_ties(self):
        self.assertEqual(self.http.get("/api/profile").status_code, 401)
        host, player, guest = self.client(), self.client(), self.client()
        login = self.http.post("/api/signup", json=dict(self.credentials, username="Player")).json
        headers = {"Authorization": "Bearer " + login["token"]}
        self.command(host, "create", loginToken=self.login["token"])
        code = self.state(host)["code"]
        self.command(player, "join", code=code, loginToken=login["token"])
        self.command(guest, "join", code=code, name="Guest")
        for _ in range(11):
            for action in ("start_game", "start_final", "finish_game"):
                self.assertEqual(self.command(host, action), {"ok": True})
        self.command(host, "start_game")
        self.command(host, "leave")
        self.assertEqual(self.http.get("/api/profile", headers=self.headers).json["matches"], [])
        result = self.http.get("/api/profile", headers=headers).json
        self.assertEqual(result["stats"]["games"], 11)
        self.assertEqual(result["stats"]["wins"], 0)
        self.assertIsNone(result["stats"]["accuracy"])
        self.assertEqual(len(result["matches"]), 10)
        self.assertTrue(all(m["tied"] and m["place"] == 1 for m in result["matches"]))
        last = self.http.get("/api/profile", query_string={"before": result["next"]}, headers=headers).json
        self.assertEqual(len(last["matches"]), 1)
        self.assertIsNone(last["next"])
        self.assertEqual(last["stats"], result["stats"])

    def test_saved_board_survives_login_and_is_independent_of_room(self):
        data = self.board_data()
        created = self.http.post("/api/boards", json=data, headers=self.headers)
        self.assertEqual(created.status_code, 201)
        url = "/api/boards/" + created.json["id"]
        self.http.post("/api/logout", headers=self.headers)
        self.assertEqual(self.http.get(url, headers=self.headers).status_code, 401)
        token = self.http.post("/api/login", json=self.credentials).json["token"]
        headers = {"Authorization": "Bearer " + token}
        self.assertEqual(self.http.get("/api/boards", headers=headers).json["boards"], [created.json])
        response = self.http.get(url, headers=headers)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(response.json["board"], data["board"])
        host = self.client()
        self.command(host, "create", loginToken=token)
        self.command(host, "update_settings", answerSeconds=10, useCustom=True, customBoard=response.json["board"])
        self.assertEqual(self.http.patch(url, json={"name": "Review"}, headers=headers).status_code, 200)
        self.assertEqual(self.http.get(url, headers=headers).json["board"], data["board"])
        data["board"]["clues"]["0-1"]["answer"] = "Updated"
        self.assertEqual(self.http.patch(url, json=data, headers=headers).status_code, 200)
        self.assertEqual(self.http.get(url, headers=headers).json["board"], data["board"])
        self.assertEqual(self.http.delete(url, headers=headers).status_code, 200)
        self.assertEqual(self.http.get(url, headers=headers).status_code, 404)
        self.command(self.client(), "join", name="Guest", code=self.state(host)["code"])
        self.command(host, "start_game")
        self.command(host, "select_clue", clueId="0-1")
        self.assertEqual(self.state(host)["clue"]["answer"], "Mars")

    def test_saved_boards_are_private_to_the_account(self):
        data = self.board_data()
        data["user_id"] = 999
        saved = self.http.post("/api/boards", headers=self.headers, json=data).json
        url = "/api/boards/" + saved["id"]
        other = self.http.post("/api/signup", json=dict(self.credentials, username="Other")).json
        headers = {"Authorization": "Bearer " + other["token"]}
        self.assertEqual(self.http.get("/api/boards", headers=headers).json["boards"], [])
        self.assertEqual(self.http.get("/api/boards").status_code, 401)
        self.assertEqual(self.http.post("/api/boards", json=data).status_code, 401)
        for method in ("GET", "PATCH", "DELETE"):
            self.assertEqual(self.http.open(url, method=method, json=data).status_code, 401)
            self.assertEqual(self.http.open(url, method=method, json=data, headers=headers).status_code, 404)
        self.assertEqual(self.http.post("/api/boards", headers=headers, json=data).status_code, 201)
        self.assertEqual(self.http.get(url, headers=self.headers).json["board"], data["board"])

    def test_saved_board_validation_and_duplicate_names(self):
        data = self.board_data()
        saved = self.http.post("/api/boards", headers=self.headers, json=data).json
        url = "/api/boards/" + saved["id"]
        for invalid in [[], {}, {"name": " "}, {"name": "a" * 61}, dict(data, board=None),
                        dict(data, board={"clues": {}})]:
            self.assertEqual(self.http.patch(url, headers=self.headers, json=invalid).status_code, 400)
        duplicate = dict(data, name=" practice ")
        self.assertEqual(self.http.post("/api/boards", headers=self.headers, json=duplicate).status_code, 409)
        self.assertEqual(self.http.get(url, headers=self.headers).json, dict(saved, board=data["board"]))

    def test_signup_unique_salts_validation_and_login(self):
        for username, password in [(" ", "test-password"), ("User", "short")]:
            response = self.http.post("/api/signup", json=dict(username=username, password=password))
            self.assertEqual(response.status_code, 400)
        lower = dict(self.credentials, username=" quizfan ")
        self.assertEqual(self.http.post("/api/signup", json=lower).status_code, 409)
        for password in ("short", "incorrect"):
            response = self.http.post("/api/login", json=dict(lower, password=password))
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.get_json(), {"error": "Incorrect username or password."})
        result = self.http.post("/api/login", json=lower).get_json()
        self.assertEqual(result["username"], "QuizFan")
        self.assertNotEqual(result["token"], self.login["token"])
        self.assertEqual(set(result), {"username", "token"})
        self.http.post("/api/signup", json=dict(lower, username="Second"))
        with self.app.app_context():
            hashes = db.session.scalars(db.select(User.password_hash)).all()
            self.assertEqual(len(set(hashes)), 2)
            for stored in hashes:
                self.assertNotIn(self.credentials["password"], stored)
                self.assertTrue(check_password_hash(stored, self.credentials["password"]))

    def test_logout_and_expiration_revoke_account_access(self):
        self.assertEqual(self.http.get("/api/account", headers=self.headers).get_json(),
                         {"username": "QuizFan"})
        self.assertEqual(self.http.post("/api/logout", headers=self.headers).status_code, 200)
        self.assertEqual(self.http.get("/api/account", headers=self.headers).status_code, 401)
        self.assertTrue(self.command(self.client(), "create", loginToken=self.login["token"])["loginExpired"])
        token = self.http.post("/api/login", json=self.credentials).get_json()["token"]
        with self.app.app_context():
            db.session.scalar(db.select(LoginSession)).expires_at = 0
            db.session.commit()
        self.assertTrue(self.command(self.client(), "create", loginToken=token)["loginExpired"])
        self.assertIn("token", self.command(self.client(), "create", name="Guest"))

    def test_change_password_rotates_login_and_only_revokes_own_sessions(self):
        second = self.http.post("/api/login", json=self.credentials).get_json()
        other = self.http.post("/api/signup", json=dict(self.credentials, username="Other")).get_json()
        new_password = "new-test-password"
        change = self.http.post("/api/change-password", headers=self.headers, json={
            "username": "Other", "currentPassword": self.credentials["password"],
            "newPassword": new_password,
        })
        self.assertEqual(change.status_code, 200)
        self.assertEqual(change.headers["Cache-Control"], "no-store")
        updated = change.get_json()
        self.assertEqual(updated["username"], "QuizFan")
        self.assertEqual(set(updated), {"username", "token"})
        for session, status in [(self.login, 401), (second, 401), (other, 200), (updated, 200)]:
            headers = {"Authorization": "Bearer " + session["token"]}
            self.assertEqual(self.http.get("/api/account", headers=headers).status_code, status)
        self.assertEqual(self.http.post("/api/login", json=self.credentials).status_code, 401)
        credentials = dict(self.credentials, password=new_password)
        self.assertEqual(self.http.post("/api/login", json=credentials).status_code, 200)
        with self.app.app_context():
            user = db.session.scalar(db.select(User).filter_by(username="QuizFan"))
            self.assertTrue(check_password_hash(user.password_hash, new_password))

    def test_change_password_requires_login_current_password_and_valid_new_password(self):
        url = "/api/change-password"
        data = {"currentPassword": self.credentials["password"], "newPassword": "new-test-password"}
        self.assertEqual(self.http.post(url, json=data).status_code, 401)
        for bad in [[], {}, dict(data, currentPassword="incorrect"),
                    dict(data, newPassword=data["currentPassword"]), dict(data, newPassword="short"),
                    dict(data, newPassword=" " * 10), dict(data, newPassword="x" * 129)]:
            self.assertEqual(self.http.post(url, json=bad, headers=self.headers).status_code, 400)
        self.assertEqual(self.http.get("/api/account", headers=self.headers).status_code, 200)
        self.assertEqual(self.http.post("/api/login", json=self.credentials).status_code, 200)
        self.http.post("/api/logout", headers=self.headers)
        self.assertEqual(self.http.post(url, json=data, headers=self.headers).status_code, 401)

    def test_account_owns_host_seat_with_guest_players(self):
        host, guest = self.client(), self.client()
        token = self.login["token"]
        seat = self.command(host, "create", loginToken=token, name="WrongName")["token"]
        state = self.state(host)
        self.assertEqual(state["hostName"], "QuizFan")
        code = state["code"]
        self.assertIn("error", self.command(guest, "join", name="QUIZFAN", code=code))
        self.command(guest, "join", name="Player", code=code)
        self.assertNotIn(token, str(self.state(guest)))
        self.assertIn("error", self.command(self.client(), "join", loginToken=token, code=code))
        self.command(host, "start_game")
        host.disconnect()
        new_token = self.http.post("/api/login", json=self.credentials).get_json()["token"]
        replacement = self.client()
        self.command(replacement, "join", loginToken=new_token, code=code)
        self.assertTrue(self.state(replacement)["host"])
        self.assertIn("error", self.command(self.client(), "resume", token=seat))

    def test_removed_player_cannot_recover_seat(self):
        host, player = self.client(), self.client()
        self.command(host, "create", name="Game Host")
        code = self.state(host)["code"]
        token = self.login["token"]
        self.command(player, "join", code=code, loginToken=token)
        state = self.state(player)
        self.assertEqual(state["players"][0]["name"], "QuizFan")
        self.command(self.client(), "join", code=code, name="Guest")
        self.command(host, "start_game")
        self.command(host, "remove_player", playerId=state["me"])
        self.assertEqual(self.state(host)["phase"], "board")
        self.assertIn("error", self.command(player, "join", code=code, loginToken=token))
