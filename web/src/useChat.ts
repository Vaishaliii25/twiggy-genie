import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, stream } from './api'
import type { Cart, ChatEvent, Message, Order, Preview } from './types'

const newId = () => crypto.randomUUID()

function savedConversation(userId: string) {
  const key = `twiggy-chat-${userId}`
  const id = localStorage.getItem(key) ?? newId()
  localStorage.setItem(key, id)
  return id
}

interface Handlers {
  onCart: (cart: Cart) => void
  onOrder: (order: Order) => void
  onSignedOut: () => void
}

export function useChat(userId: string, handlers: Handlers) {
  const [conversation, setConversation] = useState(() => savedConversation(userId))
  const [messages, setMessages] = useState<Message[]>([])
  const [busy, setBusy] = useState(false)
  const [loading, setLoading] = useState(true)
  // Said while the chat was loading or Genie was replying. Sent as soon as Genie is free.
  const [waiting, setWaiting] = useState('')
  const latest = useRef(handlers)
  latest.current = handlers
  // Changes when the user starts a new chat, so a reply to the old one is dropped.
  const current = useRef(conversation)

  useEffect(() => {
    current.current = conversation
    let stale = false
    setLoading(true)
    api<{ messages: { role: Message['role']; text: string }[]; preview: Preview | null }>(
      'GET',
      `/chat/${conversation}`,
    )
      .then((saved) => {
        if (stale) return
        const shown: Message[] = saved.messages.map((m) => ({ ...m, id: newId(), tools: [] }))
        const last = shown.at(-1)
        if (last && saved.preview) last.preview = saved.preview
        setMessages(shown)
      })
      .catch((error) => {
        if (!stale && error instanceof ApiError && error.status === 401) latest.current.onSignedOut()
      })
      .finally(() => !stale && setLoading(false))
    return () => {
      stale = true
    }
  }, [conversation])

  const send = useCallback(
    async (text: string) => {
      const reply: Message = { id: newId(), role: 'genie', text: '', tools: [] }
      // Only the newest preview can still be confirmed.
      setMessages((all) => [
        ...all.map((m) => (m.preview ? { ...m, preview: undefined } : m)),
        { id: newId(), role: 'user', text, tools: [] },
        reply,
      ])
      setBusy(true)
      const live = () => current.current === conversation
      const update = (change: (m: Message) => Partial<Message>) =>
        live() &&
        setMessages((all) => all.map((m) => (m.id === reply.id ? { ...m, ...change(m) } : m)))
      try {
        const body = { conversation_id: conversation, message: text }
        for await (const event of stream<ChatEvent>('POST', '/chat', body)) {
          if (event.type === 'cart') latest.current.onCart(event.data)
          if (event.type === 'preview') latest.current.onCart(event.data.cart)
          if (event.type === 'order') latest.current.onOrder(event.data)
          update((m) => applyEvent(m, event))
        }
      } catch (error) {
        if (error instanceof ApiError && error.status === 401) return latest.current.onSignedOut()
        const lost = 'The connection dropped. Check your orders before you try again.'
        update((m) => ({
          failed: true,
          text: [m.text, error instanceof ApiError ? error.message : lost].filter(Boolean).join('\n\n'),
        }))
      } finally {
        if (live()) setBusy(false)
      }
    },
    [conversation],
  )

  const say = useCallback(
    (text: string) => setWaiting((earlier) => (earlier ? `${earlier}\n${text}` : text)),
    [],
  )
  useEffect(() => {
    if (!waiting || busy || loading) return
    setWaiting('')
    send(waiting)
  }, [waiting, busy, loading, send])

  const restart = useCallback(() => {
    const id = newId()
    localStorage.setItem(`twiggy-chat-${userId}`, id)
    current.current = id
    setMessages([])
    setWaiting('')
    setBusy(false)
    setConversation(id)
  }, [userId])

  /** The cart was changed outside the chat, so the waiting preview no longer matches it. */
  const dropPreview = useCallback(
    () => setMessages((all) => all.map((m) => (m.preview ? { ...m, preview: undefined } : m))),
    [],
  )

  return { messages, busy: busy || waiting !== '', loading, say, restart, dropPreview }
}

function applyEvent(m: Message, event: ChatEvent): Partial<Message> {
  switch (event.type) {
    case 'text':
      return { text: m.text + event.text }
    case 'text_replace': {
      const kept = m.text.endsWith(event.replaces)
        ? m.text.slice(0, m.text.length - event.replaces.length)
        : m.text
      return { text: kept + event.text }
    }
    case 'tool_start': {
      const { id, name } = event
      // Text before a tool call is a separate thought.
      const text = m.text && !m.text.endsWith('\n\n') ? `${m.text}\n\n` : m.text
      return { text, tools: [...m.tools, { id, name, state: 'running' }] }
    }
    case 'tool_end': {
      const tools = m.tools.map((t) =>
        t.id === event.id
          ? {
              ...t,
              state: event.error ? ('refused' as const) : ('done' as const),
              note: event.error ? undefined : summary(event.name, event.result),
            }
          : t,
      )
      const planned = event.name === 'meal_planner' && !event.error
      return planned ? { tools, plan: event.result } : { tools }
    }
    case 'cart':
      return { preview: undefined }
    case 'preview':
      return { preview: event.data }
    case 'order':
      return { orderIds: [event.data, ...event.data.also_placed].map((o) => o.order_id) }
    case 'error':
      return { failed: true, text: event.message }
    default:
      return {}
  }
}

function summary(name: string, result: any): string | undefined {
  switch (name) {
    case 'search_restaurants':
      return result.match_count ? `${result.match_count} dishes fit` : 'Nothing fits'
    case 'get_menu':
      return `${result.dishes.length} dishes at ${result.restaurant.name}`
    case 'add_to_cart':
    case 'update_cart_item':
    case 'view_cart':
      return result.items.length ? `₹${result.total} in the cart` : 'Cart is empty'
    case 'preview_order':
      return `₹${result.cart.total}, about ${result.cart.eta_minutes} min`
    case 'meal_planner':
      return `${result.dishes.length} dishes from ${result.restaurant_name}, ₹${result.total}`
    case 'place_order':
      return [result, ...result.also_placed]
        .map((o) => `₹${o.total} from ${o.restaurant_name}`)
        .join(', ')
  }
}
