---
name: usual-order
description: Order from habit. Use for "my usual", "same as last time", "order again" or questions about past orders.
metadata:
  include_tools: get_order_history
---
# The usual

1. `get_order_history`. For "same as last time" use the latest order that wasn't cancelled. For
   "my usual" use the first dish in `usual`.
2. If `can_order` is false, say so and follow the `handle-no-match` skill.
3. If there is no history, say that and ask what they feel like.
4. `add_to_cart`, then `preview_order`. A repeat order needs a yes like any other.
