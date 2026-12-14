import os
import secrets
from threading import Lock, Timer, current_thread

from flask import Flask, request, send_from_directory
from flask_socketio import SocketIO
from sqlalchemy.exc import SQLAlchemyError

from accounts import accounts, find_login, token_hash
from board_csv import parse_board_csv
from game import (RuleError, answer_time_left, apply_action, clean_text, leave,
                  make_board, reopen_buzzers, require, return_to_lobby, state_for, track_player)
from models import AccountSeat, Member, Room, User, db


def register(action, data, online):
    if action == "resume":
        token = data.get("token")
        require(isinstance(token, str) and token.isascii(), "Invalid session.")
        member = db.session.scalar(db.select(Member).filter_by(token_hash=token_hash(token)))
        require(member and member.room.phase != "cancelled", "This session has ended.")
        if member.room.phase == "finished":
            return_to_lobby(member.room)
        return member, token

    login = find_login(data.get("loginToken"))
    if "loginToken" in data and not login:
        raise LoginExpired("Your login expired. Log in again or play as a guest.")
    if login:
        name = login.user.username
    else:
        name = clean_text(data.get("name"), "name", 30)
        reserved = db.session.scalar(db.select(User.id).filter_by(username_key=name.casefold()))
        require(not reserved, "That name belongs to an account. Log in or choose another name.")
    token = secrets.token_urlsafe(32)
    if action == "create":
        while True:
            code = str(100000 + secrets.randbelow(900000))
            if db.session.get(Room, code) is None:
                break
        room = Room(code=code)
        db.session.add(room)
        seat = 0
    else:
        code = data.get("code")
        require(isinstance(code, str) and len(code) == 6 and code.isdigit(),
                "Enter a six-digit room code.")
        room = db.session.get(Room, code)
        require(room and room.phase not in ("cancelled", "finished"), "Room not found or closed.")
        existing = next((m for m in room.members if m.name.casefold() == name.casefold()), None)
        if login and existing and existing.account and existing.account.user_id == login.user_id:
            require(existing.id not in online, "You are already connected to this room.")
            existing.token_hash = token_hash(token)
            return existing, token
        require(room.phase == "lobby", "Room not found or game already started.")
        if existing is None:
            seat = room.members[-1].seat + 1
        else:
            require(not existing.is_host and existing.id not in online, "That name is already in use.")
            seat = existing.seat
            room.members.remove(existing)

    member = Member(name=name, seat=seat, token_hash=token_hash(token))
    if login:
        member.account = AccountSeat(user_id=login.user_id)
    room.members.append(member)
    return member, token


class LoginExpired(RuleError):
    pass


