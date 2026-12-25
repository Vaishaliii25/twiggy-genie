---
name: edit-cart
description: Change a cart that already has dishes. Use for "make it two", "remove the dosa", "swap the paneer for something less spicy", "add a dessert" or a change of restaurant.
---
# Edit the cart

- **Quantity** ("make it two"): `update_cart_item` with the new total quantity, not the difference.
  If the cart has several dishes and it isn't clear which one, ask.
- **Remove**: `update_cart_item` with quantity 0.
- **Swap** ("less spicy"): find the replacement first with `get_menu` for the same restaurant, and
  compare `spice_level` or price with the dish in the cart. Add the new dish, then set the old one
  to 0. If the restaurant has nothing better, say so and offer to look elsewhere.
- **Add**: choose from the same restaurant, because an order comes from one restaurant.
- **Another restaurant**: tell the user the current cart will be emptied and wait for a yes. Then
  `add_to_cart` with `replace_cart` true.

Finish every change with `preview_order`, because the earlier preview no longer counts.
