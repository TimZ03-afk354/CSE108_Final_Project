import hashlib
import secrets
import time

from flask import Blueprint, request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from game import RuleError, clean_board, clean_text
from models import LoginSession, PlayerResult, SavedBoard, User, db

accounts = Blueprint("accounts", __name__, url_prefix="/api")
SESSION_SECONDS = 24 * 60 * 60
PASSWORD_ERROR = "Use a password with 8–128 characters."


def valid_password(value):
    return isinstance(value, str) and 8 <= len(value) <= 128 and bool(value.strip())


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def find_login(token):
    if not isinstance(token, str) or not token or not token.isascii():
        return None
    login = db.session.get(LoginSession, token_hash(token))
    return login if login and login.expires_at > time.time() else None


def request_login():
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return find_login(token) if scheme.lower() == "bearer" else None


def issue_login(user):
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.session.execute(db.delete(LoginSession).where(LoginSession.expires_at <= now))
    db.session.add(LoginSession(user=user, token_hash=token_hash(token),
                                expires_at=now + SESSION_SECONDS))
    db.session.commit()
    return {"username": user.username, "token": token}


@accounts.after_request
def no_cache(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@accounts.post("/signup", defaults={"signup": True})
@accounts.post("/login", defaults={"signup": False})
def authenticate(signup):
    if request.content_length and request.content_length > 4096:
        return {"error": "Account request is too large."}, 413
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return {"error": "Enter a username and password."}, 400
    username, password = data.get("username"), data.get("password")
    username = username.strip() if isinstance(username, str) else ""
    if not 3 <= len(username) <= 30 or not all(c.isalnum() or c in "_-." for c in username):
        return {"error": "Use 3–30 letters, numbers, periods, underscores or hyphens."}, 400
    key = username.casefold()
    if signup:
        if not valid_password(password):
            return {"error": PASSWORD_ERROR}, 400
        user = User(username=username, username_key=key,
                    password_hash=generate_password_hash(password, method="scrypt"))
        db.session.add(user)
    else:
        user = db.session.scalar(db.select(User).filter_by(username_key=key).with_for_update())
        if not user or not valid_password(password) or not check_password_hash(user.password_hash, password):
            return {"error": "Incorrect username or password."}, 401

    try:
        return issue_login(user)
    except IntegrityError:
        db.session.rollback()
        return {"error": "That username is taken. Try another or log in."}, 409


@accounts.post("/change-password")
def change_password():
    login = request_login()
    if not login:
        return {"error": "Your login expired. Log in again to change your password."}, 401
    if request.content_length and request.content_length > 4096:
        return {"error": "Account request is too large."}, 400
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return {"error": "Enter your current and new passwords."}, 400
    current, new = data.get("currentPassword"), data.get("newPassword")
    if not valid_password(new):
        return {"error": PASSWORD_ERROR}, 400
    user = db.session.get(User, login.user_id, with_for_update=True)
    if not valid_password(current) or not check_password_hash(user.password_hash, current):
        return {"error": "Current password is incorrect."}, 400
    if new == current:
        return {"error": "Choose a different password."}, 400

    user.password_hash = generate_password_hash(new, method="scrypt")
    db.session.execute(db.delete(LoginSession).where(LoginSession.user_id == user.id))
    return issue_login(user)


@accounts.get("/account")
def account():
    login = request_login()
    if not login:
        return {"error": "Your login expired. Log in again or play as a guest."}, 401
    return {"username": login.user.username}


@accounts.get("/profile")
def profile():
    login = request_login()
    if not login:
        return {"error": "Log in again to see your profile."}, 401

    owned = PlayerResult.user_id == login.user_id
    totals = db.select(
        func.count().label("games"),
        func.count().filter(PlayerResult.place == 1, PlayerResult.tied.is_(False)).label("wins"),
        func.max(PlayerResult.score).label("best"),
        func.avg(PlayerResult.score).label("average"),
        func.sum(PlayerResult.correct).label("correct"),
        func.sum(PlayerResult.attempts).label("attempts"),
    ).where(owned, PlayerResult.custom.is_(False))
    row = db.session.execute(totals).one()
    stats = dict(games=row.games, wins=row.wins, bestScore=row.best,
                 winRate=round(100 * row.wins / row.games, 1) if row.games else None,
                 averageScore=round(float(row.average), 1) if row.games else None,
                 correct=row.correct or 0, attempts=row.attempts or 0,
                 accuracy=round(100 * row.correct / row.attempts, 1) if row.attempts else None)

    history = db.select(PlayerResult).where(owned).order_by(PlayerResult.id.desc())
    if "before" in request.args:
        before = request.args.get("before", type=int)
        if not before or not 0 < before <= 2**31 - 1:
            return {"error": "Invalid match history page."}, 400
        history = history.where(PlayerResult.id < before)
    limit = 10
    results = db.session.scalars(history.limit(limit + 1)).all()
    matches = [dict(finishedAt=result.finished_at, mode="Custom" if result.custom else "Random",
                    score=result.score, place=result.place, tied=result.tied,
                    players=result.player_count, correct=result.correct, attempts=result.attempts)
               for result in results[:limit]]
    return dict(stats=stats, matches=matches, next=results[limit - 1].id if len(results) > limit else None)


@accounts.route("/boards", methods=["GET", "POST"])
@accounts.route("/boards/<board_id>", methods=["GET", "PATCH", "DELETE"])
def boards(board_id=None):
    login = request_login()
    if not login:
        return {"error": "Log in again to access your saved boards."}, 401

    owned = db.select(SavedBoard).filter_by(user_id=login.user_id)
    if board_id is not None:
        saved = db.session.scalar(owned.filter_by(id=board_id))
        if saved is None:
            return {"error": "Saved board not found."}, 404
        if request.method == "DELETE":
            db.session.delete(saved)
            db.session.commit()
            return {"ok": True}
        if request.method in ("GET", "HEAD"):
            return {"id": saved.id, "name": saved.name, "board": saved.board}
    elif request.method in ("GET", "HEAD"):
        items = owned.with_only_columns(SavedBoard.id, SavedBoard.name).order_by(SavedBoard.name_key)
        return {"boards": [dict(id=row.id, name=row.name) for row in db.session.execute(items)]}
    else:
        saved = SavedBoard(user_id=login.user_id)

    if request.content_length and request.content_length > 128 * 1024:
        return {"error": "Board is too large."}, 413
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return {"error": "Enter a board name and questions."}, 400
    try:
        saved.name = clean_text(data.get("name"), "board name", 60)
        saved.name_key = saved.name.casefold()
        if board_id is None or "board" in data:
            saved.board = clean_board(data.get("board"))
        db.session.add(saved)
        db.session.commit()
    except RuleError as error:
        db.session.rollback()
        return {"error": str(error)}, 400
    except IntegrityError:
        db.session.rollback()
        return {"error": "You already have a board with that name. Choose a different one."}, 409
    return {"id": saved.id, "name": saved.name}, 200 if board_id else 201


@accounts.post("/logout")
def logout():
    login = request_login()
    if login:
        db.session.delete(login)
        db.session.commit()
    return {"ok": True}
