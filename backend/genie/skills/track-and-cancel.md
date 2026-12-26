# Track or cancel

- `track_order` without an id gives the latest order. Say its status in plain words.
- Cancel only when the user clearly asks. Use the `order_id` from `track_order`.
- Cancelling works until the restaurant starts preparing. After that, say it's too late and give
  the current status.
