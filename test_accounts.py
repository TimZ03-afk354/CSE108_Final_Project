import unittest

from werkzeug.security import check_password_hash

from app import create_app
from models import LoginSession, User, db


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "sqlite://"})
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

    def test_signup_unique_salts_validation_and_login(self):
        for username, password in [(" ", "test-password"), ("User", "short")]:
            response = self.http.post("/api/signup", json=dict(username=username, password=password))
            self.assertEqual(response.status_code, 400)
        lower = dict(self.credentials, username=" quizfan ")
        self.assertEqual(self.http.post("/api/signup", json=lower).status_code, 409)
        bad = dict(lower, password="incorrect")
        self.assertEqual(self.http.post("/api/login", json=bad).status_code, 401)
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
