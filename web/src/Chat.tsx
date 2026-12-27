import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from 'react'
import { Logo } from './Logo'
import { OrderCard } from './OrderCard'
import { PreviewCard } from './PreviewCard'
import { Text } from './Text'
import { ToolTrace } from './ToolTrace'
import type { Group, Message, Order } from './types'
import type { useChat } from './useChat'
import { useVoice } from './useVoice'

const STARTERS = [
  'Spicy, under ₹300, in 30 minutes',
  'A filling lunch that isn’t spicy',
  'Kuch meetha khilao',
  'Dinner for 6, two are Jain, under ₹3000',
]

interface Props {
  chat: ReturnType<typeof useChat>
  orders: Order[]
  group: Group | null
  onCancel: (id: string) => Promise<void>
  onClose: () => void
}

export function Chat({ chat, orders, group, onCancel, onClose }: Props) {
  const { messages, busy, loading, say, restart } = chat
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
    if (!text.trim() || busy) return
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
    <section className="chat" aria-label="Genie">
      <header>
        <Logo />
        <h2>Genie</h2>
        <button onClick={restart} disabled={!messages.length}>
          New chat
        </button>
        <button onClick={onClose}>Close Genie</button>
      </header>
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
            <h2>Your wish is my command</h2>
            <p>Tell me what you feel like eating, how much to spend or how soon you need it.</p>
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
            disabled={busy}
            aria-label={voice.listening ? 'Stop listening' : 'Speak to Genie'}
            title={voice.listening ? 'Stop listening' : 'Speak to Genie'}
            onClick={() =>
              voice.listening ? voice.stop() : voice.listen(setDraft, (text) => send(text, true))
            }
          >
            <Microphone />
          </button>
        ) : (
          <button className="primary" disabled={busy || !draft.trim()}>
            Send
          </button>
        )}
      </form>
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
