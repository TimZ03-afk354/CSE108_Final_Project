"""Optional accounts. Game seats use separate reconnect tokens."""
import hashlib
import secrets
import time

from flask import Blueprint, request
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash

from models import LoginSession, User, db

accounts = Blueprint("accounts", __name__, url_prefix="/api")
SESSION_SECONDS = 24 * 60 * 60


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
    if not isinstance(password, str) or not 8 <= len(password) <= 128 or not password.strip():
        return {"error": "Use a password with 8–128 characters."}, 400

    key = username.casefold()
    if signup:
        user = User(username=username, username_key=key,
                    password_hash=generate_password_hash(password, method="scrypt"))
        db.session.add(user)
    else:
        user = db.session.scalar(db.select(User).filter_by(username_key=key))
        if not user or not check_password_hash(user.password_hash, password):
            return {"error": "Incorrect username or password."}, 401

    token = secrets.token_urlsafe(32)
    now = int(time.time())
    try:
        db.session.execute(db.delete(LoginSession).where(LoginSession.expires_at <= now))
        db.session.add(LoginSession(user=user, token_hash=token_hash(token),
                                    expires_at=now + SESSION_SECONDS))
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return {"error": "That username is taken. Try another or log in."}, 409
    return {"username": user.username, "token": token}


@accounts.get("/account")
def account():
    login = request_login()
    if not login:
        return {"error": "Your login expired. Log in again or play as a guest."}, 401
    return {"username": login.user.username}


@accounts.post("/logout")
def logout():
    login = request_login()
    if login:
        db.session.delete(login)
        db.session.commit()
    return {"ok": True}
