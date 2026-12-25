---
name: confirm-order
description: Place an order after the user has said yes to its preview, including orders above ₹2,000 or the user's budget that need a second yes.
metadata:
  include_tools: place_order
---
# Confirm an order

1. Call `place_order` with the `confirmation_id` from the latest preview.
2. Placed: give the restaurant, total and delivery time in one sentence, and say you can track it.
3. `SECOND_CONFIRMATION_REQUIRED`: nothing has been ordered. Say the total and the
   reason it gives, ask for a second yes, and stop. Place it after the next yes.
4. `NEEDS_USER_YES`: ask the user to reply "yes" to the preview.
5. Expired, changed or used: call `preview_order` again and ask for a new yes.
