import { useCallback, useEffect, useRef, useState } from 'react'
import { ApiError, api, session, stream } from './api'
import { Browse } from './Browse'
import { Chat } from './Chat'
import { Checkout } from './Checkout'
import type { Basket } from './DishRow'
import { FriendPage } from './FriendPage'
import { Logo } from './Logo'
import { Panel } from './Panel'
import { ProfileDialog } from './ProfileDialog'
import { RestaurantPage } from './RestaurantPage'
import { SignIn } from './SignIn'
import { Twig } from './Twig'
import type { Cart, Dish, Group, Order, Profile } from './types'
import { useChat } from './useChat'

/** The page is in the address, as #restaurant=R001 or #group=CODE, so the back button works. */
function usePage() {
  const read = () => new URLSearchParams(location.hash.slice(1))
  const [page, setPage] = useState(read)
  useEffect(() => {
    const update = () => setPage(read())
    addEventListener('hashchange', update)
    return () => removeEventListener('hashchange', update)
  }, [])
  return page
}

export function App() {
  const code = usePage().get('group')
  return code ? <FriendPage key={code} code={code} /> : <Main />
}

function Main() {
  const [profile, setProfile] = useState<Profile | null>(null)
  const [ready, setReady] = useState(!session.get())
  const [problem, setProblem] = useState('')

  const load = useCallback(async () => {
    setProblem('')
    try {
      setProfile(await api<Profile>('GET', '/me'))
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) session.clear()
      else setProblem((error as Error).message)
    }
    setReady(true)
  }, [])

  useEffect(() => {
    if (session.get()) load()
  }, [load])

  const signOut = useCallback(() => {
    if (session.get()) api('POST', '/auth/logout').catch(() => {})
    session.clear()
    setProfile(null)
  }, [])

  if (!ready) return <p className="splash">Opening Twiggy…</p>
  if (problem)
    return (
      <div className="splash">
        <p>{problem}</p>
        <button className="primary" onClick={load}>
          Try again
        </button>
      </div>
    )
  if (!profile) return <SignIn onSignedIn={load} />
  return <Home key={profile.user_id} profile={profile} onProfile={setProfile} onSignOut={signOut} />
}

const GROUP_POLL_MS = 3000
const FINISHED = ['DELIVERED', 'CANCELLED']

interface HomeProps {
  profile: Profile
  onProfile: (profile: Profile) => void
  onSignOut: () => void
}

