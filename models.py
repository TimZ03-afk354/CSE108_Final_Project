from uuid import uuid4

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), nullable=False)
    username_key = db.Column(db.String(90), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)


class LoginSession(db.Model):
    token_hash = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False)
    user = db.relationship("User")
    expires_at = db.Column(db.Integer, nullable=False, index=True)


class AccountSeat(db.Model):
    member_id = db.Column(db.ForeignKey("member.id"), primary_key=True)
    user_id = db.Column(db.ForeignKey("user.id"), nullable=False)


class Room(db.Model):
    code = db.Column(db.String(6), primary_key=True)
    phase = db.Column(db.String(20), nullable=False, default="lobby")
    chooser_id = db.Column(db.String(32))
    active_clue = db.Column(db.String(20))
    used = db.Column(db.JSON, nullable=False, default=list)
    attempted = db.Column(db.JSON, nullable=False, default=list)
    buzzed_id = db.Column(db.String(32))
    submitted_answer = db.Column(db.String(300))
    answer_timer = db.relationship("AnswerTimer", uselist=False, cascade="all, delete-orphan")
    board = db.relationship("GameBoard", uselist=False, cascade="all, delete-orphan")
    last_result = db.relationship("GameResult", uselist=False, cascade="all, delete-orphan")
    members = db.relationship("Member", back_populates="room", order_by="Member.seat",
                              cascade="all, delete-orphan")

    @property
    def players(self):
        return [m for m in self.members if not m.is_host]

    @property
    def host(self):
        return next(m for m in self.members if m.is_host)

    @property
    def finalists(self):
        return [p for p in self.players if p.score > 0 or p.wager is not None]


class AnswerTimer(db.Model):
    room_code = db.Column(db.ForeignKey("room.code"), primary_key=True)
    deadline_ms = db.Column(db.BigInteger, nullable=False)


class GameBoard(db.Model):
    room_code = db.Column(db.ForeignKey("room.code"), primary_key=True)
    clues = db.Column(db.JSON, nullable=False)
    final_clue = db.Column(db.JSON, nullable=False)


class GameResult(db.Model):
    room_code = db.Column(db.ForeignKey("room.code"), primary_key=True)
    standings = db.Column(db.JSON, nullable=False)


class Member(db.Model):
    id = db.Column(db.String(32), primary_key=True, default=lambda: uuid4().hex)
    room_code = db.Column(db.ForeignKey("room.code"), nullable=False, index=True)
    room = db.relationship("Room", back_populates="members")
    account = db.relationship("AccountSeat", uselist=False, cascade="all, delete-orphan")
    seat = db.Column(db.Integer, nullable=False)
    name = db.Column(db.String(30), nullable=False)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    score = db.Column(db.Integer, nullable=False, default=0)
    wager = db.Column(db.Integer)
    final_answer = db.Column(db.String(300))
    correct = db.Column(db.Boolean)

    @property
    def is_host(self):
        return self.seat == 0
