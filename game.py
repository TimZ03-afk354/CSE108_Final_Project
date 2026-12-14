import json
import random
from collections import Counter
from pathlib import Path
from time import time_ns

from models import AnswerTimer, GameBoard, GameResult, PlayerProgress, PlayerResult, RoomSettings, StealUse, db

COLUMNS = ROWS = 5
ANSWER_MS = 10_000


def now_ms():
    return time_ns() // 1_000_000


STEAL_MULTIPLIER = 2


def is_steal(room):
    """True once someone has already missed the live clue, so a correct answer is worth double."""
    misses = len(room.attempted) - (1 if room.phase == "answering" else 0)
    return room.phase in ("buzzing", "answering") and misses > 0


def answer_limit_ms(room):
    return room.settings.answer_seconds * 1000 if room.settings else ANSWER_MS


def answer_time_left(room):
    if room.phase == "answering" and room.answer_timer:
        return max(0, room.answer_timer.deadline_ms - now_ms())
    return None


def load_bank():
    bank = json.loads(Path(__file__).with_name("questions.json").read_text(encoding="utf-8"))
    names = set()
    for category in bank["board"]:
        name = category["name"].strip().casefold()
        if not name or name in names:
            raise ValueError(f"Each category needs a unique name in questions.json: {name!r}")
        names.add(name)
        questions = set()
        for question, answer in category["clues"]:
            key = question.strip().casefold()
            if not key or not answer.strip() or key in questions:
                raise ValueError(f"Empty or duplicate clue in {name}: {question!r}")
            questions.add(key)
        if len(questions) < ROWS:
            raise ValueError(f"{name} needs at least {ROWS} clues.")
    if len(names) < COLUMNS or not bank["finalClues"]:
        raise ValueError(f"Provide at least {COLUMNS} categories and one final clue.")
    for final in bank["finalClues"]:
        if not all(final[field].strip() for field in ("category", "question", "answer")):
            raise ValueError("Each final clue needs a category, question and answer.")
    return bank


BANK = load_bank()


def make_board(*, legacy=False):
    categories = BANK["board"][:COLUMNS] if legacy else random.sample(BANK["board"], COLUMNS)
    clues = {}
    for col, category in enumerate(categories):
        pool = category["clues"]
        indices = range(ROWS) if legacy else sorted(random.sample(range(len(pool)), ROWS))
        for row, index in enumerate(indices):
            question, answer = pool[index]
            clues[f"{col}-{row}"] = dict(category=category["name"], points=200 * (row + 1),
                                        question=question, answer=answer)
    final = BANK["finalClues"][0] if legacy else random.choice(BANK["finalClues"])
    return GameBoard(clues=clues, final_clue=final)


class RuleError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise RuleError(message)


def clean_text(value, label, limit):
    text = value.strip() if isinstance(value, str) else ""
    require(0 < len(text) <= limit and "\x00" not in text, f"Enter a {label} (1–{limit} characters).")
    return text


def clean_question(item):
    require(isinstance(item, dict), "Invalid question.")
    return dict(question=clean_text(item.get("question"), "question", 400),
                answer=clean_text(item.get("answer"), "correct answer", 200))


def clean_board(board):
    require(isinstance(board, dict), "Invalid custom board.")
    names = board.get("categories")
    entries = board.get("clues")
    require(isinstance(names, list) and len(names) == COLUMNS, "Invalid categories.")
    require(isinstance(entries, dict) and 1 <= len(entries) <= COLUMNS * ROWS,
            "Add at least one question to the board.")
    categories = [""] * COLUMNS
    clues = {}
    for col in range(COLUMNS):
        for row in range(ROWS):
            key = f"{col}-{row}"
            if key in entries:
                categories[col] = clean_text(names[col], "category name", 50)
                clues[key] = clean_question(entries[key])
    require(len(clues) == len(entries), "Invalid question position.")
    used = [name.casefold() for name in categories if name]
    require(len(set(used)) == len(used), "Each category needs a different name.")
    final = board.get("final")
    if final is not None:
        final = dict(clean_question(final), category=clean_text(final.get("category"), "final category", 50))
    return dict(categories=categories, clues=clues, final=final)


def custom_board(board):
    clues = {}
    for key, item in board["clues"].items():
        col, row = map(int, key.split("-"))
        clues[key] = dict(item, category=board["categories"][col], points=200 * (row + 1))
    return GameBoard(clues=clues, final_clue=board["final"] or random.choice(BANK["finalClues"]))


def reveal(room):
    room.answer_timer = None
    room.used = [*room.used, room.active_clue]
    room.phase = "reveal"


def reopen_buzzers(room):
    room.answer_timer = None
    room.buzzed_id = room.submitted_answer = None
    stealing = bool(room.attempted)
    if all(p.id in room.attempted or (stealing and p.steal_used) for p in room.players):
        reveal(room)
    else:
        room.phase = "buzzing"


