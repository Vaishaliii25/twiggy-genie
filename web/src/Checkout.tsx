import { useEffect, useRef, useState } from 'react'
import { ApiError, api } from './api'
import { PreviewCard } from './PreviewCard'
import type { Group, Order, Preview } from './types'

interface Props {
  group: Group | null
  onPlaced: (order: Order) => void
  onClose: () => void
}

/** Checkout without Genie. The server applies the same rules: preview first, twice above the limit. */
export function Checkout({ group, onPlaced, onClose }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [preview, setPreview] = useState<Preview | null>(null)
  const [again, setAgain] = useState<{ confirmation_id: string; total: number } | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const load = async () => {
    try {
      setPreview(await api<Preview>('POST', '/orders/preview'))
    } catch (problem) {
      setError(explain(problem))
    }
  }
  const opened = useRef(false)
  useEffect(() => {
    if (opened.current) return
    opened.current = true
    dialog.current?.showModal()
    load()
  })

  const place = async (confirmation_id: string) => {
    setBusy(true)
    setError('')
    try {
      onPlaced(await api<Order>('POST', '/orders', { confirmation_id }))
      return onClose()
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === 'SECOND_CONFIRMATION_REQUIRED') {
        setAgain(problem.body)
      } else {
        // Whatever went wrong, the old confirmation is no use any more.
        setAgain(null)
        setPreview(null)
        setError(explain(problem))
      }
    }
    setBusy(false)
  }

  return (
    <dialog ref={dialog} className="checkout" onClose={onClose} aria-labelledby="checkout-title">
      <h2 id="checkout-title">{again ? 'Place it anyway?' : 'Check your order'}</h2>
      {again ? (
        <>
          <p>This comes to ₹{again.total}, which is above your limit. Nothing has been ordered yet.</p>
          <div className="actions">
            <button className="primary" disabled={busy} onClick={() => place(again.confirmation_id)}>
              Yes, place it
            </button>
            <button onClick={onClose}>Go back</button>
          </div>
        </>
      ) : preview ? (
        <PreviewCard
          preview={preview}
          group={group}
          busy={busy}
          onYes={() => place(preview.confirmation_id)}
          onEdit={onClose}
        />
      ) : (
        !error && <p className="muted">Checking prices and times…</p>
      )}
      {error && (
        <>
          <p className="error" role="alert">
            {error}
          </p>
          <div className="actions">
            <button onClick={onClose}>Back to the cart</button>
          </div>
        </>
      )}
    </dialog>
  )
}

function explain(problem: unknown) {
  const code = problem instanceof ApiError ? problem.code : ''
  if (code === 'RESTAURANT_CLOSED' || code === 'OUT_OF_DELIVERY_AREA' || !code) return (problem as Error).message
  if (code === 'ALLERGEN_BLOCKED' || code === 'DIET_BLOCKED')
    return 'A dish in the cart no longer suits your diet or allergies. Remove it to order.'
  return 'Something in your order changed. Check the cart and try again.'
}