function Home({ profile, onProfile, onSignOut }: HomeProps) {
  const [cart, showCart] = useState<Cart | null>(null)
  const [group, setGroup] = useState<Group | null>(null)
  // Counts cart changes made here, so a slower answer about the group can't undo them.
  const changes = useRef(0)
  const setCart = useCallback((next: Cart) => {
    changes.current += 1
    showCart(next)
  }, [])
  const [orders, setOrders] = useState<Order[]>([])
  const [dialog, setDialog] = useState(false)
  const [panelOpen, setPanelOpen] = useState(false)
  const [genieOpen, setGenieOpen] = useState(false)
  const [checkout, setCheckout] = useState(false)
  // A dish from another restaurant, waiting for the user to give up their current cart.
  const [swap, setSwap] = useState<{ dish: Dish; from: string } | null>(null)
  const [adding, setAdding] = useState(false)
  const [notice, setNotice] = useState('')
  const restaurant = usePage().get('restaurant')

  const keepOrder = useCallback(
    (order: Order) =>
      setOrders((all) =>
        [order, ...all.filter((o) => o.order_id !== order.order_id)].sort(
          (a, b) => b.placed_at - a.placed_at,
        ),
      ),
    [],
  )
  const refreshCart = useCallback(() => {
    api<Cart>('GET', '/cart').then(setCart).catch(() => {})
  }, [setCart])
  const refreshOrders = useCallback(() => {
    api<{ orders: Order[] }>('GET', '/orders')
      .then((history) => setOrders(history.orders))
      .catch(() => {})
  }, [])
  const refreshGroup = useCallback(() => {
    api<{ group: Group | null }>('GET', '/group')
      .then((answer) => setGroup(answer.group))
      .catch(() => {})
  }, [])

  const showOrder = (order: Order) => {
    keepOrder(order)
    if (order.also_placed.length) refreshOrders()
    refreshCart()
    refreshGroup()
  }
  const chat = useChat(profile.user_id, {
    onCart: setCart,
    onOrder: (order) => showOrder(order),
    onSignedOut: onSignOut,
  })

  useEffect(() => {
    refreshCart()
    refreshOrders()
    refreshGroup()
  }, [refreshCart, refreshOrders, refreshGroup])

  // While friends can add dishes, keep their list and the cart up to date.
  const sharing = group !== null
  const { busy, dropPreview } = chat
  useEffect(() => {
    if (!sharing || busy) return
    const timer = setInterval(async () => {
      const before = changes.current
      const answer = await api<{ group: Group | null; cart: Cart }>('GET', '/group').catch(() => null)
      if (!answer || before !== changes.current) return
      setGroup(answer.group)
      if (JSON.stringify(answer.cart.items) !== JSON.stringify(cart?.items)) {
        setCart(answer.cart)
        dropPreview()
      }
    }, GROUP_POLL_MS)
    return () => clearInterval(timer)
  }, [sharing, busy, cart, setCart, dropPreview])

  // Follow every order that is still on its way.
  const live = orders
    .filter((o) => !FINISHED.includes(o.status))
    .map((o) => o.order_id)
    .sort()
    .join()
  useEffect(() => {
    if (!live) return
    const stop = new AbortController()
    for (const id of live.split(',')) follow(id, keepOrder, stop.signal)
    return () => stop.abort()
  }, [live, keepOrder])

  const changeCart = async (dishId: string, quantity: number) => {
    setCart(await api<Cart>('PUT', `/cart/items/${dishId}`, { quantity }))
    chat.dropPreview()
  }
  const add = async (dish: Dish, replace_cart = false) => {
    setAdding(true)
    setNotice('')
    setSwap(null)
    try {
      setCart(await api<Cart>('POST', '/cart/items', { dish_id: dish.dish_id, replace_cart }))
      chat.dropPreview()
    } catch (e) {
      const problem = e as ApiError
      if (problem.code === 'DIFFERENT_RESTAURANT') setSwap({ dish, from: problem.body.cart_restaurant })
      else setNotice(problem.message)
    }
    setAdding(false)
  }
  const basket: Basket = {
    cart,
    busy: adding || chat.busy,
    add,
    change: (dishId, quantity) => changeCart(dishId, quantity).catch((e: Error) => setNotice(e.message)),
  }
  const openGenie = () => {
    setPanelOpen(false)
    setGenieOpen(true)
  }
  const share = async (open: boolean) => {
    if (open) setGroup((await api<{ group: Group }>('POST', '/group')).group)
    else {
      await api('DELETE', '/group')
      setGroup(null)
    }
  }
  const cancel = async (id: string) => keepOrder(await api<Order>('POST', `/orders/${id}/cancel`))

  const count = cart?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0
  const active = orders.some((o) => !FINISHED.includes(o.status))
  return (
    <div className={genieOpen ? 'home with-genie' : 'home'}>
      <header className="topbar">
        <a href="#home" className="brand" aria-label="Twiggy home">
          <Twig />
          <h1>Twiggy</h1>
        </a>
        <button className="place" aria-label="Change your address" onClick={() => setDialog(true)}>
          <small>Delivering to</small>
          {profile.address}
        </button>
        <button className="me" onClick={() => setDialog(true)}>
          {profile.name || 'Profile'}
        </button>
        <button
          className="panel-toggle"
          aria-expanded={panelOpen}
          onClick={() => setPanelOpen(!panelOpen)}
        >
          {panelOpen ? 'Close' : active ? 'Order' : 'Cart'}
          {!panelOpen && count > 0 && <b className="count">{count}</b>}
        </button>
      </header>
      <main className="browse" key={restaurant ?? 'home'}>
        {notice && (
          <p className="warning" role="alert">
            {notice}
          </p>
        )}
        {restaurant ? (
          <RestaurantPage id={restaurant} profile={profile} basket={basket} />
        ) : (
          <Browse
            profile={profile}
            basket={basket}
            onPreferences={() => setDialog(true)}
            onAsk={(text) => {
              openGenie()
              chat.say(text)
            }}
          />
        )}
      </main>
      {genieOpen ? (
        <Chat
          chat={chat}
          orders={orders}
          group={group}
          onCancel={cancel}
          onClose={() => setGenieOpen(false)}
        />
      ) : (
        <div className="floating">
          {count > 0 && (
            <button className="cart-bar" onClick={() => setPanelOpen(true)}>
              <span>
                {count} {count === 1 ? 'item' : 'items'}, ₹{cart?.total}
              </span>
              <b>View cart</b>
            </button>
          )}
          <button className="primary ask-genie" onClick={openGenie}>
            <Logo />
            <span>
              <span className="long">Chat with </span>Genie
            </span>
          </button>
        </div>
      )}
      <Panel
        open={panelOpen}
        cart={cart}
        group={group}
        onShare={share}
        orders={orders}
        busy={chat.busy || adding}
        onChange={changeCart}
        onCancel={cancel}
        onCheckout={() => setCheckout(true)}
      />
      {checkout && (
        <Checkout
          group={group}
          onPlaced={(order) => {
            showOrder(order)
            chat.dropPreview()
            setPanelOpen(true)
          }}
          onClose={() => setCheckout(false)}
        />
      )}
      {swap && (
        <dialog ref={(el) => void (el && !el.open && el.showModal())} onClose={() => setSwap(null)}>
          <h2>Start a new cart?</h2>
          <p>
            Your cart has dishes from {swap.from}. An order comes from one restaurant, so adding{' '}
            {swap.dish.name} empties it.
          </p>
          <div className="actions">
            <button className="primary" onClick={() => add(swap.dish, true)}>
              Start a new cart
            </button>
            <button onClick={() => setSwap(null)}>Keep my cart</button>
          </div>
        </dialog>
      )}
      {dialog && (
        <ProfileDialog
          profile={profile}
          onSaved={onProfile}
          onClose={() => setDialog(false)}
          onSignOut={onSignOut}
        />
      )}
    </div>
  )
}

async function follow(id: string, onChange: (order: Order) => void, signal: AbortSignal) {
  while (!signal.aborted) {
    try {
      for await (const order of stream<Order>('GET', `/orders/${id}/events`, undefined, signal)) {
        onChange(order)
        if (FINISHED.includes(order.status)) return
      }
    } catch (error) {
      // Retry a dropped connection, but not a refusal such as an expired session.
      if (error instanceof ApiError && error.status >= 400) return
    }
    await new Promise((resolve) => setTimeout(resolve, 3000))
  }
}