def advance_final(room):
    if room.phase == "final_wager" and all(p.wager is not None for p in room.finalists):
        room.phase = "final_answer"
    if room.phase == "final_answer" and all(p.final_answer is not None for p in room.finalists):
        room.phase = "final_judge"


def track_player(member):
    if not member.is_host and member.account and member.account.progress is None:
        member.account.progress = PlayerProgress()


def return_to_lobby(room):
    players = sorted(room.players, key=lambda p: p.score, reverse=True)
    room.last_result = GameResult(standings=[dict(name=p.name, score=p.score) for p in players])
    finished_at = now_ms()
    counts = Counter(p.score for p in players)
    places = {}
    for position, player in enumerate(players, start=1):
        place = places.setdefault(player.score, position)
        if player.account and player.account.progress:
            progress = player.account.progress
            db.session.add(PlayerResult(
                user_id=player.account.user_id, finished_at=finished_at,
                custom=bool(room.settings and room.settings.use_custom),
                score=player.score, place=place, tied=counts[player.score] > 1,
                player_count=len(players), attempts=progress.attempts, correct=progress.correct,
            ))
            player.account.progress = None
        player.score = 0
        player.wager = player.final_answer = player.correct = None
        player.steal_used = None
    room.board = None
    room.chooser_id = room.active_clue = room.buzzed_id = room.submitted_answer = None
    room.used = []
    room.attempted = []
    room.phase = "lobby"


def leave(room, member):
    if member.is_host:
        for player in room.players:
            if player.account:
                player.account.progress = None
        room.answer_timer = None
        room.phase = "cancelled"
        return
    room.members.remove(member)
    if room.phase == "lobby":
        return
    if not room.players:
        room.answer_timer = None
        room.phase = "cancelled"
        return
    if room.chooser_id == member.id:
        room.chooser_id = room.players[0].id
    if room.phase == "buzzing" or (room.phase == "answering" and room.buzzed_id == member.id):
        reopen_buzzers(room)
    advance_final(room)


ACTIONS = {
    "update_settings": ("lobby",),
    "start_game": ("lobby",),
    "select_clue": ("board",),
    "buzz": ("buzzing",),
    "submit_answer": ("answering",),
    "spoken_answer": ("answering",),
    "judge_answer": ("answering",),
    "end_clue": ("buzzing", "answering"),
    "next_clue": ("reveal",),
    "start_final": ("board",),
    "submit_wager": ("final_wager",),
    "submit_final_answer": ("final_answer",),
    "close_final_stage": ("final_wager", "final_answer"),
    "judge_final": ("final_judge",),
    "finish_game": ("final_judge", "lobby"),
}
PLAYER_ACTIONS = {"buzz", "submit_answer", "submit_wager", "submit_final_answer"}


