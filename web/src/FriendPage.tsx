import { type FormEvent, useCallback, useEffect, useState } from 'react'
import { ApiError, api } from './api'
import { Members } from './Group'
import { Logo } from './Logo'
import { Steps } from './OrderCard'
import { Quantity, Spice } from './Panel'
import { FoodFields } from './ProfileFields'
import type { Dish, Group } from './types'

interface Friend {
  guest_id: string
  token: string
}

const POLL_MS = 3000

/** What a friend sees after opening a group link. No account needed. */
export function FriendPage({ code }: { code: string }) {
  const key = `twiggy-group-${code}`
  const [friend, setFriend] = useState<Friend | null>(() =>
    JSON.parse(localStorage.getItem(key) ?? 'null'),
  )
  const [group, setGroup] = useState<Group | null>(null)
  const [error, setError] = useState('')
  const path = `/groups/${encodeURIComponent(code)}`

  useEffect(() => {
    let timer: number
    let stopped = false
    const load = async () => {
      let again = true
      try {
        const latest = await api<Group>('GET', path)
        if (stopped) return
        setGroup(latest)
        setError('')
        again = latest.state === 'open' || !['DELIVERED', 'CANCELLED', null].includes(latest.order_status)
      } catch (e) {
        if (stopped) return
        setError((e as Error).message)
        again = !(e instanceof ApiError && e.status === 404)
      }
      if (again) timer = window.setTimeout(load, POLL_MS)
    }
    load()
    return () => {
      stopped = true
      clearTimeout(timer)
    }
  }, [path])

  const join = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    try {
      const joined = await api<Friend>('POST', `${path}/guests`, {
        name: form.get('name'),
        diet: form.get('diet'),
        allergens: form.getAll('allergens'),
      })
      localStorage.setItem(key, JSON.stringify(joined))
      setFriend(joined)
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const mine = group?.members.find((m) => m.guest_id && m.guest_id === friend?.guest_id)
  return (
    <div className="friend">
      <header className="topbar">
        <Logo />
        <h1>
          <span className="brand-first">Twiggy</span> <span>Genie</span>
        </h1>
      </header>
      <main>
        {group && (
          <>
            <h2>
              {group.host === 'The host' ? 'Group order' : `${group.host}’s order`} from {group.restaurant_name}
            </h2>
            {group.state === 'closed' && <p>This group order is closed.</p>}
            {group.state === 'ordered' && (
              <section className="card order">
                {group.order_status === 'CANCELLED' ? (
                  <p className="error">The order was cancelled.</p>
                ) : (
                  <>
                    <p>The order is placed. It takes about {group.eta_minutes} minutes.</p>
                    <Steps status={group.order_status!} />
                  </>
                )}
                {mine && <p className="total"><span>Your share</span> <b>₹{mine.total}</b></p>}
              </section>
            )}
            {group.state === 'open' && !friend && (
              <form className="card" onSubmit={join}>
                <p>Add your own dishes. {group.host} places the order.</p>
                <label>
                  Your name
                  <input name="name" maxLength={30} required autoComplete="given-name" />
                </label>
                <FoodFields />
                <small>Genie only shows you dishes that fit. Others see your name and dishes, not this.</small>
                <button className="primary">See the menu</button>
              </form>
            )}
            {group.state === 'open' && friend && (
              <FriendMenu key={group.restaurant_name} path={path} friend={friend} group={group} onGroup={setGroup} />
            )}
            {friend && group.state !== 'closed' && (
              <section>
                <h3>Everyone’s dishes</h3>
                <Members group={group} me={friend.guest_id} />
                <p className="total">
                  <span>Total</span> <b>₹{group.total}</b>
                </p>
                {group.state === 'open' && <p className="muted">{group.host} still has to place the order.</p>}
              </section>
            )}
          </>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </main>
    </div>
  )
}

interface MenuProps {
  path: string
  friend: Friend
  group: Group
  onGroup: (group: Group) => void
}

function FriendMenu({ path, friend, group, onGroup }: MenuProps) {
  const [menu, setMenu] = useState<{ dishes: Dish[]; hidden: number } | null>(null)
  const [find, setFind] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    api<{ dishes: Dish[]; hidden: number }>('GET', `${path}/menu`, undefined, friend.token)
      .then(setMenu)
      .catch((e: Error) => setError(e.message))
  }, [path, friend.token])

  const change = useCallback(
    async (dishId: string, quantity: number) => {
      setBusy(true)
      setError('')
      try {
        onGroup(await api<Group>('PUT', `${path}/dishes/${dishId}`, { quantity }, friend.token))
      } catch (e) {
        setError((e as Error).message)
      }
      setBusy(false)
    },
    [path, friend.token, onGroup],
  )

  const mine = group.members.find((m) => m.guest_id === friend.guest_id)?.dishes ?? []
  const words = find.toLowerCase().split(/\s+/)
  const shown = menu?.dishes.filter((d) => words.every((w) => d.name.toLowerCase().includes(w))) ?? []
  return (
    <section>
      <input
        type="search"
        placeholder="Find a dish"
        aria-label="Find a dish"
        value={find}
        onChange={(e) => setFind(e.target.value)}
      />
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <ul className="lines menu">
        {shown.map((dish) => (
          <li key={dish.dish_id}>
            <span className="dish">
              {dish.name}
              <small>₹{dish.price}</small>
              <Spice level={dish.spice_level} />
            </span>
            <Quantity
              name={dish.name}
              value={mine.find((d) => d.dish_id === dish.dish_id)?.quantity ?? 0}
              busy={busy}
              onChange={(quantity) => change(dish.dish_id, quantity)}
            />
          </li>
        ))}
      </ul>
      {menu && !shown.length && <p className="muted">No dish here matches that.</p>}
      {menu && menu.hidden > 0 && (
        <p className="muted">
          {menu.hidden} {menu.hidden === 1 ? 'dish is' : 'dishes are'} hidden because of someone’s diet or
          allergies.
        </p>
      )}
    </section>
  )
}
