import { useEffect, useState } from 'react'
import { api } from './api'
import { AddButton, type Basket, DishRow } from './DishRow'
import { FoodArt } from './FoodArt'
import type { Menu, MenuDish, Profile } from './types'

interface Props {
  id: string
  profile: Profile
  basket: Basket
}

export function RestaurantPage({ id, profile, basket }: Props) {
  const [menu, setMenu] = useState<Menu | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let stale = false
    api<Menu>('GET', `/restaurants/${encodeURIComponent(id)}/menu`)
      .then((found) => !stale && setMenu(found))
      .catch((e: Error) => !stale && setError(e.message))
    return () => {
      stale = true
    }
  }, [id, profile])

  const back = (
    <a className="back" href="#home">
      All restaurants
    </a>
  )
  if (!menu) return error ? <>{back}<p className="error" role="alert">{error}</p></> : back

  const { restaurant: r, dishes } = menu
  const available = r.is_open && r.city === profile.city
  const fits = dishes.filter((d) => d.can_order).sort((a, b) => b.rating - a.rating)
  const rest = dishes.filter((d) => !d.can_order)
  return (
    <>
      {back}
      <header className="restaurant-head">
        <FoodArt name={r.cuisine} />
        <div>
          <h2>{r.name}</h2>
          <p className="muted">
            {r.cuisine}, rated {r.rating}, {r.distance_km} km away. Open {r.open_hours}.
          </p>
        </div>
      </header>
      {!available && (
        <p className="warning">
          {r.is_open ? `This restaurant only delivers in ${r.city}.` : 'Closed right now, so it can’t take orders.'}
        </p>
      )}
      {available && !fits.length && <p>Nothing on this menu suits your preferences.</p>}
      <ul className="lines menu">
        {(available ? fits : dishes).map((dish) => (
          <DishRow key={dish.dish_id} dish={dish}>
            {available && <AddButton dish={dish} basket={basket} />}
          </DishRow>
        ))}
      </ul>
      {available && rest.length > 0 && (
        <details className="unsuitable">
          <summary>
            {rest.length} {rest.length === 1 ? 'dish doesn’t' : 'dishes don’t'} suit you
          </summary>
          <ul className="lines menu">
            {rest.map((dish) => (
              <DishRow key={dish.dish_id} dish={dish}>
                <small>{why(dish, profile)}</small>
              </DishRow>
            ))}
          </ul>
        </details>
      )}
    </>
  )
}

function why(dish: MenuDish, profile: Profile) {
  const found = dish.allergens.filter((a) => profile.allergens.includes(a))
  return found.length ? `Contains ${found.join(', ').replaceAll('_', ' ')}` : 'Doesn’t fit your diet'
}
