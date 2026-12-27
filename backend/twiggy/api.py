"""REST API used by the web app, plus the token endpoint for automated tests."""

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field

from . import auth, groups, service
from .catalog import Filters
from .config import settings
from .db import User
from .errors import Refusal
from .mealtime import now_in_india
from .rules import Diet
from .schemas import (
    CartView,
    GroupMenu,
    GroupView,
    HostGroup,
    Menu,
    OrderHistory,
    OrderPreview,
    OrderView,
    Profile,
    SearchResult,
    Suggestions,
)

router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)
Credentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


async def current_user(credentials: Credentials) -> User:
    user = await auth.user_for_token(credentials.credentials) if credentials else None
    if user is None:
        raise Refusal("NOT_SIGNED_IN", "Sign in first.", 401)
    return user


CurrentUser = Annotated[User, Depends(current_user)]


def friend_token(credentials: Credentials) -> str:
    """A friend's token only works for their group order, never as a sign-in."""
    return credentials.credentials if credentials else ""


FriendToken = Annotated[str, Depends(friend_token)]


class ProfileFields(BaseModel):
    diet: Diet = "nonveg"
    allergens: list[str] = Field(default_factory=list, max_length=20)
    city: str = "Bengaluru"
    budget: int | None = Field(None, ge=1)


class SignUp(ProfileFields):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field("", max_length=80)
    address: str = Field("", max_length=200)


class Login(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)


class ProfileUpdate(BaseModel):
    name: str | None = Field(None, max_length=80)
    address: str | None = Field(None, max_length=200)
    city: str | None = None
    diet: Diet | None = None
    allergens: list[str] | None = Field(None, max_length=20)
    budget: int | None = Field(None, ge=1)


class AddItem(BaseModel):
    dish_id: str
    quantity: int = Field(1, ge=1, le=20)
    replace_cart: bool = False


class SetQuantity(BaseModel):
    quantity: int = Field(ge=0, le=20)


class JoinGroup(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=30)
    diet: Diet
    allergens: list[str] = Field(default_factory=list, max_length=20)


class PlaceOrder(BaseModel):
    confirmation_id: str


@router.post("/eval/token")
async def eval_token(profile: ProfileFields) -> dict[str, str]:
    """Create a fresh user with this profile and return its bearer token."""
    if not settings.eval_token_enabled:
        raise Refusal("NOT_FOUND", "Not found.", 404)
    user = await auth.create_user(**profile.model_dump())
    return {"token": await auth.issue_token(user.id, "eval")}


@router.post("/auth/signup", status_code=201)
async def signup(body: SignUp) -> dict[str, str]:
    user = await auth.create_user(**body.model_dump())
    return {"token": await auth.issue_token(user.id, "session")}


@router.post("/auth/login")
async def login(body: Login) -> dict[str, str]:
    user = await auth.login(body.email, body.password)
    return {"token": await auth.issue_token(user.id, "session")}


@router.post("/auth/logout", status_code=204)
async def logout(_: CurrentUser, credentials: Credentials) -> None:
    await auth.revoke_token(credentials.credentials)


@router.post("/mcp-token", status_code=201)
async def mcp_token(user: CurrentUser) -> dict[str, str]:
    """A separate token to paste into Claude Desktop, Cursor or MCP Inspector."""
    return {"token": await auth.issue_token(user.id, "mcp")}


@router.get("/me")
async def me(user: CurrentUser) -> Profile:
    return service.profile_view(user)


@router.patch("/me")
async def update_me(user: CurrentUser, body: ProfileUpdate) -> Profile:
    changes = body.model_dump(exclude_unset=True)
    # Only the budget can be cleared.
    changes = {k: v for k, v in changes.items() if v is not None or k == "budget"}
    return service.profile_view(await auth.update_profile(user.id, changes))


