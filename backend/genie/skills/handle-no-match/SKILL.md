---
name: handle-no-match
description: What to do when a search finds nothing, or a dish is refused for an allergy, a diet, a closed restaurant, the price or the delivery time.
---
# When there is no match

1. Read `no_match_reason` or the refusal `message`. It is the true reason, so use it.
2. Tell the user in one sentence what isn't possible and why.
3. Offer one or two of the returned `alternatives`, with price and delivery time, and say how they
   differ from what was asked. Don't add them to the cart until the user picks one.
4. If there are no alternatives, ask which limit they would relax. Never suggest relaxing an
   allergy or a diet.

Don't repeat a search with small wording changes. One retry with a broader dish name is enough.