def apply_action(room, actor, action, data, online):
    require(action in ACTIONS and room.phase in ACTIONS[action], "That action is not available now.")
    if action in PLAYER_ACTIONS:
        require(not actor.is_host, "Only players can do that.")
    elif action == "select_clue":
        require(actor.is_host or actor.id == room.chooser_id, "It is another player's turn.")
    else:
        require(actor.is_host, "Only the host can do that.")

    if action in ("judge_answer", "spoken_answer"):
        require(data.get("playerId", room.buzzed_id) == room.buzzed_id, "That turn has ended.")

    if action == "update_settings":
        seconds = data.get("answerSeconds")
        require(type(seconds) is int and 1 <= seconds <= 120, "Choose 1–120 seconds.")
        use_custom = data.get("useCustom")
        require(type(use_custom) is bool, "Choose a board type.")
        board = data.get("customBoard")
        require(not use_custom or board is not None, "Add at least one question to the board.")
        room.settings = RoomSettings(answer_seconds=seconds, use_custom=use_custom,
                                     custom_board=clean_board(board) if board is not None else None)
    elif action == "start_game":
        first = next((p for p in room.players if p.id in online), None)
        require(first, "At least one player must be connected.")
        for player in room.players:
            if player.id in online:
                track_player(player)
        room.last_result = None
        if room.settings and room.settings.use_custom:
            room.board = custom_board(room.settings.custom_board)
        else:
            room.board = make_board()
        room.chooser_id = first.id
        room.phase = "board"
    elif action == "select_clue":
        clue = data.get("clueId")
        require(isinstance(clue, str) and clue in room.board.clues and clue not in room.used,
                "That clue is unavailable.")
        room.active_clue = clue
        room.phase = "buzzing"
    elif action == "buzz":
        require(actor.id not in room.attempted, "You already tried this clue.")
        if is_steal(room):
            require(actor.steal_used is None, "You already used your steal this game.")
            actor.steal_used = StealUse()
        room.buzzed_id = actor.id
        room.attempted = [*room.attempted, actor.id]
        room.phase = "answering"
        room.answer_timer = AnswerTimer(deadline_ms=now_ms() + answer_limit_ms(room))
    elif action == "submit_answer":
        require(actor.id == room.buzzed_id and room.submitted_answer is None,
                "You cannot submit now.")
        room.submitted_answer = clean_text(data.get("answer"), "response", 300)
        room.answer_timer = None
    elif action == "spoken_answer":
        require(room.submitted_answer is None, "An answer was already submitted.")
        room.submitted_answer = "(Spoken answer)"
        room.answer_timer = None
    elif action == "judge_answer":
        correct = data.get("correct")
        require(type(correct) is bool, "Invalid judgment.")
        answering = next(p for p in room.players if p.id == room.buzzed_id)
        if answering.account and answering.account.progress:
            progress = answering.account.progress
            progress.attempts += 1
            progress.correct += int(correct)
        points = room.board.clues[room.active_clue]["points"]
        if correct:
            answering.score += points * (STEAL_MULTIPLIER if is_steal(room) else 1)
        else:
            answering.score -= points
        if correct:
            room.chooser_id = answering.id
            reveal(room)
        else:
            reopen_buzzers(room)
    elif action == "end_clue":
        reveal(room)
    elif action == "next_clue":
        room.active_clue = room.buzzed_id = room.submitted_answer = None
        room.attempted = []
        room.phase = "board"
    elif action == "start_final":
        room.phase = "final_wager"
        advance_final(room)
    elif action == "submit_wager":
        require(actor in room.finalists and actor.wager is None, "You cannot wager now.")
        wager = data.get("wager")
        require(type(wager) is int and 0 <= wager <= actor.score,
                "Wager must be a whole number between 0 and your score.")
        actor.wager = wager
        advance_final(room)
    elif action == "submit_final_answer":
        require(actor in room.finalists and actor.final_answer is None, "You cannot submit now.")
        actor.final_answer = clean_text(data.get("answer"), "response", 300)
        advance_final(room)
    elif action == "close_final_stage":
        require(data.get("stage") == room.phase, "That stage has already closed.")
        for player in room.finalists:
            if room.phase == "final_wager" and player.wager is None:
                player.wager = 0
            elif room.phase == "final_answer" and player.final_answer is None:
                player.final_answer = "(No answer)"
                player.correct = False
        advance_final(room)
    elif action == "judge_final":
        player = next((p for p in room.finalists if p.id == data.get("playerId")), None)
        require(player and player.correct is None and type(data.get("correct")) is bool,
                "Invalid or duplicate judgment.")
        player.correct = data["correct"]
    elif action == "finish_game":
        if room.phase == "lobby":
            require(room.last_result is not None, "There are no results yet.")
            return
        require(all(p.correct is not None for p in room.finalists), "Judge all answers first.")
        for player in room.finalists:
            player.score += player.wager if player.correct else -player.wager
        return_to_lobby(room)


def final_view(room, viewer):
    if not room.phase.startswith("final_"):
        return None
    review = viewer.is_host and room.phase == "final_judge"
    entries = []
    for player in room.finalists:
        visible = review or viewer == player
        entries.append(dict(playerId=player.id, wagered=player.wager is not None,
                            answered=player.final_answer is not None,
                            wager=player.wager if visible else None,
                            answer=player.final_answer if visible else None,
                            correct=player.correct if review else None))
    final = room.board.final_clue
    return dict(category=final["category"], entries=entries,
                question=final["question"] if room.phase != "final_wager" else None,
                answer=final["answer"] if review else None)


def state_for(room, viewer, online):
    selected = room.board.clues if room.board else {}
    categories = {}
    for key, item in selected.items():
        column = categories.setdefault(item["category"], [])
        column.append(dict(id=key, points=item["points"], used=key in room.used))
    board = [dict(name=name, clues=clues) for name, clues in categories.items()]
    clue = None
    if room.active_clue:
        clue = dict(selected[room.active_clue], id=room.active_clue)
        if not viewer.is_host and room.phase != "reveal":
            clue["answer"] = None
    return dict(
        code=room.code, phase=room.phase, me=viewer.id, host=viewer.is_host,
        answerLimitMs=answer_limit_ms(room),
        useCustom=bool(room.settings and room.settings.use_custom),
        customBoard=(room.settings.custom_board
                     if viewer.is_host and room.phase == "lobby" and room.settings else None),
        hostName=room.host.name, hostOnline=room.host.id in online,
        players=[dict(id=p.id, name=p.name, score=p.score, online=p.id in online,
                      stealUsed=p.steal_used is not None)
                 for p in room.players],
        board=board, clue=clue, chooser=room.chooser_id,
        buzzed=room.buzzed_id, attempted=room.attempted,
        steal=is_steal(room),
        stealUsed=viewer.steal_used is not None,
        answerSubmitted=room.submitted_answer is not None,
        submittedAnswer=room.submitted_answer if viewer.is_host else None,
        final=final_view(room, viewer),
        lastResults=room.last_result.standings if room.phase == "lobby" and room.last_result else None,
    )