@router.get("/restaurants")
async def restaurants(
    user: CurrentUser,
    query: str = "",
    cuisine: str = "",
    restaurant_name: str = "",
    veg_only: bool = False,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    sort: Literal["best", "rating", "price", "eta"] = "best",
    limit: Annotated[int, Query(ge=1, le=20)] = 10,
) -> SearchResult:
    filters = Filters(
        query, restaurant_name, cuisine, veg_only, max_price, min_rating, max_eta_minutes,
        min_spice, max_spice, sort, limit,
    )  # fmt: skip
    return await service.search(user.id, filters)


@router.get("/suggestions")
async def suggestions(user: CurrentUser) -> Suggestions:
    return await service.suggestions(user.id, now_in_india())


@router.get("/restaurants/{restaurant_id}/menu")
async def menu(user: CurrentUser, restaurant_id: str) -> Menu:
    return await service.get_menu(user.id, restaurant_id)


@router.get("/cart")
async def cart(user: CurrentUser) -> CartView:
    return await service.view_cart(user.id)


@router.post("/cart/items")
async def add_item(user: CurrentUser, body: AddItem) -> CartView:
    return await service.add_to_cart(
        user.id, body.dish_id, body.quantity, replace_cart=body.replace_cart
    )


@router.put("/cart/items/{dish_id}")
async def set_quantity(user: CurrentUser, dish_id: str, body: SetQuantity) -> CartView:
    return await service.update_cart_item(user.id, dish_id, body.quantity)


@router.post("/orders/preview")
async def preview(user: CurrentUser) -> OrderPreview:
    return await service.preview_order(user.id)


@router.post("/orders", status_code=201)
async def place(user: CurrentUser, body: PlaceOrder) -> OrderView:
    return await service.place_order(user.id, body.confirmation_id)


@router.get("/orders")
async def orders(user: CurrentUser) -> OrderHistory:
    return await service.order_history(user.id, 20)


@router.get("/orders/{order_id}")
async def order(user: CurrentUser, order_id: str) -> OrderView:
    return await service.track_order(user.id, order_id)


@router.get("/orders/{order_id}/events")
async def order_events(user: CurrentUser, order_id: str) -> StreamingResponse:
    """Server-sent events: the order now, then again each time its status changes."""
    first = await service.track_order(user.id, order_id)  # a wrong id should be a plain 404

    async def events() -> AsyncIterator[str]:
        view, sent = first, None
        while True:
            if view.status != sent:
                sent = view.status
                yield f"data: {view.model_dump_json()}\n\n"
            if sent in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(2)
            view = await service.track_order(user.id, order_id)

    return StreamingResponse(
        events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
    )


@router.post("/orders/{order_id}/cancel")
async def cancel(user: CurrentUser, order_id: str) -> OrderView:
    return await service.cancel_order(user.id, order_id)


@router.get("/group")
async def my_group(user: CurrentUser) -> HostGroup:
    """The open group order and the shared cart."""
    return await groups.for_host(user.id)


@router.post("/group")
async def share_cart(user: CurrentUser) -> HostGroup:
    return await groups.share(user.id)


@router.delete("/group", status_code=204)
async def stop_sharing(user: CurrentUser) -> None:
    await groups.stop(user.id)


@router.get("/groups/{code}")
async def group(code: str) -> GroupView:
    return await groups.for_friends(code)


@router.post("/groups/{code}/guests", status_code=201)
async def join_group(code: str, body: JoinGroup) -> dict[str, str]:
    return await groups.join(code, body.name, body.diet, body.allergens)


@router.get("/groups/{code}/menu")
async def group_menu(
    code: str,
    token: FriendToken,
    query: Annotated[str, Query(max_length=200)] = "",
    restaurant_id: str = "",
) -> GroupMenu:
    return await groups.menu(code, token, query, restaurant_id)


@router.put("/groups/{code}/dishes/{dish_id}")
async def set_group_dish(
    code: str, dish_id: str, token: FriendToken, body: SetQuantity
) -> GroupView:
    return await groups.set_dish(code, token, dish_id, body.quantity)
