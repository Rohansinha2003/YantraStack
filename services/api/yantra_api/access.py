"""Who may come in: users, passwords, sessions, one-time codes, API tokens and stored credentials."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import hmac
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session
from yantrastack.errors import YantraError

from .db import Database, default_url
from .models import AccessToken, AuditLog, Credential, Organization, User, now

ROLES = ("viewer", "operator", "admin")
SESSION_LIFE, CODE_LIFE, IDLE_LIFE = dt.timedelta(days=7), dt.timedelta(minutes=2), dt.timedelta(hours=12)
OFFLINE_GRACE = 300  # seconds an already checked session keeps working while the database is down


class AccessError(YantraError):
    pass


@dataclass(frozen=True)
class Identity:
    user: str
    role: str
    kind: str
    token_id: str
    user_id: str
    organization_id: str

    @property
    def actor(self) -> str:
        return f"user:{self.user}"

    def require(self, role: str) -> None:
        if ROLES.index(self.role) < ROLES.index(role):
            raise AccessError("PERMISSION_DENIED", f"This needs the role {role}. You are signed in as {self.role}.")


# --- Passwords and tokens ---

def hash_password(password: str) -> str:
    if len(password) < 10:
        raise AccessError("WEAK_PASSWORD", "Passwords need at least 10 characters.")
    salt = os.urandom(16)
    return f"scrypt$15$8$1${base64.b64encode(salt).decode()}${base64.b64encode(_scrypt(password, salt, 15, 8, 1)).decode()}"


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=1 << n, r=r, p=p, maxmem=1 << 27, dklen=32)


@lru_cache(1)
def _nobody() -> str:
    return hash_password(secrets.token_urlsafe(16))


def verify_password(password: str, stored: str | None) -> bool:
    """Takes the same time whether or not the user exists."""
    _, n, r, p, salt, expected = (stored or _nobody()).split("$")
    given = _scrypt(password[:1000], base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(given, base64.b64decode(expected)) and stored is not None


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()  # tokens are 256 random bits, so a slow hash adds nothing


# --- Limits ---

class Limiter:
    """Token buckets in memory. ``rate`` tokens a second, up to ``burst``."""

    def __init__(self, rate: float, burst: int) -> None:
        self.rate, self.burst = rate, burst
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, cost: float = 1) -> bool:
        at = time.monotonic()
        with self._lock:
            level, then = self._buckets.get(key, (float(self.burst), at))
            level = min(self.burst, level + (at - then) * self.rate)
            allowed = level >= cost
            self._buckets[key] = (level - cost if allowed else level, at)
            if len(self._buckets) > 10000:
                self._buckets = {k: v for k, v in self._buckets.items() if v[0] < self.burst - 0.01 and at - v[1] < 3600}
            return allowed


# --- Stored credentials ---

class Vault:
    """Encrypts secrets with a key kept next to, not inside, the database."""

    def __init__(self, home: Path) -> None:
        self.path = home / "keys" / "vault.key"

    def _key(self) -> AESGCM:
        if not self.path.exists():
            self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with os.fdopen(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(AESGCM.generate_key(256))
        return AESGCM(self.path.read_bytes())

    def seal(self, name: str, secret: str) -> str:
        nonce = os.urandom(12)
        return base64.b64encode(nonce + self._key().encrypt(nonce, secret.encode(), name.encode())).decode()

    def open(self, name: str, sealed: str) -> str:
        raw = base64.b64decode(sealed)
        try:
            return self._key().decrypt(raw[:12], raw[12:], name.encode()).decode()
        except InvalidTag:
            raise AccessError("CREDENTIAL_UNREADABLE", f"The stored credential {name} cannot be decrypted with this computer's key. Enter it again.") from None

    def save(self, s: Session, name: str, secret: str, by: str) -> None:
        row = s.scalar(select(Credential).where(Credential.name == name))
        if row is None:
            s.add(Credential(name=name, ciphertext=self.seal(name, secret), created_by=by))
        else:
            row.ciphertext, row.created_by, row.created_at = self.seal(name, secret), by, now()

    def load(self, s: Session, name: str) -> str | None:
        row = s.scalar(select(Credential).where(Credential.name == name))
        return self.open(name, row.ciphertext) if row else None


# --- Users and sessions ---

class Access:
    def __init__(self, db: Database) -> None:
        self.db = db
        self._checked: dict[str, tuple[Identity, dt.datetime, float]] = {}  # hash -> identity, expiry, last check

    def organization(self, s: Session) -> Organization:
        found = s.scalar(select(Organization).order_by(Organization.created_at).limit(1))
        if found is None:
            found = Organization(name="local")
            s.add(found)
            s.flush()
        return found

    def add_user(self, name: str, password: str | None, role: str, by: str = "local") -> dict[str, Any]:
        if role not in ROLES:
            raise AccessError("INVALID_ROLE", f"Roles are {', '.join(ROLES)}.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,62}", name):
            raise AccessError("INVALID_REQUEST", "User names use lower-case letters, digits, dots and hyphens.")
        hashed = hash_password(password) if password is not None else None
        try:
            with self.db.session() as s:
                user = User(organization=self.organization(s), name=name, password_hash=hashed, role=role)
                s.add(user)
                s.add(AuditLog(actor=by, action="users.add", target=name, outcome="ok", details={"role": role}))
                s.flush()
                return describe(user)
        except IntegrityError:
            raise AccessError("USER_EXISTS", f"There is already a user called {name}.") from None

    def update_user(self, name: str, by: str, *, role: str | None = None, password: str | None = None, disabled: bool | None = None) -> dict[str, Any]:
        if role is not None and role not in ROLES:
            raise AccessError("INVALID_ROLE", f"Roles are {', '.join(ROLES)}.")
        with self.db.session() as s:
            user = self._user(s, name)
            if (disabled or (role and role != "admin")) and user.role == "admin":
                self._keep_one_admin(s, user)
            changed: dict[str, Any] = {}
            if role is not None:
                user.role = changed["role"] = role
            if disabled is not None:
                user.disabled = changed["disabled"] = disabled
            if password is not None:
                user.password_hash, changed["password"] = hash_password(password), "changed"
            s.execute(delete(AccessToken).where(AccessToken.user_id == user.id))  # signed in with the old rights
            s.add(AuditLog(actor=by, action="users.update", target=name, outcome="ok", details=changed))
            self._checked.clear()
            return describe(user)

    def change_password(self, who: Identity, current: str, new: str) -> None:
        """A person's own password. Every other session and token ends, in case somebody else knew the old one."""
        if who.kind != "session":
            raise AccessError("PERMISSION_DENIED", "An API token cannot change a password. Sign in to Studio.")
        with self.db.session() as s:
            user = s.get_one(User, who.user_id)
            if user.password_hash and not verify_password(current, user.password_hash):
                s.add(AuditLog(actor=who.actor, action="users.password", target=user.name, outcome="refused"))
                s.commit()
                raise AccessError("WRONG_PASSWORD", "The current password is wrong.")
            user.password_hash = hash_password(new)
            s.execute(delete(AccessToken).where(AccessToken.user_id == user.id, AccessToken.id != who.token_id))
            s.add(AuditLog(actor=who.actor, action="users.password", target=user.name, outcome="ok"))
        self._checked.clear()

    def remove_user(self, name: str, by: str = "local") -> None:
        with self.db.session() as s:
            user = self._user(s, name)
            if user.role == "admin":
                self._keep_one_admin(s, user)
            s.delete(user)
            s.add(AuditLog(actor=by, action="users.remove", target=name, outcome="ok"))
        self._checked.clear()

    def users(self) -> list[dict[str, Any]]:
        with self.db.session() as s:
            return [describe(u) for u in s.scalars(select(User).order_by(User.name))]

    def _user(self, s: Session, name: str) -> User:
        user = s.scalar(select(User).where(User.name == name))
        if user is None:
            raise AccessError("UNKNOWN_USER", f"There is no user called {name}.")
        return user

    def _keep_one_admin(self, s: Session, user: User) -> None:
        others = s.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.disabled.is_(False), User.id != user.id))
        if not others:
            raise AccessError("LAST_ADMIN", "This is the last administrator. Add another one first.")

    # --- Signing in ---

    def login(self, name: str, password: str) -> tuple[str, Identity]:
        with self.db.session() as s:
            user = s.scalar(select(User).where(User.name == name, User.disabled.is_(False)))
            if not verify_password(password, user.password_hash if user else None) or user is None:
                s.add(AuditLog(actor=f"user:{name[:60]}", action="auth.login", target="password", outcome="refused"))
                s.commit()
                raise AccessError("WRONG_PASSWORD", "The name or the password is wrong.")
            return self._open(s, user, "session", "password", SESSION_LIFE)

    def redeem(self, code: str) -> tuple[str, Identity]:
        """Exchange a one-time code for a session. A code works once."""
        with self.db.session() as s:
            row = s.scalar(select(AccessToken).where(AccessToken.token_hash == digest(code), AccessToken.kind == "code"))
            used = s.execute(delete(AccessToken).where(AccessToken.id == row.id)) if row else None
            if row is None or not getattr(used, "rowcount", 0) or row.expires_at < now() or row.user.disabled:
                s.commit()
                raise AccessError("INVALID_CODE", "This sign-in link has expired or was already used. Create a new one with: yantra studio")
            return self._open(s, row.user, "session", "one-time code", SESSION_LIFE)

    def _open(self, s: Session, user: User, kind: str, label: str, life: dt.timedelta, role: str | None = None) -> tuple[str, Identity]:
        token = f"yantra_{'s' if kind == 'session' else 'c' if kind == 'code' else 't'}_{secrets.token_urlsafe(32)}"
        row = AccessToken(user=user, kind=kind, token_hash=digest(token), label=label, role=role or user.role, expires_at=now() + life)
        s.add(row)
        if kind == "session":
            user.last_login_at = now()
            s.add(AuditLog(actor=f"user:{user.name}", action="auth.login", target=label, outcome="ok"))
        s.flush()
        return token, Identity(user.name, row.role, kind, row.id, user.id, user.organization_id)

    def create_code(self) -> str:
        """For whoever can already run commands as the owner of this computer's YantraStack folder."""
        with self.db.session() as s:
            return self._open(s, self._owner(s), "code", "yantra studio", CODE_LIFE)[0]

    def owner(self) -> Identity:
        with self.db.session() as s:
            user = self._owner(s)
            return Identity(user.name, user.role, "local", "", user.id, user.organization_id)

    def _owner(self, s: Session) -> User:
        """The first administrator, or an account without a password until there is one."""
        owner = s.scalar(select(User).where(User.role == "admin", User.disabled.is_(False)).order_by(User.created_at).limit(1))
        if owner is None:
            owner = User(organization=self.organization(s), name="owner", password_hash=None, role="admin")
            s.add(owner)
            s.flush()
        return owner

    def create_token(self, who: Identity, label: str, role: str, days: int) -> tuple[str, dict[str, Any]]:
        if role not in ROLES:
            raise AccessError("INVALID_ROLE", f"Roles are {', '.join(ROLES)}.")
        who.require(role)
        with self.db.session() as s:
            user = s.get_one(User, who.user_id)
            token, identity = self._open(s, user, "api", label, dt.timedelta(days=max(1, min(days, 365))), role)
            s.add(AuditLog(actor=who.actor, action="tokens.create", target=label, outcome="ok", details={"role": role, "days": days}))
            return token, {"id": identity.token_id, "label": label, "role": role}

    def tokens(self, who: Identity) -> list[dict[str, Any]]:
        with self.db.session() as s:
            rows = s.scalars(select(AccessToken).where(AccessToken.user_id == who.user_id, AccessToken.kind != "code", AccessToken.expires_at > now()).order_by(AccessToken.created_at.desc()))
            return [{"id": r.id, "kind": r.kind, "label": r.label, "role": r.role, "created_at": r.created_at, "expires_at": r.expires_at, "last_used_at": r.last_used_at, "current": r.id == who.token_id} for r in rows]

    def revoke(self, who: Identity, token_id: str) -> None:
        with self.db.session() as s:
            row = s.scalar(select(AccessToken).where(AccessToken.id == token_id, AccessToken.user_id == who.user_id))
            if row is None:
                raise AccessError("UNKNOWN_TOKEN", "There is no such session or token.")
            s.delete(row)
            s.add(AuditLog(actor=who.actor, action="tokens.revoke", target=row.label, outcome="ok"))
        self._checked.clear()

    def check(self, token: str) -> Identity | None:
        """Who this token belongs to. Checked against the database at most every ten seconds."""
        key, at = digest(token), time.monotonic()
        known = self._checked.get(key)
        if known and at - known[2] < 10 and known[1] > now():
            return known[0]
        try:
            with self.db.session() as s:
                row = s.scalar(select(AccessToken).where(AccessToken.token_hash == key, AccessToken.kind != "code"))
                if row is None or row.expires_at < now() or row.user.disabled or (row.kind == "session" and row.last_used_at and now() - row.last_used_at > IDLE_LIFE):
                    self._checked.pop(key, None)
                    return None
                if row.last_used_at is None or now() - row.last_used_at > dt.timedelta(minutes=1):
                    s.execute(update(AccessToken).where(AccessToken.id == row.id).values(last_used_at=now()))
                role = min(row.role, row.user.role, key=ROLES.index)
                identity = Identity(row.user.name, role, row.kind, row.id, row.user_id, row.user.organization_id)
                self._checked[key] = (identity, row.expires_at, at)
        except SQLAlchemyError:
            if known and at - known[2] < OFFLINE_GRACE and known[1] > now():
                return known[0]  # people who are already working can still stop a machine
            raise AccessError("DATABASE_UNAVAILABLE", "The database cannot be reached, so nobody new can sign in. The robots and the local command line are not affected.") from None
        if len(self._checked) > 5000:
            self._checked.clear()
        return identity

    def clean(self) -> None:
        with self.db.session() as s:
            s.execute(delete(AccessToken).where(AccessToken.expires_at < now()))


