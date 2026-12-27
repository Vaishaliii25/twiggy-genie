"""Typed outputs shared by the REST API and the MCP tools."""

from typing import Literal

from pydantic import BaseModel, Field

from .simulator import Status


class DishView(BaseModel):
    dish_id: str
    name: str
    price: int = Field(description="Rupees, all-in. There are no extra fees.")
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int = Field(description="0 (none) to 5 (very hot)")
    allergens: list[str]
    rating: float
    eta_minutes: int = Field(description="Preparation plus travel to the user's address")


class MenuDish(DishView):
    can_order: bool
    blocked_reason: str | None = None


class RestaurantView(BaseModel):
    restaurant_id: str
    name: str
    city: str
    cuisine: str
    description: str = Field(description="Written by Twiggy from verified fields")
    rating: float
    is_open: bool
    open_hours: str
    distance_km: float
    travel_minutes: int


class RestaurantHit(RestaurantView):
    dishes: list[DishView] = Field(description="Best matching dishes that are safe for this user")


class SearchResult(BaseModel):
    match_count: int = Field(description="Dishes that fit everything asked for")
    restaurants: list[RestaurantHit]
    no_match_reason: str | None = Field(None, description="Tell the user this when nothing matched")
    alternatives: list[RestaurantHit] = Field(
        default_factory=list,
        description="Safe but NOT what was asked for. Offer, never add unasked.",
    )
    notes: list[str] = Field(default_factory=list)


class Suggestion(DishView):
    restaurant_name: str


class Suggestions(BaseModel):
    meal: str = Field(description="What people usually eat at this time, such as breakfast")
    dishes: list[Suggestion]


class Menu(BaseModel):
    restaurant: RestaurantView
    dishes: list[MenuDish]


class CartLine(BaseModel):
    dish_id: str
    restaurant_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int
    spice_level: int


class Outlet(BaseModel):
    """One restaurant's part of a cart that has several."""

    restaurant_id: str
    restaurant_name: str
    total: int
    eta_minutes: int


class CartView(BaseModel):
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    items: list[CartLine] = Field(default_factory=list)
    total: int = 0
    eta_minutes: int | None = Field(None, description="Until the last restaurant delivers")
    outlets: list[Outlet] = Field(
        default_factory=list,
        description="Only for a cart shared with friends that has several restaurants. Each one "
        "becomes its own order.",
    )
    warnings: list[str] = Field(default_factory=list)


class OrderPreview(BaseModel):
    confirmation_id: str
    expires_in_seconds: int
    cart: CartView
    delivery_address: str
    needs_second_confirmation: bool = Field(
        description="True above the high-value limit or the user's budget: place_order will ask for a second yes"
    )
    next_step: str


class StatusEvent(BaseModel):
    status: Status
    at: float = Field(description="Unix time")


class PlacedOrder(BaseModel):
    order_id: str
    restaurant_name: str
    total: int
    eta_minutes: int


class OrderView(BaseModel):
    order_id: str
    status: Status
    restaurant_id: str
    restaurant_name: str
    items: list[CartLine]
    total: int
    delivery_address: str
    placed_at: float
    eta_minutes: int
    can_cancel: bool
    history: list[StatusEvent]
    also_placed: list[PlacedOrder] = Field(
        default_factory=list,
        description="Orders from other restaurants placed at the same time. Tell the user about each.",
    )


class UsualDish(BaseModel):
    dish_id: str
    name: str
    restaurant_name: str
    times_ordered: int
    can_order: bool


class OrderHistory(BaseModel):
    orders: list[OrderView]
    usual: list[UsualDish] = Field(description="Most ordered dishes, best first")


class GroupDish(BaseModel):
    dish_id: str
    name: str
    restaurant_name: str
    quantity: int
    line_total: int


class GroupMember(BaseModel):
    guest_id: str | None = Field(description="Empty for the host")
    name: str
    dishes: list[GroupDish] = Field(default_factory=list)
    total: int = 0


class GroupOrder(BaseModel):
    order_id: str
    restaurant_name: str
    status: Status
    total: int
    eta_minutes: int


class GroupView(BaseModel):
    code: str
    state: Literal["open", "ordered", "closed"]
    host: str
    members: list[GroupMember]
    total: int
    orders: list[GroupOrder] = Field(description="One per restaurant, once the host has ordered")


class HostGroup(BaseModel):
    group: GroupView | None
    cart: CartView


class GroupMenu(BaseModel):
    restaurants: list[RestaurantHit]
    hidden: int = Field(0, description="Dishes left out because they don't suit everyone")
    nothing_matched: bool = Field(False, description="These are the closest dishes instead")


class Profile(BaseModel):
    user_id: str
    name: str
    email: str | None
    city: str
    address: str
    diet: str
    allergens: list[str]
    budget: int | None
