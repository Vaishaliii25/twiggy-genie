async def test_tools_and_happy_path(shopper):
    async with shopper(diet="veg", budget=500) as s:
        tools = {t.name: t for t in (await s.session.list_tools()).tools}
        assert {
            "search_restaurants", "get_menu", "add_to_cart", "view_cart",
            "preview_order", "place_order", "track_order", "cancel_order",
        } <= set(tools)  # fmt: skip
        assert all(t.inputSchema and t.outputSchema for t in tools.values())
        menu = await s.call("get_menu", restaurant_id="R001")
        assert len(menu["dishes"]) == 25
        await s.call("add_to_cart", dish_id="D0001", qty=1)
        preview = await s.call("preview_order")
        order = await s.call("place_order", confirmation_id=preview["confirmation_id"])
        assert order["status"] == "PLACED" and order["total"] == 343
        assert (await s.call("view_cart"))["items"] == []
        assert (await s.call("track_order"))["order_id"] == order["order_id"]
        assert (await s.call("cancel_order", order_id=order["order_id"]))["status"] == "CANCELLED"
