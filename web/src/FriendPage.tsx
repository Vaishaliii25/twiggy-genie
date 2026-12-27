import { type FormEvent, useEffect, useState } from 'react'
import { ApiError, api } from './api'
import { Members } from './Group'
import { Logo } from './Logo'
import { Steps } from './OrderCard'
import { Quantity, Spice } from './Panel'
import { FoodFields } from './ProfileFields'
import type { Group, GroupMenu } from './types'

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
        const moving = latest.orders.some((o) => !['DELIVERED', 'CANCELLED'].includes(o.status))
        again = latest.state === 'open' || moving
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
            <h2>{group.host === 'The host' ? 'Group order' : `${group.host}’s group order`}</h2>
            {group.state === 'closed' && <p>This group order is closed.</p>}
            {group.orders.map((order) => (
              <section key={order.order_id} className="card order">
                <header>
                  <h3>{order.restaurant_name}</h3>
                  <span>{order.eta_minutes} min</span>
                </header>
                {order.status === 'CANCELLED' ? (
                  <p className="error">This order was cancelled.</p>
                ) : (
                  <Steps status={order.status} />
                )}
              </section>
            ))}
            {group.state === 'open' && !friend && (
              <form className="card" onSubmit={join}>
                <p>
                  Add your own dishes from any restaurant. {group.host} places the order.
                </p>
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
              <FriendMenu path={path} friend={friend} group={group} onGroup={setGroup} />
            )}
            {friend && group.state !== 'closed' && (
              <section>
                <h3>Everyone’s dishes</h3>
                <Members group={group} me={friend.guest_id} />
                {group.state === 'ordered' && mine && (
                  <p className="total">
                    <span>Your share</span> <b>₹{mine.total}</b>
                  </p>
                )}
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
  const [menu, setMenu] = useState<GroupMenu | null>(null)
  const [query, setQuery] = useState('')
  const [open, setOpen] = useState('') // the restaurant whose whole menu is shown
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    let stale = false
    const wanted = new URLSearchParams(open ? { restaurant_id: open } : { query })
    const timer = setTimeout(
      () =>
        api<GroupMenu>('GET', `${path}/menu?${wanted}`, undefined, friend.token)
          .then((found) => !stale && setMenu(found))
          .catch((e: Error) => !stale && setError(e.message)),
      query && !open ? 300 : 0,
    )
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [path, friend.token, query, open])

  const change = async (dishId: string, quantity: number) => {
    setBusy(true)
    setError('')
    try {
      onGroup(await api<Group>('PUT', `${path}/dishes/${dishId}`, { quantity }, friend.token))
    } catch (e) {
      setError((e as Error).message)
    }
    setBusy(false)
  }

  const mine = group.members.find((m) => m.guest_id === friend.guest_id)?.dishes ?? []
  return (
    <section>
      <input
        type="search"
        maxLength={200}
        placeholder="What are you craving?"
        aria-label="Search every restaurant"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value)
          setOpen('')
        }}
      />
      {open && (
        <button className="link" onClick={() => setOpen('')}>
          Back to all restaurants
        </button>
      )}
      {menu?.nothing_matched && !open && (
        <p>
          {menu.restaurants.length
            ? 'Nothing that suits everyone matches that. These come closest.'
            : 'Nothing that suits everyone matches that.'}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {menu?.restaurants.map((r) => (
        <section key={r.restaurant_id} className="outlet">
          <h4>
            {r.name}
            <small>{r.cuisine}</small>
          </h4>
          <ul className="lines menu">
            {r.dishes.map((dish) => (
              <li key={dish.dish_id}>
                <span className="dish">
                  {dish.name}
                  <small>
                    ₹{dish.price}, about {dish.eta_minutes} min
                  </small>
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
          {!open && (query || !group.total) && (
            <button className="link" onClick={() => setOpen(r.restaurant_id)}>
              See the full menu
            </button>
          )}
        </section>
      ))}
      {menu && menu.hidden > 0 && (
        <p className="muted">
          {menu.hidden} {menu.hidden === 1 ? 'dish is' : 'dishes are'} hidden because of someone’s diet or
          allergies.
        </p>
      )}
    </section>
  )
}
