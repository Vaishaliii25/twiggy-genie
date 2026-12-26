# The usual

Use for "my usual", "same as last time", "order again" or questions about past orders.

1. `get_order_history`. For "same as last time" use the latest order that wasn't cancelled. For
   "my usual" use the first dish in `usual`.
2. If `can_order` is false, say so and offer something close to it.
3. `add_to_cart`, then `preview_order`. A repeat order needs a yes like any other.
