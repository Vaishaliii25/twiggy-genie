"""Passwords, bearer tokens and profiles."""

import base64
import hashlib
import hmac
import secrets
import time

from sqlalchemy import delete, select

from .config import settings
from .db import Cart, Session, Token, User
from .errors import Refusal
from .geo import CITIES, canonical_city
from .rules import canonical_allergens

_N, _R, _P = 2**15, 8, 1


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, maxmem=2**26, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{base64.b64encode(salt).decode()}${base64.b64encode(_scrypt(password, salt)).decode()}"


_DUMMY = hash_password(secrets.token_hex(8))


def check_password(password: str, stored: str | None) -> bool:
    # An unknown email costs the same time as a wrong password.
    salt, digest = (base64.b64decode(p) for p in (stored or _DUMMY).split("$"))
    return hmac.compare_digest(_scrypt(password, salt), digest) and stored is not None


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_token(user_id: str, kind: str) -> str:
    token = f"twg_{secrets.token_urlsafe(32)}"
    expires = time.time() + settings.session_days * 86400
    async with Session.begin() as db:
        db.add(Token(hash=_hash_token(token), user_id=user_id, kind=kind, expires_at=expires))
    return token


async def revoke_token(token: str) -> None:
    async with Session.begin() as db:
        await db.execute(delete(Token).where(Token.hash == _hash_token(token)))


async def user_for_token(token: str) -> User | None:
    async with Session() as db:
        return await db.scalar(
            select(User)
            .join(Token, Token.user_id == User.id)
            .where(Token.hash == _hash_token(token), Token.expires_at > time.time())
        )


async def get_user(user_id: str) -> User:
    async with Session() as db:
        user = await db.get(User, user_id)
    if user is None:
        raise Refusal("NOT_FOUND", "User not found.", 404)
    return user


def _city(name: str) -> str:
    city = canonical_city(name)
    if city is None:
        raise Refusal("UNKNOWN_CITY", f"Twiggy delivers in {', '.join(CITIES)}.", 422)
    return city


async def create_user(
    *,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None = None,
    address: str = "",
    name: str = "",
    email: str | None = None,
    password: str | None = None,
) -> User:
    city = _city(city)
    lat, lng = CITIES[city]
    user = User(
        email=email.lower() if email else None,
        password_hash=hash_password(password) if password else None,
        name=name,
        city=city,
        address=address or f"City centre, {city}",
        lat=lat,
        lng=lng,
        diet=diet,
        allergens=canonical_allergens(allergens),
        budget=budget,
    )
    async with Session.begin() as db:
        if email and await db.scalar(select(User.id).where(User.email == email.lower())):
            raise Refusal("EMAIL_TAKEN", "An account with this email already exists.")
        db.add(user)
        await db.flush()
        db.add(Cart(user_id=user.id, avoid_allergens=[]))
    return user


async def update_profile(user_id: str, changes: dict) -> User:
    async with Session.begin() as db:
        user = await db.get(User, user_id, with_for_update=True)
        if "city" in changes:
            city = _city(changes.pop("city"))
            if city != user.city:
                user.city, (user.lat, user.lng) = city, CITIES[city]
                user.address = changes.get("address") or f"City centre, {city}"
        if "allergens" in changes:
            user.allergens = canonical_allergens(changes.pop("allergens"))
        for key in ("name", "address", "diet", "budget"):
            if key in changes:
                setattr(user, key, changes[key])
    return user


async def login(email: str, password: str) -> User:
    async with Session() as db:
        user = await db.scalar(select(User).where(User.email == email.lower()))
    if not check_password(password, user.password_hash if user else None):
        raise Refusal("BAD_LOGIN", "Wrong email or password.", 401)
    return user
