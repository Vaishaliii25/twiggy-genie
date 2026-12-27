"""Tables and sessions. SQLite by default, Postgres through DATABASE_URL."""

import json
import time
import uuid

from sqlalchemy import JSON, ForeignKey, Index, UniqueConstraint, event, func, select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .config import settings


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}"


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: new_id("usr"))
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    name: Mapped[str] = mapped_column(default="")
    city: Mapped[str]
    address: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    budget: Mapped[int | None]
    created_at: Mapped[float] = mapped_column(default=time.time)


class Token(Base):
    """Only the hash of a bearer token is stored."""

    __tablename__ = "tokens"
    hash: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]  # session | mcp | eval
    expires_at: Mapped[float]


class Restaurant(Base):
    __tablename__ = "restaurants"
    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str] = mapped_column(index=True)
    cuisine: Mapped[str]
    description: Mapped[str]  # untrusted, never sent out
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[float]
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    price: Mapped[int]
    prep_minutes: Mapped[int]
    rating: Mapped[float]


class Cart(Base):
    """One per user. Locking its row serialises cart changes."""

    __tablename__ = "carts"
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), primary_key=True)
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    # Limits the user stated for this order only, on top of their profile.
    avoid_allergens: Mapped[list[str]] = mapped_column(JSON, default=list)
    diet: Mapped[str | None]


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (UniqueConstraint("user_id", "dish_id"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(ForeignKey("carts.user_id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]


class Confirmation(Base):
    __tablename__ = "confirmations"
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: new_id("cnf"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    fingerprint: Mapped[str]  # hash of the exact cart, prices and address
    total: Mapped[int]
    step: Mapped[int] = mapped_column(default=1)  # 2 = the second yes on a large order
    state: Mapped[str] = mapped_column(default="active")  # active | used | superseded
    expires_at: Mapped[float]


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (Index("ix_orders_user_placed", "user_id", "placed_at"),)
    id: Mapped[str] = mapped_column(primary_key=True, default=lambda: new_id("ord"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    confirmation_id: Mapped[str] = mapped_column(ForeignKey("confirmations.id"), unique=True)
    address: Mapped[str]
    total: Mapped[int]
    eta_minutes: Mapped[int]
    placed_at: Mapped[float]
    cancelled_at: Mapped[float | None]


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(ForeignKey("orders.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    name: Mapped[str]
    price: Mapped[int]
    quantity: Mapped[int]


class Group(Base):
    """A cart that friends can add to. The id is the secret part of the link."""

    __tablename__ = "group_orders"
    id: Mapped[str] = mapped_column(primary_key=True)
    host_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    created_at: Mapped[float]
    expires_at: Mapped[float]
    closed: Mapped[bool] = mapped_column(default=False)
    order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"))


class Guest(Base):
    __tablename__ = "group_guests"
    id: Mapped[str] = mapped_column(primary_key=True)
    group_id: Mapped[str] = mapped_column(ForeignKey("group_orders.id"), index=True)
    name: Mapped[str]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = mapped_column(JSON)
    token_hash: Mapped[str] = mapped_column(unique=True)
    joined_at: Mapped[float] = mapped_column(default=time.time)


class Pick(Base):
    """A friend's share of a cart item."""

    __tablename__ = "group_picks"
    __table_args__ = (UniqueConstraint("guest_id", "dish_id"),)
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    guest_id: Mapped[str] = mapped_column(ForeignKey("group_guests.id"), index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int]


def make_engine(url: str) -> AsyncEngine:
    if url.startswith(("postgres://", "postgresql://")):
        url = "postgresql+asyncpg://" + url.split("://", 1)[1]
    if not url.startswith("sqlite"):
        return create_async_engine(url, pool_pre_ping=True)
    engine = create_async_engine(url, connect_args={"timeout": 30})

    # SQLite has no row locks, so take the write lock at the start of each transaction.
    @event.listens_for(engine.sync_engine, "connect")
    def _connect(conn, _record):
        conn.isolation_level = None
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")

    @event.listens_for(engine.sync_engine, "begin")
    def _begin(conn):
        conn.exec_driver_sql("BEGIN IMMEDIATE")

    return engine


engine = make_engine(settings.database_url)
Session = async_sessionmaker(engine, expire_on_commit=False)


async def init_db() -> None:
    """Create tables and load the dataset once."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with Session.begin() as db:
        if await db.scalar(select(func.count()).select_from(Restaurant)):
            return
        for model, file in ((Restaurant, "restaurants.json"), (Dish, "dishes.json")):
            rows = json.loads((settings.data_dir / file).read_text(encoding="utf-8"))
            await db.run_sync(lambda s, m=model, r=rows: s.bulk_insert_mappings(m, r))
            await db.flush()
