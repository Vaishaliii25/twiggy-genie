import { useState } from 'react'
import { GroupBox } from './Group'
import { Lines } from './Lines'
import { OrderCard } from './OrderCard'
import type { Cart, Group, Order } from './types'

interface Props {
  open: boolean
  cart: Cart | null
  group: Group | null
  orders: Order[]
  busy: boolean
  onChange: (dishId: string, quantity: number) => Promise<void>
  onCancel: (id: string) => Promise<void>
  onCheckout: () => void
  onShare: (open: boolean) => Promise<void>
}

export function Panel(props: Props) {
  const { open, cart, group, orders, busy, onChange, onCancel, onCheckout, onShare } = props
  const [error, setError] = useState('')
  const change = (dishId: string, quantity: number) => {
    setError('')
    onChange(dishId, quantity).catch((e: Error) => setError(e.message))
  }
  const share = (open: boolean) => {
    setError('')
    onShare(open).catch((e: Error) => setError(e.message))
  }
  const past = (o: Order) => o.status === 'DELIVERED' || o.status === 'CANCELLED'
  const active = orders.filter((o) => !past(o))
  const done = orders.filter(past)
  return (
    <aside className={open ? 'panel open' : 'panel'} aria-label="Cart and orders">
      {active.map((order) => (
        <OrderCard key={order.order_id} order={order} onCancel={onCancel} />
      ))}
      <section>
        <h2>Cart</h2>
        {cart?.items.length ? (
          <>
            {!cart.outlets.length && (
              <p className="muted">
                {cart.restaurant_name}, about {cart.eta_minutes} min
              </p>
            )}
            <Lines cart={cart}>
              {(item) => (
                <li key={item.dish_id}>
                  <span className="dish">
                    {item.name}
                    <Spice level={item.spice_level} />
                  </span>
                  <Quantity
                    name={item.name}
                    value={item.quantity}
                    busy={busy}
                    onChange={(quantity) => change(item.dish_id, quantity)}
                  />
                  <span className="price">₹{item.line_total}</span>
                </li>
              )}
            </Lines>
            {cart.warnings.map((warning) => (
              <p key={warning} className="warning">
                {warning}
              </p>
            ))}
            <p className="total">
              <span>Total</span> <b>₹{cart.total}</b>
            </p>
            <button className="primary wide" disabled={busy} onClick={onCheckout}>
              Review order
            </button>
          </>
        ) : (
          <p className="muted">Nothing here yet. Tell Genie what you’re craving.</p>
        )}
        {!group && (
          <button className="wide" onClick={() => share(true)}>
            Order with friends
          </button>
        )}
        {group && <GroupBox group={group} onStop={() => share(false)} />}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </section>
      {done.length > 0 && (
        <section>
          <h2>Past orders</h2>
          <ul className="past">
            {done.slice(0, 5).map((o) => (
              <li key={o.order_id}>
                <span>{o.items.map((i) => `${i.quantity} × ${i.name}`).join(', ')}</span>
                <small>
                  {o.restaurant_name}, ₹{o.total}
                  {o.status === 'CANCELLED' && ', cancelled'}
                </small>
              </li>
            ))}
          </ul>
        </section>
      )}
    </aside>
  )
}

interface QuantityProps {
  name: string
  value: number
  busy: boolean
  onChange: (quantity: number) => void
}

export function Quantity({ name, value, busy, onChange }: QuantityProps) {
  return (
    <span className="quantity">
      <button
        aria-label={`One less ${name}`}
        disabled={busy || value <= 0}
        onClick={() => onChange(value - 1)}
      >
        −
      </button>
      {value}
      <button
        aria-label={`One more ${name}`}
        disabled={busy || value >= 20}
        onClick={() => onChange(value + 1)}
      >
        +
      </button>
    </span>
  )
}

export function Spice({ level }: { level: number }) {
  if (!level) return null
  return (
    <span className="spice" role="img" aria-label={`Spice level ${level} of 5`}>
      {[1, 2, 3, 4, 5].map((n) => (
        <i key={n} className={n <= level ? 'on' : ''} />
      ))}
    </span>
  )
}