def create_app(config=None):
    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "").strip() or "sqlite:///quiz.db"
    if config:
        app.config.update(config)
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if uri.startswith(("postgres://", "postgresql://")):
        uri = "postgresql+psycopg2://" + uri.split("://", 1)[1]
        app.config["SQLALCHEMY_DATABASE_URI"] = uri
    if uri.startswith("postgresql+psycopg2://"):
        app.config.setdefault("SQLALCHEMY_ENGINE_OPTIONS", {}).setdefault("pool_pre_ping", True)
    db.init_app(app)
    app.register_blueprint(accounts)
    with app.app_context():
        db.create_all()
        previous = db.select(Room).where(Room.phase.not_in(("lobby", "cancelled")), ~Room.board.has())
        for room in db.session.scalars(previous):
            room.board = make_board(legacy=True)
        db.session.commit()

    socket = SocketIO(app, async_mode="threading", max_http_buffer_size=128 * 1024)
    lock = Lock()
    connections = {}
    timers = {}

    @app.get("/")
    @app.get("/style.css")
    @app.get("/script.js")
    def asset():
        return send_from_directory(app.root_path, request.path[1:] or "index.html")

    def timer_elapsed(code):
        with lock, app.app_context():
            if timers.get(code) is not current_thread():
                return
            timers.pop(code)
            room = db.session.get(Room, code)
            if room:
                broadcast(room)

    def broadcast(room):
        timer = timers.pop(room.code, None)
        if timer:
            timer.cancel()
        remaining = answer_time_left(room)
        timed_out = None
        if remaining == 0:
            timed_out = room.buzzed_id
            reopen_buzzers(room)
            db.session.commit()
            remaining = None
        elif remaining is not None:
            timer = Timer(remaining / 1000, timer_elapsed, args=(room.code,))
            timer.daemon = True
            timers[room.code] = timer
            timer.start()

        members = {member.id: member for member in room.members}
        online = set(connections.values())
        for sid, member_id in list(connections.items()):
            if member_id not in members:
                continue
            if room.phase == "cancelled":
                del connections[sid]
                socket.emit("ended", "The room has closed.", to=sid)
            else:
                state = state_for(room, members[member_id], online)
                state.update(answerMs=remaining, timedOut=timed_out)
                socket.emit("state", state, to=sid)

    @socket.on("command")
    def command(payload=None):
        sid = request.sid
        with lock:
            try:
                require(isinstance(payload, dict), "Invalid request.")
                action = payload.get("action")
                data = payload.get("data", {})
                require(isinstance(action, str) and isinstance(data, dict), "Invalid request.")
                if action in ("create", "join", "resume"):
                    require(sid not in connections, "Leave your current room first.")
                    member, token = register(action, data, connections.values())
                    room = member.room
                    if room.phase != "lobby":
                        track_player(member)
                    db.session.commit()
                    connections[sid] = member.id
                    broadcast(room)
                    return {"token": token}

                require(sid in connections, "Join a room first.")
                member = db.session.get(Member, connections[sid])
                require(member is not None, "This session has ended.")
                room = member.room
                if action == "preview_csv":
                    require(member.is_host and room.phase == "lobby",
                            "Only the host can import questions in the lobby.")
                    return {"board": parse_board_csv(data.get("text"))}
                if answer_time_left(room) == 0:
                    broadcast(room)
                    if action in ("submit_answer", "spoken_answer", "judge_answer"):
                        return {"error": "Time is up for that answer."}
                if action in ("leave", "remove_player"):
                    target = member
                    reason = "You left in another tab."
                    if action == "remove_player":
                        require(member.is_host, "Only the host can remove players.")
                        require(room.phase != "cancelled", "This game has ended.")
                        target = next((p for p in room.players if p.id == data.get("playerId")), None)
                        require(target, "That player is not in this room.")
                        reason = "The host removed you from the room."
                    leaving_id = target.id
                    leave(room, target)
                    db.session.commit()
                    for other_sid, other_id in list(connections.items()):
                        if other_id == leaving_id:
                            del connections[other_sid]
                            if other_sid != sid:
                                socket.emit("ended", reason, to=other_sid)
                else:
                    online = set(connections.values())
                    require(room.host.id in online, "Waiting for the host to reconnect.")
                    apply_action(room, member, action, data, online)
                    db.session.commit()
                broadcast(room)
                return {"ok": True}
            except RuleError as error:
                db.session.rollback()
                return {"error": str(error), "loginExpired": isinstance(error, LoginExpired)}
            except SQLAlchemyError:
                db.session.rollback()
                app.logger.exception("Database error processing quiz command")
                return {"error": "Unable to save the game. Please try again."}

    @socket.on("disconnect")
    def disconnect(reason=None):
        with lock:
            member_id = connections.pop(request.sid, None)
            if member_id:
                member = db.session.get(Member, member_id)
                if member:
                    broadcast(member.room)

    return app


if __name__ == "__main__":
    app = create_app()
    app.extensions["socketio"].run(app, host=os.getenv("HOST", "127.0.0.1"),
                                   port=int(os.getenv("PORT", "5001")),
                                   allow_unsafe_werkzeug=True)
