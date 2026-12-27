import { Lines } from './Lines'
import type { Group, Plan, Preview } from './types'

interface Props {
  preview: Preview
  plan?: Plan
  group: Group | null
  busy?: boolean
  onYes: () => void
  onEdit: () => void
}

export function PreviewCard({ preview, plan, group, busy, onYes, onEdit }: Props) {
  const { cart } = preview
  const count = cart.outlets.length
  const guests = (dishId: string) =>
    plan?.dishes.find((d) => d.dish_id === dishId)?.guests ??
    group?.members
      .filter((m) => m.dishes.some((d) => d.dish_id === dishId))
      .map((m) => (m.guest_id ? m.name : 'you'))
      .join(', ')
  return (
    <article className="card preview">
      <header>
        <h3>{count > 1 ? `${count} orders, one for each restaurant` : cart.restaurant_name}</h3>
        <span>{cart.eta_minutes} min</span>
      </header>
      <Lines cart={cart}>
        {(item) => (
          <li key={item.dish_id}>
            <span className="dish">
              {item.quantity} × {item.name}
              {guests(item.dish_id) && <small>For {guests(item.dish_id)}</small>}
            </span>
            <span className="price">₹{item.line_total}</span>
          </li>
        )}
      </Lines>
      <p className="total">
        <span>Total, nothing to add</span> <b>₹{cart.total}</b>
      </p>
      <p className="muted">To {preview.delivery_address}</p>
      {preview.needs_second_confirmation && (
        <p className="warning">This is above your limit, so you’ll be asked once more.</p>
      )}
      <div className="actions">
        <button className="primary" disabled={busy} onClick={onYes}>
          {count > 1 ? `Place ${count} orders` : 'Place order'}
        </button>
        <button onClick={onEdit}>Change something</button>
      </div>
    </article>
  )
}
