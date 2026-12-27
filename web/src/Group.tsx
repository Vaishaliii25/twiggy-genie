import { useState } from 'react'
import type { Group } from './types'

interface Props {
  group: Group
  onStop: () => void
}

/** The host's side of a group order: the link, and who added what. */
export function GroupBox({ group, onStop }: Props) {
  const [copied, setCopied] = useState(false)
  const link = `${location.origin}/#group=${group.code}`
  const copy = async () => {
    await navigator.clipboard.writeText(link)
    setCopied(true)
    setTimeout(() => setCopied(false), 2000)
  }
  const share = () =>
    navigator
      .share({ title: 'Twiggy Genie', text: 'Add your food to our order', url: link })
      .catch(() => {})
  return (
    <div className="card group">
      <h3>Friends can add dishes</h3>
      <p className="muted">Send them this link. They can choose from any restaurant, and only you can place the order.</p>
      <input readOnly value={link} aria-label="Group link" onFocus={(e) => e.target.select()} />
      <div className="actions">
        <button onClick={copy}>{copied ? 'Copied' : 'Copy link'}</button>
        {'share' in navigator && <button onClick={share}>Share</button>}
        <button className="link" onClick={onStop}>
          Stop sharing
        </button>
      </div>
      <Members group={group} me={null} />
    </div>
  )
}

/** `me` is the guest id of whoever is looking, or null for the host. */
export function Members({ group, me }: { group: Group; me: string | null }) {
  const places = new Set(group.members.flatMap((m) => m.dishes.map((d) => d.restaurant_name)))
  const from = (place: string) => (places.size > 1 ? ` (${place})` : '')
  return (
    <ul className="members">
      {group.members.map((m) => (
        <li key={m.guest_id ?? 'host'}>
          <span className="dish">
            <b>{m.guest_id === me ? 'You' : m.name}</b>
            <small>
              {m.dishes.map((d) => `${d.quantity} × ${d.name}${from(d.restaurant_name)}`).join(', ') || 'Nothing yet'}
            </small>
          </span>
          <span className="price">₹{m.total}</span>
        </li>
      ))}
    </ul>
  )
}