def describe(user: User) -> dict[str, Any]:
    return {"name": user.name, "role": user.role, "disabled": user.disabled, "has_password": user.password_hash is not None, "created_at": user.created_at, "last_login_at": user.last_login_at}


# --- For the command line, which runs as the owner of the folder ---

def local_access(home: Path) -> Access:
    home.mkdir(parents=True, exist_ok=True, mode=0o700)  # people may be added before the first start
    db = Database(default_url(home))
    try:
        db.upgrade()
    except SQLAlchemyError as exc:
        db.close()
        raise AccessError("DATABASE_UNAVAILABLE", f"The database cannot be used: {str(exc.__cause__ or exc).splitlines()[0]}") from None
    return Access(db)


def create_login_code(home: Path) -> str:
    access = local_access(home)
    try:
        return access.create_code()
    finally:
        access.db.close()


def create_token(home: Path, label: str, role: str, days: int) -> dict[str, Any]:
    """For a script or a monitoring system. The token belongs to the owner, who can see and end it in Studio."""
    access = local_access(home)
    try:
        token, about = access.create_token(access.owner(), label, role, days)
        return {**about, "days": days, "token": token}
    finally:
        access.db.close()


def add_user(home: Path, name: str, password: str, role: str) -> dict[str, Any]:
    access = local_access(home)
    try:
        return _plain(access.add_user(name, password, role))
    finally:
        access.db.close()


def remove_user(home: Path, name: str) -> None:
    access = local_access(home)
    try:
        access.remove_user(name)
    finally:
        access.db.close()


def list_users(home: Path) -> list[dict[str, Any]]:
    access = local_access(home)
    try:
        return [_plain(u) for u in access.users()]
    finally:
        access.db.close()


def _plain(row: dict[str, Any]) -> dict[str, Any]:
    """Times as milliseconds, as everywhere else in the command line."""
    return {k: int(v.timestamp() * 1000) if isinstance(v, dt.datetime) else v for k, v in row.items()}
