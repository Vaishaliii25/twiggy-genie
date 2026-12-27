import type { ReactNode } from 'react'
import { FoodArt } from './FoodArt'
import { Quantity, Spice } from './Panel'
import type { Cart, Dish } from './types'

/** Adding a dish and changing how many are in the cart. */
export interface Basket {
  cart: Cart | null
  busy: boolean
  add: (dish: Dish) => void
  change: (dishId: string, quantity: number) => void
}

/** The mark every Indian menu uses: green for veg, brown for the rest. */
export function VegMark({ type }: { type: Dish['veg_type'] }) {
  const label = { veg: 'Veg', egg: 'Contains egg', nonveg: 'Non-veg' }[type]
  return <i className={`veg-mark ${type}`} role="img" aria-label={label} title={label} />
}

export function AddButton({ dish, basket }: { dish: Dish; basket: Basket }) {
  const quantity = basket.cart?.items.find((i) => i.dish_id === dish.dish_id)?.quantity
  if (quantity)
    return (
      <Quantity
        name={dish.name}
        value={quantity}
        busy={basket.busy}
        onChange={(next) => basket.change(dish.dish_id, next)}
      />
    )
  return (
    <button className="add" disabled={basket.busy} aria-label={`Add ${dish.name}`} onClick={() => basket.add(dish)}>
      Add
    </button>
  )
}

export function DishRow({ dish, children }: { dish: Dish; children?: ReactNode }) {
  return (
    <li>
      <FoodArt name={dish.name} />
      <span className="dish">
        <span>
          <VegMark type={dish.veg_type} /> <b>{dish.name}</b>
        </span>
        <small>
          ₹{dish.price}, about {dish.eta_minutes} min, rated {dish.rating}
        </small>
        <Spice level={dish.spice_level} />
      </span>
      {children}
    </li>
  )
}
