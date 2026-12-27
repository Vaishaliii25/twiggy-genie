import { useState } from 'react'
import type { Order, Status } from './types'

const STEPS: [Status, string][] = [
  ['PLACED', 'Placed'],
  ['ACCEPTED', 'Accepted'],
  ['PREPARING', 'Preparing'],
  ['OUT_FOR_DELIVERY', 'On the way'],
  ['DELIVERED', 'Delivered'],
]

export function OrderCard({ order, onCancel }: { order: Order; onCancel: (id: string) => Promise<void> }) {
  const [error, setError] = useState('')
  const reached = STEPS.findIndex(([status]) => status === order.status)
  const cancelled = order.status === 'CANCELLED'
  return (
    <article className="card order">
      <header>
        <h3>{order.restaurant_name}</h3>
        <b>₹{order.total}</b>
      </header>
      <p>{order.items.map((i) => `${i.quantity} × ${i.name}`).join(', ')}</p>
      {cancelled ? (
        <p className="error">Cancelled</p>
      ) : (
        <ol className="steps" aria-label="Order status">
          {STEPS.map(([status, label], i) => (
            <li
              key={status}
              className={i <= reached ? 'reached' : ''}
              aria-current={i === reached ? 'step' : undefined}
            >
              {label}
            </li>
          ))}
        </ol>
      )}
      {order.can_cancel && (
        <button
          className="link"
          onClick={() => onCancel(order.order_id).catch((e: Error) => setError(e.message))}
        >
          Cancel order
        </button>
      )}
      {error && <p className="error">{error}</p>}
    </article>
  )
}
