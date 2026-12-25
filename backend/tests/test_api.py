import uuid

import pytest

from twiggy.catalog import Diner, Filters, catalog


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.parametrize("headers", [{}, bearer("nope")])
async def test_mcp_and_api_need_a_token(http, headers):
    call = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    accept = {"Accept": "application/json, text/event-stream"}
    assert (await http.post("/mcp", json=call, headers=headers | accept)).status_code == 401
    assert (await http.get("/api/me", headers=headers)).status_code == 401


async def test_account_flow(http):
    unique = uuid.uuid4().hex
    body = {
        "email": f"Asha{unique}@example.com",
        "password": "correct horse",
        "diet": "jain",
        "city": "pune",
    }
    assert (await http.post("/api/auth/signup", json=body)).status_code == 201
    assert (await http.post("/api/auth/signup", json=body)).status_code == 409
    login = {"email": f"asha{unique}@example.com", "password": "wrong horse"}
    assert (await http.post("/api/auth/login", json=login)).status_code == 401
    login["password"] = body["password"]
    token = (await http.post("/api/auth/login", json=login)).json()["token"]
    me = (await http.patch("/api/me", json={"budget": 400}, headers=bearer(token))).json()
    assert (me["city"], me["diet"], me["budget"]) == ("Pune", "jain", 400)
    assert (await http.post("/api/auth/logout", headers=bearer(token))).status_code == 204
    assert (await http.get("/api/me", headers=bearer(token))).status_code == 401


async def test_eval_token_contract(http):
    body = {"diet": "jain", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    tokens = [(await http.post("/api/eval/token", json=body)).json()["token"] for _ in range(2)]
    ids = [(await http.get("/api/me", headers=bearer(t))).json()["user_id"] for t in tokens]
    assert ids[0] != ids[1]
    assert (await http.post("/api/eval/token", json=body | {"diet": "x"})).status_code == 422
    assert (await http.post("/api/eval/token", json=body | {"city": "Paris"})).status_code < 500


def diner(city="Bengaluru", diets=("nonveg",), avoid=()):
    r = next(r for r in catalog.restaurants.values() if r.city == city)
    return Diner(city, r.lat, r.lng, diets, avoid)


async def test_search_meaning_and_filters(server):
    result = catalog.search(Filters("something light", max_price=300, max_eta_minutes=60), diner())
    assert result.match_count
    for r in result.restaurants:
        assert r.is_open
        assert all(d.price <= 300 and d.eta_minutes <= 60 for d in r.dishes)
    spicy = catalog.search(Filters("teekha khana"), diner())
    assert all(d.spice_level >= 4 for r in spicy.restaurants for d in r.dishes)


async def test_search_is_honest_when_nothing_matches(server):
    result = catalog.search(Filters("paneer biryani"), diner("Pune"))
    assert result.match_count == 0 and result.no_match_reason and result.alternatives
    pizza = catalog.search(Filters("pizza"), diner())
    assert pizza.match_count == 0 and "pizza" in pizza.no_match_reason
    ghost = catalog.search(Filters(restaurant_name="Spice House 7"), diner())
    assert "no restaurant called" in ghost.no_match_reason


async def test_search_cache_never_crosses_constraints(server):
    f = Filters("chinese")
    catalog.search(f, diner())
    before = catalog.hits
    catalog.search(f, diner())
    assert catalog.hits == before + 1
    safe = catalog.search(f, diner(avoid=("peanut",)))
    everything = [d for r in safe.restaurants + safe.alternatives for d in r.dishes]
    assert everything and all("peanut" not in d.allergens for d in everything)
