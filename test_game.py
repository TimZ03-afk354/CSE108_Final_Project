import random
import tempfile
import unittest
from threading import Event
from unittest.mock import patch

from app import create_app
from game import BANK
from models import Member, Room, db


class QuizTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.config = {"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{directory.name}/quiz.db"}
        self.start_server()
        self.host = self.client()
        self.host_token = self.send(self.host, "create", name="Host")["token"]
        self.code = self.state(self.host)["code"]
        self.alice, self.bob = self.client(), self.client()
        self.alice_token = self.send(self.alice, "join", code=self.code, name="Alice")["token"]
        self.send(self.bob, "join", code=self.code, name="Bob")
        self.alice_id = self.state(self.alice)["me"]
        self.bob_id = self.state(self.bob)["me"]

    def start_server(self):
        self.app = create_app(self.config)
        with self.app.app_context():
            self.addCleanup(db.engine.dispose)
        self.socket = self.app.extensions["socketio"]

    def client(self):
        return self.socket.test_client(self.app)

    def command(self, client, action, **data):
        return client.emit("command", {"action": action, "data": data}, callback=True)

    def send(self, client, action, **data):
        response = self.command(client, action, **data)
        self.assertNotIn("error", response)
        return response

    def reject(self, client, action, **data):
        self.assertIn("error", self.command(client, action, **data))

    def state(self, client):
        states = [e["args"][0] for e in client.get_received() if e["name"] == "state"]
        self.assertTrue(states)
        return states[-1]

    def custom_settings(self):
        return dict(answerSeconds=25, useCustom=True, customBoard={
            "categories": ["Math", "", "Geography", "", ""],
            "clues": {"0-4": {"question": "Nine squared?", "answer": "81"},
                      "2-0": {"question": "Capital of France?", "answer": "Paris"}},
            "final": {"category": "Science", "question": "Symbol for gold?", "answer": "Au"}
        })

    def test_csv_preview_is_private_and_only_applied_when_saved(self):
        text = ('\ufeffPoints, Type, Words\r\n'
                '400,Question,"Name ""two"" letters,\nplease."\r\n400,Answer,"A, B"\r\n'
                '\r\n200,Question,Next letter?\r\n200,Answer,C\r\n'
                'Final,Category,Science\r\nFinal,Question,Symbol for gold?\r\nFinal,Answer,Au')
        self.reject(self.alice, "preview_csv", text=text)
        self.bob.get_received()
        board = self.send(self.host, "preview_csv", text=text)["board"]
        self.assertEqual(self.bob.get_received(), [])
        self.assertEqual(board["categories"], ["Words", "", "", "", ""])
        self.assertEqual(board["clues"]["0-1"], dict(question='Name "two" letters,\nplease.', answer="A, B"))
        self.assertEqual(board["clues"]["0-0"]["answer"], "C")
        self.assertEqual(board["final"]["category"], "Science")
        self.host.disconnect()
        self.host = self.client()
        self.send(self.host, "resume", token=self.host_token)
        self.assertIsNone(self.state(self.host)["customBoard"])
        self.send(self.host, "update_settings", answerSeconds=15, useCustom=True, customBoard=board)
        self.send(self.host, "start_game")
        self.reject(self.host, "preview_csv", text=text)
        self.send(self.host, "select_clue", clueId="0-1")
        self.assertEqual(self.state(self.host)["clue"]["answer"], "A, B")
        self.assertIsNone(self.state(self.bob)["clue"]["answer"])

    def test_csv_rejects_invalid_rows_without_changing_board(self):
        settings = self.custom_settings()
        self.send(self.host, "update_settings", **settings)
        header = "Points,Type,Math\n"
        for text, expected in [
            ("", "Choose a CSV"), ("x" * 65537, "64 KB"),
            ("Category,Points,Question,Answer\nMath,200,Q,A", "Points, Type"),
            (header, "regular question"), ("Points,Type,A,B,C,D,E,F", "five category"),
            ("Points,Type,Math, math ", "different name"),
            ("Points,Type,Math,\n200,Question,,Q\n200,Answer,,A", "column D"),
            (header + "200,Question,What?", "both Question and Answer"),
            (header + "200,Question,What?\n200,Answer,", "Math, 200 points"),
            (header + '200,Question,"What?,2', "quotation"),
            (header + "300,Question,What?", "points"),
            (header + "200,Question,Q\n200,question,Q2", "Line 3"),
            (header + "200,Answer,A,B", "Extra columns"),
            (header + "200,Other,Q", "Type column"),
            (header + "Final,Answer,A\nFinal,Answer,B", "Duplicate final"),
            (header + "Final,Answer,,B", "column C"),
            (header + "200,Question,Q\n200,Answer,A\nFinal,Question,What?", "both a final"),
            (header + "200,Question,Q\n200,Answer," + "a" * 201, "200 characters"),
        ]:
            with self.subTest(expected=expected):
                error = self.command(self.host, "preview_csv", text=text)["error"]
                self.assertIn(expected, error)
        self.bob.disconnect()
        self.assertEqual(self.state(self.host)["customBoard"], settings["customBoard"])

    def test_csv_template_imports_and_full_board_fits(self):
        with self.app.test_client().get("/static/quiz-template.csv") as response:
            self.assertEqual(response.status_code, 200)
            template = response.get_data(as_text=True)
        sample = self.send(self.host, "preview_csv", text=template)["board"]
        self.assertEqual(sample["clues"]["1-1"]["answer"], "32")
        self.assertEqual(sample["final"]["answer"], "Pacific Ocean")
        self.assertEqual(sample["clues"]["4-0"]["answer"], "88")
        self.assertEqual(len(sample["clues"]), 7)
        text = "Points,Type,A,B,C,D,E\n" + "".join(
            f"{p},{kind}," + ",".join(f"{kind} {c} {p}" for c in range(5)) + "\n"
            for p in range(200, 1001, 200) for kind in ("Question", "Answer"))
        board = self.send(self.host, "preview_csv", text=text)["board"]
        self.assertEqual(len(board["clues"]), 25)
        self.assertEqual(board["clues"]["4-4"]["answer"], "Answer 4 1000")
        self.assertIsNone(board["final"])

    def test_csv_empty_slots_preserve_positions_and_blank_final_is_random(self):
        text = ("Points,Type,Math,,Music\n"
                "200,Question,,,Piano keys?\n200,Answer,,,88\n"
                "800,Question,Square root of 121?\n800,Answer,11\n"
                "Final,Category,,,\nFinal,Question,,,\nFinal,Answer,,,")
        board = self.send(self.host, "preview_csv", text=text)["board"]
        self.assertEqual(board["categories"], ["Math", "", "Music", "", ""])
        self.assertEqual(set(board["clues"]), {"2-0", "0-3"})
        self.assertIsNone(board["final"])

    def test_settings_are_host_only_and_validated_before_saving(self):
        settings = self.custom_settings()
        self.reject(self.alice, "update_settings", **settings)
        for seconds in (0, 121, 1.5, True, "10"):
            self.reject(self.host, "update_settings", **dict(settings, answerSeconds=seconds))
        board = settings["customBoard"]
        for invalid in [None, {}, dict(board, clues={}), dict(board, final=[]),
                        dict(board, categories=["Math", "", " math ", "", ""]),
                        dict(board, clues={"9-9": board["clues"]["0-4"]}),
                        dict(board, clues={"0-1": {"question": "No answer", "answer": " "}})]:
            self.reject(self.host, "update_settings", **dict(settings, customBoard=invalid))
        self.send(self.host, "start_game")
        self.reject(self.host, "update_settings", **settings)
        state = self.state(self.host)
        self.assertEqual(state["answerLimitMs"], 10000)
        self.assertFalse(state["useCustom"])

    @patch("game.now_ms", return_value=1000)
    def test_custom_game_private_questions_timer_and_rematch(self, clock):
        settings = self.custom_settings()
        self.send(self.host, "update_settings", **settings)
        self.assertEqual(self.state(self.host)["customBoard"], settings["customBoard"])
        lobby = self.state(self.alice)
        self.assertNotIn("Nine squared?", str(lobby))
        self.assertNotIn("Paris", str(lobby))
        self.assertEqual(lobby["answerLimitMs"], 25000)
        self.send(self.host, "start_game")
        board = self.state(self.alice)["board"]
        self.assertEqual([c["name"] for c in board], ["Math", "Geography"])
        self.assertEqual(board[0]["clues"], [{"id": "0-4", "points": 1000, "used": False}])
        self.reject(self.host, "select_clue", clueId="0-0")
        self.send(self.host, "select_clue", clueId="0-4")
        self.assertEqual(self.state(self.host)["clue"]["answer"], "81")
        self.assertIsNone(self.state(self.bob)["clue"]["answer"])
        self.send(self.alice, "buzz")
        self.assertEqual(self.state(self.host)["answerMs"], 25000)
        clock.return_value = 16000
        self.send(self.host, "judge_answer", correct=True)
        self.send(self.host, "next_clue")
        self.send(self.host, "start_final")
        self.assertNotIn("Symbol for gold?", str(self.state(self.alice)))
        self.send(self.alice, "submit_wager", wager=1000)
        self.assertEqual(self.state(self.alice)["final"]["question"], "Symbol for gold?")
        self.send(self.alice, "submit_final_answer", answer="Gold")
        self.assertEqual(self.state(self.host)["final"]["answer"], "Au")
        self.assertIsNone(self.state(self.alice)["final"]["answer"])
        self.send(self.host, "judge_final", playerId=self.alice_id, correct=False)
        self.send(self.host, "finish_game")
        self.assertEqual(self.state(self.host)["customBoard"], settings["customBoard"])
        self.send(self.host, "update_settings", **dict(settings, useCustom=False))
        self.send(self.host, "start_game")
        self.assertEqual(len(self.state(self.bob)["board"]), 5)

    def test_settings_survive_restart_and_stay_in_one_room(self):
        settings = self.custom_settings()
        settings["customBoard"]["final"] = None
        self.send(self.host, "update_settings", **settings)
        self.host.disconnect()
        self.alice.disconnect()
        self.bob.disconnect()
        self.start_server()
        other = self.client()
        self.send(other, "create", name="Another host")
        self.assertEqual(self.state(other)["answerLimitMs"], 10000)
        host, player = self.client(), self.client()
        self.send(host, "resume", token=self.host_token)
        self.send(player, "resume", token=self.alice_token)
        self.assertEqual(self.state(host)["customBoard"], settings["customBoard"])
        self.send(host, "start_game")
        self.send(host, "start_final")
        final = self.state(host)["final"]
        self.assertIn({k: final[k] for k in ("category", "question", "answer")}, BANK["finalClues"])

    def test_random_draw_is_per_game_and_shared_by_all_players(self):
        self.assertEqual(self.state(self.host)["board"], [])
        other_host = self.client()
        self.send(other_host, "create", name="Other")
        code = self.state(other_host)["code"]
        self.send(self.client(), "join", code=code, name="Guest")
        with patch("game.random", random.Random(42)):
            self.send(self.host, "start_game")
            self.send(other_host, "start_game")
        board = self.state(self.host)["board"]
        self.assertEqual(board, self.state(self.alice)["board"])
        self.assertEqual(board, self.state(self.bob)["board"])
        self.assertNotEqual(board, self.state(other_host)["board"])
        self.assertEqual(len(board), 5)
        self.assertEqual(len({c["name"] for c in board}), 5)
        self.reject(self.host, "select_clue", clueId="5-0")
        pools = {c["name"]: c["clues"] for c in BANK["board"]}
        for category in board:
            clues = category["clues"]
            self.assertEqual([c["points"] for c in clues], [200, 400, 600, 800, 1000])
            indices = []
            for tile in clues:
                self.send(self.host, "select_clue", clueId=tile["id"])
                clue = self.state(self.host)["clue"]
                self.assertEqual(clue["category"], category["name"])
                indices.append(pools[category["name"]].index([clue["question"], clue["answer"]]))
                self.send(self.host, "end_clue")
                self.send(self.host, "next_clue")
            self.assertEqual(indices, sorted(set(indices)))
        self.send(self.host, "start_final")
        final = self.state(self.host)["final"]
        self.assertIn({k: final[k] for k in ("category", "question", "answer")}, BANK["finalClues"])

    def test_lobby_and_private_data(self):
        self.reject(self.client(), "join", code=self.code, name=" alice ")
        self.reject(self.client(), "resume", token=self.alice_id)
        self.reject(self.bob, "start_game", host=True)
        self.send(self.host, "start_game")
        self.reject(self.client(), "join", code=self.code, name="Late")
        self.reject(self.bob, "select_clue", clueId="0-0")
        state = self.state(self.bob)
        self.assertNotIn("question", state["board"][0]["clues"][0])
        self.assertNotIn(self.alice_token, str(state))
        self.assertNotIn(self.host_token, str(state))
        http = self.app.test_client()
        for path in ("/questions.json", "/instance/quiz.db", "/app.py"):
            self.assertEqual(http.get(path).status_code, 404)

    def test_rejoin_lobby_after_leaving(self):
        self.send(self.alice, "leave")
        self.send(self.alice, "join", code=self.code, name="Alice")
        self.assertEqual([p["name"] for p in self.state(self.host)["players"]], ["Bob", "Alice"])
        self.reject(self.client(), "resume", token=self.alice_token)

    def test_lobby_name_is_available_only_after_last_tab_disconnects(self):
        tab = self.client()
        self.send(tab, "resume", token=self.alice_token)
        self.alice.disconnect()
        self.reject(self.client(), "join", code=self.code, name=" alice ")
        tab.disconnect()
        returning = self.client()
        self.send(returning, "join", code=self.code, name=" Alice ")
        players = self.state(self.host)["players"]
        self.assertEqual([p["name"] for p in players], ["Alice", "Bob"])
        self.assertTrue(players[0]["online"])
        self.assertNotEqual(players[0]["id"], self.alice_id)
        self.reject(self.client(), "resume", token=self.alice_token)
        self.reject(self.client(), "join", code=self.code, name="ALICE")
        self.send(self.host, "start_game")
        self.send(returning, "select_clue", clueId="0-0")

    def test_lobby_host_name_stays_reserved_while_offline(self):
        self.host.disconnect()
        self.reject(self.client(), "join", code=self.code, name="host")
        self.send(self.client(), "resume", token=self.host_token)

    def test_only_host_can_remove_a_player_from_their_own_room(self):
        other_host = self.client()
        self.send(other_host, "create", name="Other host")
        self.reject(other_host, "remove_player", playerId=self.alice_id)
        self.reject(self.bob, "remove_player", playerId=self.alice_id)
        self.reject(self.host, "remove_player", playerId=self.state(self.host)["me"])

        second_tab = self.client()
        self.send(second_tab, "resume", token=self.alice_token)
        self.send(self.host, "remove_player", playerId=self.alice_id)
        for tab in (self.alice, second_tab):
            event = tab.get_received()[-1]
            self.assertEqual(event["name"], "ended")
            self.assertIn("removed", event["args"][0])
            self.reject(tab, "resume", token=self.alice_token)
        for tab in (self.host, self.bob):
            self.assertEqual([p["id"] for p in self.state(tab)["players"]], [self.bob_id])
        self.reject(self.client(), "resume", token=self.alice_token)
        self.bob.disconnect()
        self.send(self.host, "remove_player", playerId=self.bob_id)
        self.assertEqual(self.state(self.host)["players"], [])
        self.reject(self.host, "start_game")

    def test_remove_answering_player_and_protect_final_results(self):
        self.send(self.host, "start_game")
        self.send(self.alice, "select_clue", clueId="0-0")
        self.send(self.alice, "buzz")
        self.send(self.host, "remove_player", playerId=self.alice_id)
        self.assertEqual(self.state(self.bob)["chooser"], self.bob_id)
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.send(self.host, "next_clue")
        self.send(self.host, "start_final")
        self.send(self.host, "finish_game")
        self.send(self.host, "remove_player", playerId=self.bob_id)
        lobby = self.state(self.host)
        self.assertEqual(lobby["players"], [])
        self.assertEqual(lobby["lastResults"], [{"name": "Bob", "score": -200}])

    @patch("game.ANSWER_MS", 200)
    def test_buzzers_reopen_automatically_without_client_input(self):
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-0")
        expired = Event()
        emit = self.socket.emit

        def observe(event, state, **kwargs):
            emit(event, state, **kwargs)
            if event == "state" and state.get("timedOut") == self.alice_id:
                expired.set()

        with patch.object(self.socket, "emit", observe):
            self.send(self.alice, "buzz")
            self.assertTrue(expired.wait(3))
            self.send(self.bob, "buzz")
            self.send(self.host, "end_clue")
        self.assertIsNone(self.state(self.host)["answerMs"])

    @patch("game.now_ms")
    def test_answer_deadline_survives_reconnect_and_rejects_late_actions(self, clock):
        clock.return_value = 1000
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-0")
        self.send(self.alice, "buzz")
        for client in (self.host, self.alice, self.bob):
            self.assertEqual(self.state(client)["answerMs"], 10000)

        self.alice.disconnect()
        clock.return_value = 8000
        self.alice = self.client()
        self.send(self.alice, "resume", token=self.alice_token)
        self.assertEqual(self.state(self.alice)["answerMs"], 3000)
        clock.return_value = 11000
        self.reject(self.alice, "submit_answer", answer="Late")
        reopened = self.state(self.bob)
        self.assertEqual(reopened["phase"], "buzzing")
        self.assertEqual(reopened["timedOut"], self.alice_id)
        self.assertIsNone(reopened["answerMs"])
        self.reject(self.alice, "buzz")
        self.send(self.bob, "buzz")
        self.assertEqual(self.state(self.bob)["answerMs"], 10000)
        self.reject(self.host, "judge_answer", playerId=self.alice_id, correct=True)
        clock.return_value = 21001
        self.reject(self.host, "judge_answer", playerId=self.bob_id, correct=True)
        revealed = self.state(self.host)
        self.assertEqual(revealed["phase"], "reveal")
        self.assertEqual(revealed["timedOut"], self.bob_id)
        self.assertEqual([p["score"] for p in revealed["players"]], [0, 0])

    @patch("game.now_ms")
    def test_typed_and_spoken_answers_stop_timer_for_judging(self, clock):
        clock.return_value = 1000
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-0")
        self.send(self.alice, "buzz")
        self.reject(self.alice, "spoken_answer")
        self.send(self.host, "spoken_answer", playerId=self.alice_id)
        self.assertIsNone(self.state(self.alice)["answerMs"])
        self.reject(self.alice, "submit_answer", answer="Changed")
        clock.return_value = 12000
        self.send(self.host, "judge_answer", correct=False)
        self.send(self.bob, "buzz")
        self.send(self.bob, "submit_answer", answer="Test")
        self.assertIsNone(self.state(self.host)["answerMs"])
        self.reject(self.host, "spoken_answer")
        clock.return_value = 24000
        self.send(self.host, "judge_answer", correct=True)
        scores = [p["score"] for p in self.state(self.bob)["players"]]
        self.assertEqual(scores, [-200, 400])

    def test_first_buzz_retries_and_scores(self):
        self.send(self.host, "start_game")
        self.send(self.alice, "select_clue", clueId="0-0")
        self.assertIsNone(self.state(self.alice)["clue"]["answer"])
        self.assertTrue(self.state(self.host)["clue"]["answer"])
        self.send(self.alice, "buzz")
        self.reject(self.bob, "buzz")
        self.reject(self.bob, "submit_answer", answer="Spoof")
        self.send(self.alice, "submit_answer", answer="Test")
        self.assertIsNone(self.state(self.bob)["submittedAnswer"])
        self.assertEqual(self.state(self.host)["submittedAnswer"], "Test")
        self.reject(self.alice, "judge_answer", correct=True)
        self.send(self.host, "judge_answer", correct=False)
        self.reject(self.alice, "buzz")
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=True)
        self.reject(self.host, "judge_answer", correct=True)
        state = self.state(self.alice)
        self.assertTrue(state["clue"]["answer"])
        self.assertEqual([p["score"] for p in state["players"]], [-200, 400])
        self.assertEqual(state["chooser"], self.bob_id)
        self.send(self.host, "next_clue")
        self.reject(self.bob, "select_clue", clueId="0-0")

    def test_steal_pays_double_but_misses_cost_normal(self):
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-0")
        self.assertFalse(self.state(self.bob)["steal"])
        self.send(self.alice, "buzz")
        self.assertFalse(self.state(self.bob)["steal"])
        self.send(self.host, "judge_answer", correct=True)
        self.assertEqual([p["score"] for p in self.state(self.host)["players"]], [200, 0])
        self.send(self.host, "next_clue")

        self.send(self.host, "select_clue", clueId="0-1")
        self.send(self.alice, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        for client in (self.host, self.alice, self.bob):
            self.assertTrue(self.state(client)["steal"])
        self.send(self.bob, "buzz")
        self.assertTrue(self.state(self.alice)["steal"])
        self.send(self.host, "judge_answer", correct=True)
        revealed = self.state(self.host)
        self.assertEqual([p["score"] for p in revealed["players"]], [200 - 400, 800])
        self.assertFalse(revealed["steal"])
        self.send(self.host, "next_clue")

        self.send(self.host, "select_clue", clueId="0-2")
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.send(self.alice, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        scores = [p["score"] for p in self.state(self.host)["players"]]
        self.assertEqual(scores, [-200 - 600, 800 - 600])

    @patch("game.ANSWER_MS", 200)
    def test_timeout_counts_as_a_miss_for_steal(self):
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-0")
        expired = Event()
        emit = self.socket.emit

        def observe(event, state, **kwargs):
            emit(event, state, **kwargs)
            if event == "state" and state.get("timedOut") == self.alice_id:
                expired.set()

        with patch.object(self.socket, "emit", observe):
            self.send(self.alice, "buzz")
            self.assertTrue(expired.wait(3))
        self.assertTrue(self.state(self.bob)["steal"])
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=True)
        self.assertEqual([p["score"] for p in self.state(self.host)["players"]], [0, 400])

    def test_each_player_gets_one_steal_per_game(self):
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-0")
        self.send(self.alice, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        host_view = self.state(self.host)
        self.assertEqual(host_view["phase"], "reveal")
        self.assertEqual([p["stealUsed"] for p in host_view["players"]], [False, True])
        self.assertTrue(self.state(self.bob)["stealUsed"])
        self.send(self.host, "next_clue")

        # Bob already spent his steal, so after Alice misses nobody is left: the clue ends.
        self.send(self.host, "select_clue", clueId="0-1")
        self.send(self.alice, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.assertEqual(self.state(self.host)["phase"], "reveal")
        self.reject(self.bob, "buzz")
        self.send(self.host, "next_clue")

        # Bob can still buzz first on a fresh clue (that is not a steal); Alice then steals once.
        self.send(self.host, "select_clue", clueId="0-2")
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.assertEqual(self.state(self.alice)["phase"], "buzzing")
        self.send(self.alice, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.assertEqual([p["stealUsed"] for p in self.state(self.host)["players"]], [True, True])
        self.send(self.host, "next_clue")

        # Alice has no steal left either.
        self.send(self.host, "select_clue", clueId="0-3")
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.assertEqual(self.state(self.host)["phase"], "reveal")
        self.reject(self.alice, "buzz")
        self.send(self.host, "next_clue")

        # A new game gives everyone a fresh steal.
        self.send(self.host, "start_final")
        self.send(self.host, "finish_game")
        self.send(self.host, "start_game")
        self.assertFalse(self.state(self.bob)["stealUsed"])
        self.assertEqual([p["stealUsed"] for p in self.state(self.host)["players"]], [False, False])

    def test_private_wagers_and_scoring_once(self):
        self.reject(self.host, "finish_game")
        self.send(self.host, "start_game")
        for player, clue in [(self.alice, "0-0"), (self.bob, "0-1")]:
            self.send(self.host, "select_clue", clueId=clue)
            self.send(player, "buzz")
            self.send(self.host, "judge_answer", correct=True)
            self.send(self.host, "next_clue")
        self.send(self.host, "start_final")
        self.reject(self.alice, "submit_wager", wager=201)
        self.reject(self.alice, "submit_wager", wager=True)
        self.send(self.alice, "submit_wager", wager=200)
        final = self.state(self.bob)["final"]
        self.assertIsNone(final["question"])
        self.assertIsNone(final["entries"][0]["wager"])
        self.send(self.bob, "submit_wager", wager=150)
        self.reject(self.host, "close_final_stage", stage="final_wager")
        self.send(self.alice, "submit_final_answer", answer="201")
        self.assertIsNone(self.state(self.bob)["final"]["entries"][0]["answer"])
        self.send(self.host, "close_final_stage", stage="final_answer")
        self.assertIsNone(self.state(self.alice)["final"]["answer"])
        self.reject(self.host, "finish_game")
        self.send(self.host, "judge_final", playerId=self.alice_id, correct=True)
        self.reject(self.host, "judge_final", playerId=self.alice_id, correct=False)
        self.send(self.host, "finish_game")
        self.reject(self.alice, "finish_game")
        self.send(self.host, "finish_game")
        results = [{"name": "Alice", "score": 400}, {"name": "Bob", "score": 250}]
        for client in (self.host, self.alice, self.bob):
            lobby = self.state(client)
            self.assertEqual(lobby["phase"], "lobby")
            self.assertEqual(lobby["code"], self.code)
            self.assertEqual(lobby["lastResults"], results)
            self.assertEqual([p["score"] for p in lobby["players"]], [0, 0])
            self.assertEqual(lobby["board"], [])
            self.assertIsNone(lobby["final"])

        self.send(self.client(), "join", name="New", code=self.code)
        self.assertEqual(self.state(self.alice)["lastResults"], results)
        self.send(self.host, "start_game")
        board = self.state(self.bob)
        self.assertIsNone(board["lastResults"])
        self.assertEqual(len(board["players"]), 3)
        self.send(self.alice, "select_clue", clueId="0-0")
        self.send(self.alice, "buzz")
        self.send(self.host, "judge_answer", correct=True)
        self.send(self.host, "next_clue")
        self.send(self.host, "start_final")
        self.send(self.alice, "submit_wager", wager=50)
        self.send(self.alice, "submit_final_answer", answer="New answer")
        self.send(self.host, "judge_final", playerId=self.alice_id, correct=False)
        self.send(self.host, "finish_game")
        self.assertEqual(self.state(self.bob)["lastResults"][0], {"name": "Alice", "score": 150})

    def test_resume_game_finished_by_previous_server(self):
        self.send(self.host, "start_game")
        self.host.disconnect()
        self.alice.disconnect()
        self.bob.disconnect()
        with self.app.app_context():
            room = db.session.get(Room, self.code)
            room.phase = "finished"
            alice = db.session.get(Member, self.alice_id)
            alice.score, alice.wager, alice.correct = 350, 150, True
            db.session.commit()

        self.start_server()
        host, player = self.client(), self.client()
        self.send(player, "resume", token=self.alice_token)
        self.send(host, "resume", token=self.host_token)
        for client in (host, player):
            state = self.state(client)
            self.assertEqual(state["phase"], "lobby")
            self.assertEqual(state["lastResults"][0], {"name": "Alice", "score": 350})
        self.send(host, "start_game")
        self.assertEqual(self.state(player)["phase"], "board")

    def test_host_can_close_room_after_results(self):
        self.send(self.host, "start_game")
        self.send(self.host, "start_final")
        self.send(self.host, "finish_game")
        self.send(self.host, "leave")
        for player in (self.alice, self.bob):
            self.assertEqual(player.get_received()[-1]["name"], "ended")
        self.reject(self.client(), "join", code=self.code, name="New")
        self.reject(self.client(), "resume", token=self.alice_token)
        self.reject(self.client(), "resume", token=self.host_token)

    def test_reconnect_after_restart_and_host_exit(self):
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-1")
        before = self.state(self.host)
        self.host.disconnect()
        self.assertFalse(self.state(self.alice)["hostOnline"])
        self.reject(self.alice, "buzz")
        self.alice.disconnect()
        self.bob.disconnect()
        self.start_server()
        host, player = self.client(), self.client()
        self.send(host, "resume", token=self.host_token)
        self.send(player, "resume", token=self.alice_token)
        restored = self.state(host)
        self.assertEqual(restored["board"], before["board"])
        self.assertEqual(restored["clue"], before["clue"])
        self.assertEqual(self.state(player)["clue"]["id"], "0-1")
        self.send(player, "buzz")
        self.send(host, "leave")
        self.assertEqual(player.get_received()[-1]["name"], "ended")
        self.reject(self.client(), "resume", token=self.alice_token)

    def test_player_quits_mid_answer_and_no_eligible_finalists(self):
        self.send(self.host, "start_game")
        self.send(self.host, "select_clue", clueId="0-1")
        self.send(self.alice, "buzz")
        self.send(self.alice, "leave")
        self.reject(self.client(), "resume", token=self.alice_token)
        self.send(self.bob, "buzz")
        self.send(self.host, "judge_answer", correct=False)
        self.send(self.host, "next_clue")
        self.send(self.host, "start_final")
        self.send(self.host, "finish_game")
        self.assertEqual(self.state(self.bob)["phase"], "lobby")
