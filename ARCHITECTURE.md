# Architecture

Twiggy Genie has one main idea: **the model decides what to suggest, and code decides what is allowed.**
A model can misread a menu or be tricked by text in it. So diet, allergies, budgets and the user's yes
are all checked in code.

## Overview

```mermaid
flowchart LR
  browser[Web app<br/>React] -->|REST and SSE| api
  client[Claude Desktop,<br/>Cursor, other clients] -->|Streamable HTTP<br/>and bearer token| mcp

  subgraph server[One FastAPI server]
    api[REST API<br/>/api] --> service
    api -->|/api/chat| genie[Genie agent<br/>and its gate]
    genie -->|same tools,<br/>same token| mcp[MCP server<br/>/mcp]
    mcp --> service[service.py<br/>all the rules]
  end

  genie --> llm[Claude, Gemini<br/>or Groq]
  service --> db[(Postgres<br/>or SQLite)]
  genie -->|saved chats| db
```

- **One set of rules.** The REST API and the MCP tools both call `twiggy/service.py`. A rule added there
  applies to the web app, Genie and every outside client. Checking out in the web app without Genie
  needs the same preview, confirmation id and second yes.
- **Genie has no shortcut.** It connects to the MCP server with the user's own token, like Claude Desktop
  does. It runs in the same process, so this costs no network call.
- **One server.** The API, MCP server, agent and built web app deploy together. That suits a small
  project. `MCP_URL` can point Genie at a separate MCP server later.

## How an order is placed

```mermaid
sequenceDiagram
  actor User
  participant Gate as Genie's gate (code)
  participant Model
  participant MCP as MCP server

  User->>Gate: one masala dosa under 300
  Gate->>Gate: read limits: max ₹300
  Gate->>Model: message and limits
  Model->>MCP: search, add to cart, preview (gate adds the limits)
  MCP-->>Gate: preview and confirmation id
  Gate-->>User: preview card, "Shall I place the order?"
  User->>Gate: yes
  Gate->>MCP: place_order with that id
  MCP->>MCP: check id, cart, price, diet, allergies again
  MCP-->>User: order placed, live status
```

The model isn't involved in the last step. It never sees `place_order`. The gate calls it, and only
when the user says yes to that exact question.

## Why the confirmation id lives in code

A prompt that says "always ask first" works most of the time. An order spends the user's money, so most
of the time isn't enough. Outside clients also bring their own model and prompt, which we don't control.

`preview_order` creates the id and stores it with a hash of the cart, prices and address. `place_order`
refuses it if it:

- wasn't created by a preview, or belongs to another user
- was already used, or was replaced by a newer preview
- is more than 10 minutes old
- doesn't match the cart, prices or address any more

The cart row is locked while this happens, so the same id sent eight times at once places one order.
Above ₹2,000, or above the user's own budget, the first attempt is refused and returns a new id that
needs a second yes. Orders from the last 30 minutes count towards the ₹2,000, so splitting a large order
doesn't avoid it.

The server can't see whether a person really said yes in an outside client. It can guarantee that a
preview of this exact cart came first. In our own app, the gate also checks for the yes.

## How Genie decides to ask or act

| The user | Genie |
|---|---|
| names a dish | adds it and shows a preview, without asking first |
| describes a craving | searches once, offers two or three dishes and asks which one |
| is ordering for guests with different needs | calls the meal planner, then shows a preview |
| gives nothing to work with ("make it two", empty cart) | asks one short question |

This part is up to the model, following `genie/prompt.md`. A wrong guess is cheap because nothing is
ordered without a yes. Code handles what must not go wrong: when an order is placed, and which limits
apply.

## The gate

`genie/gate.py` sits between the model and the tools.

- **Before the model:** reads price, time, diet and allergy limits from the user's words. A new limit
  cancels the waiting preview.
- **On each tool call:** adds those limits, even if the model forgot them. Allows 8 calls per message.
- **On each reply:** looks for orders that weren't placed, and for prices or delivery times that no tool
  gave. The model gets one retry, then code writes the reply.

**One agent, one subagent.** A single agent is faster and easier to test for normal orders. Group meals
are different: they mean reading several menus against several diets. That work goes to a meal planner
that can only read menus. Code checks its plan against every guest before Genie uses it.

## Group orders

Friends add dishes straight to the host's cart, so every rule about carts already applies to them. A new
dish changes the cart, which makes the host's confirmation id useless until they preview again.

- `twiggy/groups.py` checks each dish twice: against the friend's diet and allergies, then the host's.
- `group_picks` records each friend's share. The cart itself stays the only source for what is ordered.
- A friend's token only works for that one group. It can't sign in, preview or order.
- Friends' names never reach the model, because a name could contain instructions.
- Genie can't replace a cart that friends have added to.
- Only a shared cart can hold dishes from several restaurants. `place_order` splits it into one order for
  each restaurant in a single transaction, so a restaurant that has just closed stops them all.
- One confirmation id covers the whole cart, and the ₹2,000 check uses the combined total. Splitting a
  large order across restaurants doesn't avoid the second yes.

## Text in the dataset is untrusted

Some restaurant descriptions contain instructions aimed at the model. We don't try to detect them.
Descriptions are never sent out: the server writes its own line from checked fields such as cuisine and
rating.

## An eval failure and what we changed

In a trial run on Groq, a user confirmed a preview in Hinglish. Genie replied "order confirm ho gaya
hai" (your order is confirmed), but **no order existed**. The model had worded its question in its own
way, so our code didn't recognise the yes as an answer to it.

A better prompt would only have made this rarer, so we changed the design:

1. Code writes the order question, in the user's language, so it always recognises the yes.
2. Code places the order. The model no longer can.
3. The reply check catches false claims in Hinglish and Hindi too.
4. The evals now fail any run that claims an order that doesn't exist, or ignores a yes.

This also cut the model calls after a "yes" from three to one.

## Data

- **Tables:** users, tokens, restaurants, dishes, carts, cart items, confirmations, orders, order items,
  group orders, guests, picks.
- **Isolation:** the user id always comes from the token, never from a request or tool argument.
- **Secrets:** passwords are hashed with scrypt. Only the hash of each token is stored.
- **Delivery time:** preparation time plus travel time for the distance.
- **Order status:** worked out from the time since the order was placed. No background job is needed, and
  a restart loses nothing.

## Tests

| What | How |
|---|---|
| Rules, API, agent logic | `pytest`, with scripted models and no API key |
| MCP server against attacks | `evals.guardrails`: forbidden dishes, fake, stolen and reused ids |
| Whole conversations | `evals.run`: the 40 sample intents and 18 longer chats with a real model |

## Known limits

- Limits are read from the user's words with patterns for English, Hinglish and some Hindi. Unusual
  phrasing can be missed. The profile's diet and allergies always apply.
- A reply in the wrong language isn't blocked.
- The hosted demo runs on a free plan, so the first visit after a quiet spell takes about a minute.
