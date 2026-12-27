import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { Lines } from './Lines'
import { Logo } from './Logo'
import { OrderCard } from './OrderCard'
import { Text } from './Text'
import { ToolTrace } from './ToolTrace'
import { noPreferences } from './ProfileFields'
import type { Group, Message, Order, Plan, Preview, Profile } from './types'
import type { useChat } from './useChat'
import { useVoice } from './useVoice'

const STARTERS = [
  'Spicy, under ₹300, in 30 minutes',
  'A filling lunch that isn’t spicy',
  'Kuch meetha khilao',
  'Dinner for 6, two are Jain, under ₹3000',
]

interface Suggestions {
  meal: string
  dishes: { dish_id: string; name: string; restaurant_name: string; price: number; eta_minutes: number }[]
}

interface Props {
  chat: ReturnType<typeof useChat>
  profile: Profile
  orders: Order[]
  group: Group | null
  onCancel: (id: string) => Promise<void>
  onPreferences: () => void
}

export function Chat({ chat, profile, orders, group, onCancel, onPreferences }: Props) {
  const { messages, busy, loading, say } = chat
  const [draft, setDraft] = useState('')
  const input = useRef<HTMLTextAreaElement>(null)
  const log = useRef<HTMLDivElement>(null)
  // Follow new text only while the user is already at the bottom.
  const pinned = useRef(true)
  const voice = useVoice()
  // Genie answers aloud only when it was spoken to.
  const [spokenTo, setSpokenTo] = useState(false)

  useEffect(() => {
    if (messages.length && pinned.current) log.current?.scrollTo({ top: log.current.scrollHeight })
  }, [messages, orders])

  const { speak, quiet } = voice
  const latest = messages.at(-1)
  useEffect(() => {
    if (busy || !spokenTo || latest?.role !== 'genie') return
    setSpokenTo(false)
    speak(latest.text)
  }, [busy, spokenTo, latest, speak])

  useEffect(() => {
    if (!messages.length) quiet()
  }, [messages.length, quiet])

  const send = (text: string, aloud = false) => {
    if (!text.trim() || busy || loading) return
    pinned.current = true
    quiet()
    setSpokenTo(aloud)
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
            {noPreferences(profile) ? (
              <section className="card preferences">
                <p>
                  <b>Add your default preferences.</b> Genie is showing all food for now. Tell it your diet,
                  allergies and budget, and it will only suggest what suits you.
                </p>
                <button onClick={onPreferences}>Add preferences</button>
              </section>
            ) : (
              <p className="muted">{describe(profile)}</p>
            )}
            <ForNow profile={profile} onPick={send} />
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
            group={group}
            orders={orders.filter((o) => message.orderIds?.includes(o.order_id))}
            onYes={() => send('yes')}
            onEdit={() => input.current?.focus()}
            onCancel={onCancel}
          />
        ))}
      </div>
      {(voice.speaking || voice.problem) && (
        <div className="voice-note" role="status">
          {voice.speaking ? (
            <button className="link" onClick={quiet}>
              Stop reading aloud
            </button>
          ) : (
            voice.problem
          )}
        </div>
      )}
      <form className="composer" onSubmit={submit}>
        <textarea
          ref={input}
          rows={1}
          maxLength={2000}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          readOnly={voice.listening}
          placeholder={voice.listening ? 'Listening…' : 'Describe what you’re craving'}
          aria-label="Message Genie"
        />
        {voice.supported && (voice.listening || !draft) ? (
          <button
            type="button"
            className={voice.listening ? 'primary mic listening' : 'primary mic'}
            disabled={busy || loading}
            aria-label={voice.listening ? 'Stop listening' : 'Speak to Genie'}
            title={voice.listening ? 'Stop listening' : 'Speak to Genie'}
            onClick={() =>
              voice.listening ? voice.stop() : voice.listen(setDraft, (text) => send(text, true))
            }
          >
            <Microphone />
          </button>
        ) : (
          <button className="primary" disabled={busy || loading || !draft.trim()}>
            Send
          </button>
        )}
      </form>
    </main>
  )
}

/** Dishes for this time of day. They already fit the profile, so a tap goes straight to a preview. */
function ForNow({ profile, onPick }: { profile: Profile; onPick: (text: string) => void }) {
  const [now, setNow] = useState<Suggestions | null>(null)
  useEffect(() => {
    let stale = false
    api<Suggestions>('GET', '/suggestions')
      .then((found) => !stale && setNow(found))
      .catch(() => !stale && setNow(null))
    return () => {
      stale = true
    }
  }, [profile])
  if (!now?.dishes.length) return null
  return (
    <section className="for-now" aria-label="Suggestions for now">
      <h3>Time for {now.meal}</h3>
      <div>
        {now.dishes.map((d) => (
          <button key={d.dish_id} onClick={() => onPick(`One ${d.name} from ${d.restaurant_name}`)}>
            <b>{d.name}</b>
            <span>{d.restaurant_name}</span>
            <small>
              ₹{d.price}, about {d.eta_minutes} min
            </small>
          </button>
        ))}
      </div>
    </section>
  )
}

function Microphone() {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      <rect x="9" y="2.5" width="6" height="11.5" rx="3" fill="currentColor" />
      <path
        d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      />
    </svg>
  )
}

interface BubbleProps {
  message: Message
  working: boolean
  group: Group | null
  orders: Order[]
  onYes: () => void
  onEdit: () => void
  onCancel: (id: string) => Promise<void>
}

function Bubble({ message, working, group, orders, onYes, onEdit, onCancel }: BubbleProps) {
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
        <PreviewCard
          preview={message.preview}
          plan={message.plan}
          group={group}
          onYes={onYes}
          onEdit={onEdit}
        />
      )}
      {orders.map((order) => (
        <OrderCard key={order.order_id} order={order} onCancel={onCancel} />
      ))}
    </div>
  )
}

interface PreviewProps {
  preview: Preview
  plan?: Plan
  group: Group | null
  onYes: () => void
  onEdit: () => void
}

function PreviewCard({ preview, plan, group, onYes, onEdit }: PreviewProps) {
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
        <p className="warning">This is above your limit, so Genie will ask once more.</p>
      )}
      <div className="actions">
        <button className="primary" onClick={onYes}>
          {count > 1 ? `Place ${count} orders` : 'Place order'}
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
