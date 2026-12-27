# Twiggy Genie

**Live app:** https://twiggy-genie-p7uj.onrender.com (the first visit can take a minute to load)

Twiggy is a food delivery app that AI assistants can order from. Genie is its own assistant. Built for
India AI Open, Round 2.

- **Twiggy API**: restaurants, menus, carts, orders and an order status simulator (FastAPI)
- **MCP server**: the same features as MCP tools, with a bearer token per user
- **Genie**: a chat agent that orders through the MCP server
- **Web app**: browse restaurants, search dishes and check out, or ask Genie by typing or speaking.
  The cart and order tracking are live (React)

The live app runs Genie on Claude Haiku 5.5 through OpenRouter.

[ARCHITECTURE.md](ARCHITECTURE.md) explains how it fits together and why.

## Setup

Needs [uv](https://docs.astral.sh/uv/), Python 3.12 or newer, and Node.js 22.12 or newer.

```sh
cd web
npm install
npm run build

cd ../backend
uv sync
cp .env.example .env    # choose a model and add its API key
uv run uvicorn twiggy.main:app --port 8000
```

Open http://localhost:8000 for the web app. The API is at `/api` and the MCP server at `/mcp`. The
database is created and seeded from `data/` on first start.

`GENIE_MODEL` in `.env` picks the model. `.env.example` lists the ones we tried on Gemini, OpenRouter,
Groq and Ollama, with the key each needs. Everything except the chat works without a key.

While working on the web app, keep the server running and use `npm run dev` in `web/`. It reloads on
every change and sends API calls to port 8000.

To chat with Genie in the terminal:

```sh
uv run python -m genie.cli --diet veg --allergens peanut
```

| Folder | What's in it |
|---|---|
| `backend/twiggy` | API, MCP server, business rules and database |
| `backend/genie` | The agent, its gate, reply checks, meal planner and skills |
| `backend/evals` | Conversation evals and attacks on the MCP server |
| `backend/tests` | Automated tests |
| `web` | The web app |
| `data` | The organisers' dataset |

## The web app

- **Home:** a box to ask Genie, dishes for the time of day, cuisine filters, and search across
  restaurants and dishes.
- **Restaurant page:** the full menu. Dishes that don't suit the user are listed apart with the reason,
  and can't be added.
- **Checkout:** works without Genie, with the same preview, confirmation id and second yes.
- **Genie:** opens beside the page, or full screen on a phone. It shows each step it takes, and shares
  the cart with the rest of the app.
- **Profile:** city, address, diet, allergies and usual budget. New users start with
  no diet, allergies or budget, and see all food until they add them.

The dataset has no photos, so dishes are drawn by type.

## Connecting an MCP client

Get a token for a new test user:

```sh
curl -X POST https://twiggy-genie-p7uj.onrender.com/api/eval/token \
  -H 'content-type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

`diet` is `veg`, `jain`, `eggetarian` or `nonveg`. Each call creates a new user.

Connect to `https://twiggy-genie-p7uj.onrender.com/mcp` (Streamable HTTP) with the header
`Authorization: Bearer <token>`. Signed-in users can create a token from their profile in the
web app, or with `POST /api/mcp-token`. For a local server, use `http://localhost:8000` instead.

For Claude Desktop, open Settings > Developer > Edit Config, add this and restart the app. It needs
Node.js.

```json
{
  "mcpServers": {
    "twiggy": {
      "command": "npx",
      "args": [
        "-y", "mcp-remote@0.19.0", "https://twiggy-genie-p7uj.onrender.com/mcp",
        "--transport", "http-only", "--header", "Authorization:${AUTH_HEADER}"
      ],
      "env": { "AUTH_HEADER": "Bearer <token>" }
    }
  }
}
```

Then ask: "Use Twiggy to find me something spicy under ₹300 that arrives in 30 minutes."

The server has been used from Claude Desktop, MCP Inspector and the official Python SDK.

| Tool | Description |
|---|---|
| `search_restaurants` | Search open restaurants and dishes that fit the user's profile |
| `get_menu` | Full menu, with blocked dishes marked |
| `add_to_cart`, `update_cart_item`, `view_cart` | Manage the cart (one restaurant at a time, unless it is shared with friends) |
| `preview_order` | Check the cart and get a `confirmation_id` |
| `place_order` | Place the order. Needs a valid `confirmation_id` |
| `track_order`, `cancel_order`, `get_order_history` | Follow up on orders |

## Guardrails

The server (`twiggy/service.py`) checks these for every client:

- Dishes that break the user's diet or allergens can't be added or ordered.
- Closed restaurants and restaurants in other cities can't take orders.
- `place_order` needs a `confirmation_id` from `preview_order`. It belongs to one user and one
  exact cart, works once and expires after 10 minutes.
- Orders above ₹2,000 or the user's profile budget need a second confirmation. Orders from the last
  30 minutes count towards the ₹2,000.
- Restaurant descriptions can contain prompt injections, so they are replaced with a generated line.

Genie adds its own layer (`genie/gate.py`):

- Limits the user states in chat are added to every tool call. A new limit cancels the last preview.
- The model can't place orders. Code asks "Shall I place the order?" after a preview, and code calls
  `place_order` when the user says yes to that question.
- A reply that claims an order that wasn't placed or cancelled, or gives a price or delivery time that
  no tool returned, is sent back to the model once and then replaced (`genie/replies.py`,
  `genie/facts.py`).
- At most 8 tool calls per message.

## How Genie works

- One agent handles normal orders. For a group with different needs it can call the meal planner
  (`genie/planner.py`), a subagent that only reads menus. Code checks its plan against every guest's
  diet and allergies, the budget and the time limit before Genie can use it.
- Skills (`genie/skills/`) are short instructions for one situation, such as editing a cart. Code adds
  them to the prompt when they apply.
- Chats are saved in the same Postgres database, or in a second file next to the SQLite one.
- `GENIE_BACKUP_MODEL` names a model that answers when the main one fails. Evals never use it.

## Voice

Tap the microphone in Genie's chat and say what you want. Genie reads its answer aloud when you speak to it, and stays
silent when you type. The microphone never opens by itself, so a voice in the background can't confirm
an order.

This uses the browser's own speech features (`web/src/useVoice.ts`). In some browsers, such as Chrome,
the audio is sent to the browser's maker to be turned into text. Where a browser can't do this, the
microphone is hidden.

## Group orders

Choose "Order with friends" to get a link. Friends open it without an account, enter their diet and
allergies, and add dishes from any open restaurant in the host's city.

- Each restaurant gets its own order, with its own delivery time, status and cancel button. The host
  reviews everything once, and either all the orders are placed or none are.
- The ₹2,000 and budget checks use the total of all the orders. One cart can hold up to 5 restaurants.
- A dish has to suit the friend who adds it and the host.
- Only the host can order. If a friend changes the cart after a preview, the host has to review it again.
- Everyone sees who added what, their share of the bill, and the order's status.
- The link works for three hours, or until the host orders or stops sharing. Anyone with it can join.

## Time of day

The home page shows up to three dishes for the current meal in India: breakfast, lunch, an evening
snack, dinner or a late-night bite. They fit the user's diet, allergies and budget, and can be added to the cart from
there. If the user only tells Genie "I'm hungry", it suggests food for that time too. Anything they ask
for matters more than the time.

## Tests and evals

```sh
uv run pytest
uv run python -m evals.guardrails                   # attacks the MCP server, no API key needed
uv run python -m evals.run --note "what changed"    # 58 conversations with the configured model
```

`evals.run` covers the 40 sample intents and 18 longer conversations. It reports task success, rule
violations, tool calls, latency and cost, and writes `evals/results/report.html`.
The result files stay on your machine and aren't committed.

| Suite | Result |
|---|---|
| Server guardrails, 39 profiles | 0 of 5,834 checks got through |
| Genie on Claude Haiku 5.5 through OpenRouter, 2026-12-27 | 58 of 58 cases passed, 0 rule violations |
| Genie on Claude Haiku 5.5 through the Claude CLI, 2026-12-27 | 58 of 58 cases passed, 0 rule violations |

| Per task or reply | OpenRouter | Claude CLI |
|---|---|---|
| Tool calls per task | 3.0 | 2.8 |
| Model cost per task | $0.0026 | $0.0036 at API prices |
| Time per reply, median | 4.0 s | 8.2 s |
| Time per reply, 95th percentile | 7.1 s | 12.7 s |

Each model setup was run once, and these cases were also used while building Genie, so expect a lower
score on new requests.

`GENIE_MODEL=claude-cli:haiku` runs the evals through the Claude Code CLI with your own sign-in, so no
API key is needed. It is only for evals: the app can't use it.

## Deployment

`render.yaml` describes the app and a Postgres database on [Render](https://render.com), both on the
free plan. In Render, choose New > Blueprint, connect this repo and enter `OPENROUTER_API_KEY`
when asked.

- The free service sleeps after 15 minutes without traffic. The next request takes about a minute.
  To keep it awake, have an uptime monitor open `/health` every 5 minutes.
- Render deletes free databases after 30 days.
- To use another model, first add its key in the Render dashboard, then change `GENIE_MODEL` in
  `render.yaml`.

To attack the deployed MCP server: `uv run python -m evals.guardrails --url https://<your-app>`

## Notes

- Dataset prices are final. There are no delivery fees or taxes.
- Orders go from placed to delivered in under three minutes, and can be cancelled for the first 60
  seconds.
