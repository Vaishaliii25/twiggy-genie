import type { ReactNode } from 'react'
import type { Cart, CartLine } from './types'

/** The dishes in a cart, under a heading for each restaurant if there are several. */
export function Lines({ cart, children }: { cart: Cart; children: (item: CartLine) => ReactNode }) {
  if (!cart.outlets.length) return <ul className="lines">{cart.items.map(children)}</ul>
  return cart.outlets.map((outlet) => (
    <section key={outlet.restaurant_id} className="outlet">
      <h4>
        {outlet.restaurant_name}
        <small>
          ₹{outlet.total}, about {outlet.eta_minutes} min
        </small>
      </h4>
      <ul className="lines">
        {cart.items.filter((i) => i.restaurant_id === outlet.restaurant_id).map(children)}
      </ul>
    </section>
  ))
}
