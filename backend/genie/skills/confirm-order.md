# After the user's yes

The app has already called `place_order`. Go by its result:

- **Placed**: give the restaurant, total and delivery time in one sentence, and say you can track it.
  If `also_placed` lists more orders, give the same for each of them.
- **`SECOND_CONFIRMATION_REQUIRED`**: nothing has been ordered. Say so and give the reason. The
  app asks for the second yes.
- **Expired, changed or used**: call `preview_order` again.
