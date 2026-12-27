import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from 'react'
import { Logo } from './Logo'
import { OrderCard } from './OrderCard'
import { Text } from './Text'
import { ToolTrace } from './ToolTrace'
import type { Message, Order, Plan, Preview, Profile } from './types'
import type { useChat } from './useChat'

const STARTERS = [
  'Spicy, under ₹300, in 30 minutes',
  'A filling lunch that isn’t spicy',
  'Kuch meetha khilao',
  'Dinner for 6, two are Jain, under ₹3000',
]

interface Props {
  chat: ReturnType<typeof useChat>
  profile: Profile
  orders: Order[]
  onCancel: (id: string) => Promise<void>
}

export function Chat({ chat, profile, orders, onCancel }: Props) {
  const { messages, busy, loading, say } = chat
  const [draft, setDraft] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const log = useRef<HTMLDivElement>(null)
  // Follow new text only while the user is already at the bottom.
  const pinned = useRef(true)

  useEffect(() => {
    if (pinned.current) log.current?.scrollTo({ top: log.current.scrollHeight })
  }, [messages, orders])

  const send = (text: string) => {
    if (!text.trim() || busy || loading) return
    pinned.current = true
    say(text.trim())
    setDraft('')
  }
  const submit = (event: FormEvent) => {
    event.preventDefault()
    send(draft)
  }
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      send(draft)
    }
  }

  return (
    <main className="chat">
      <div
        className="log"
        ref={log}
        aria-live="polite"
        aria-busy={busy}
        onScroll={({ currentTarget: el }) => {
          pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60
        }}
      >
        {!messages.length && !loading && (
          <div className="welcome">
            <h2>{profile.name ? `Hungry, ${profile.name}?` : 'What are you hungry for?'}</h2>
            <p>Don’t search for it. Just describe it, and Genie will find it.</p>
            <p className="muted">{describe(profile)}</p>
            <div className="starters">
              {STARTERS.map((text) => (
                <button key={text} onClick={() => send(text)}>
                  {text}
                </button>
              ))}
            </div>
          </div>
        )}
        {messages.map((message, i) => (
          <Bubble
            key={message.id}
            message={message}
            working={busy && i === messages.length - 1}
            order={orders.find((o) => o.order_id === message.orderId)}
            onYes={() => send('yes')}
            onEdit={() => input.current?.focus()}
            onCancel={onCancel}
          />
        ))}
      </div>
      <form className="composer" onSubmit={submit}>
        <textarea
          ref={input}
          rows={1}
          maxLength={2000}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder="Describe what you’re craving"
          aria-label="Message Genie"
        />
        <button className="primary" disabled={busy || loading || !draft.trim()}>
          Send
        </button>
      </form>
    </main>
  )
}

interface BubbleProps {
  message: Message
  working: boolean
  order?: Order
  onYes: () => void
  onEdit: () => void
  onCancel: (id: string) => Promise<void>
}

function Bubble({ message, working, order, onYes, onEdit, onCancel }: BubbleProps) {
  if (message.role === 'user') return <p className="bubble mine">{message.text}</p>
  return (
    <div className="reply">
      <ToolTrace tools={message.tools} />
      {message.text ? (
        <div className={message.failed ? 'bubble failed' : 'bubble'}>
          <Text>{message.text}</Text>
        </div>
      ) : (
        working && (
          <p className="thinking">
            <Logo />
            Genie is on it…
          </p>
        )
      )}
      {message.preview && !working && (
        <PreviewCard preview={message.preview} plan={message.plan} onYes={onYes} onEdit={onEdit} />
      )}
      {order && <OrderCard order={order} onCancel={onCancel} />}
    </div>
  )
}

interface PreviewProps {
  preview: Preview
  plan?: Plan
  onYes: () => void
  onEdit: () => void
}

function PreviewCard({ preview, plan, onYes, onEdit }: PreviewProps) {
  const { cart } = preview
  const guests = (dishId: string) => plan?.dishes.find((d) => d.dish_id === dishId)?.guests
  return (
    <article className="card preview">
      <header>
        <h3>{cart.restaurant_name}</h3>
        <span>{cart.eta_minutes} min</span>
      </header>
      <ul className="lines">
        {cart.items.map((item) => (
          <li key={item.dish_id}>
            <span className="dish">
              {item.quantity} × {item.name}
              {guests(item.dish_id) && <small>For {guests(item.dish_id)}</small>}
            </span>
            <span className="price">₹{item.line_total}</span>
          </li>
        ))}
      </ul>
      <p className="total">
        <span>Total, nothing to add</span> <b>₹{cart.total}</b>
      </p>
      <p className="muted">To {preview.delivery_address}</p>
      {preview.needs_second_confirmation && (
        <p className="warning">This is above your limit, so Genie will ask once more.</p>
      )}
      <div className="actions">
        <button className="primary" onClick={onYes}>
          Place order
        </button>
        <button onClick={onEdit}>Change something</button>
      </div>
    </article>
  )
}

function describe({ diet, allergens, city, budget }: Profile) {
  const food = { veg: 'vegetarian', jain: 'Jain', eggetarian: 'eggetarian', nonveg: 'all' }[diet]
  const avoid = allergens.length ? `, without ${allergens.join(', ').replaceAll('_', ' ')}` : ''
  const limit = budget ? `, around ₹${budget}` : ''
  return `Showing ${food} food in ${city}${avoid}${limit}.`
}
