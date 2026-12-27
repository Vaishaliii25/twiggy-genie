import { type FormEvent, useEffect, useState } from 'react'
import { api } from './api'
import { AddButton, type Basket, DishRow, VegMark } from './DishRow'
import { FoodArt } from './FoodArt'
import { Logo } from './Logo'
import { noPreferences } from './ProfileFields'
import type { Dish, Profile, RestaurantHit } from './types'

const CUISINES = [
  'South Indian',
  'North Indian',
  'Biryani',
  'Chinese',
  'Street Food',
  'Healthy',
  'Seafood',
  'Desserts',
]

interface Suggestions {
  meal: string
  dishes: (Dish & { restaurant_name: string })[]
}

interface Props {
  profile: Profile
  basket: Basket
  onAsk: (text: string) => void
  onPreferences: () => void
}

export function Browse({ profile, basket, onAsk, onPreferences }: Props) {
  const [now, setNow] = useState<Suggestions | null>(null)
  const [all, setAll] = useState<RestaurantHit[]>([])
  const [found, setFound] = useState<RestaurantHit[] | null>(null)
  const [cuisine, setCuisine] = useState('')
  const [query, setQuery] = useState('')
  const [error, setError] = useState('')
  const words = query.trim()

  useEffect(() => {
    let stale = false
    api<Suggestions>('GET', '/suggestions')
      .then((answer) => !stale && setNow(answer))
      .catch(() => {})
    api<{ restaurants: RestaurantHit[] }>('GET', '/restaurants?limit=20')
      .then((answer) => !stale && setAll(answer.restaurants))
      .catch((e: Error) => !stale && setError(e.message))
    return () => {
      stale = true
    }
  }, [profile])

  useEffect(() => {
    setFound(null)
    if (!words) return
    let stale = false
    const timer = setTimeout(
      () =>
        api<{ restaurants: RestaurantHit[] }>('GET', `/restaurants?${new URLSearchParams({ query: words, limit: '20' })}`)
          .then((answer) => !stale && setFound(answer.restaurants))
          .catch((e: Error) => !stale && setError(e.message)),
      300,
    )
    return () => {
      stale = true
      clearTimeout(timer)
    }
  }, [words, profile])

  const ask = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = event.currentTarget
    const text = String(new FormData(form).get('craving')).trim()
    if (!text) return
    onAsk(text)
    form.reset()
  }

  const here = CUISINES.filter((c) => all.some((r) => r.cuisine === c))
  const shown = all.filter(
    (r) =>
      (!cuisine || r.cuisine === cuisine) && (!words || r.name.toLowerCase().includes(words.toLowerCase())),
  )
  return (
    <>
      <section className="hero">
        <Logo />
        <div>
          <h2>{profile.name ? `What are you craving, ${profile.name}?` : 'What are you craving?'}</h2>
          <p>Don’t scroll for it. Describe it, and Genie will find it.</p>
          <form onSubmit={ask}>
            <input
              name="craving"
              maxLength={2000}
              autoComplete="off"
              placeholder="Something spicy under ₹300"
              aria-label="Tell Genie what you’re craving"
            />
            <button className="primary">Ask Genie</button>
          </form>
        </div>
      </section>

      {noPreferences(profile) ? (
        <section className="card preferences">
          <p>
            <b>Add your default preferences.</b> Twiggy is showing all food for now. Add your diet, allergies
            and budget to see only what suits you.
          </p>
          <button onClick={onPreferences}>Add preferences</button>
        </section>
      ) : (
        <p className="muted">{describe(profile)}</p>
      )}

      {now && now.dishes.length > 0 && !words && (
        <section aria-label="Suggestions for now">
          <h2>Time for {now.meal}</h2>
          <ul className="dish-cards">
            {now.dishes.map((dish) => (
              <li key={dish.dish_id} className="card">
                <FoodArt name={dish.name} />
                <span className="dish">
                  <VegMark type={dish.veg_type} /> <b>{dish.name}</b>
                  <small>{dish.restaurant_name}</small>
                  <small>
                    ₹{dish.price}, about {dish.eta_minutes} min
                  </small>
                </span>
                <AddButton dish={dish} basket={basket} />
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-label="Restaurants">
        <header className="section-head">
          <h2>Restaurants in {profile.city}</h2>
          <input
            type="search"
            maxLength={200}
            placeholder="Search dishes or restaurants"
            aria-label="Search dishes or restaurants"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </header>
        {!words && (
          <div className="cuisines">
            {here.map((c) => (
              <button key={c} aria-pressed={c === cuisine} onClick={() => setCuisine(c === cuisine ? '' : c)}>
                <FoodArt name={c} />
                {c}
              </button>
            ))}
          </div>
        )}
        <ul className="restaurants">
          {shown.map((r) => (
            <li key={r.restaurant_id}>
              <a className="card" href={`#restaurant=${r.restaurant_id}`}>
                <FoodArt name={r.cuisine} />
                <span>
                  <b>{r.name}</b>
                  <small>{r.cuisine}</small>
                  <small>
                    Rated {r.rating}, {r.distance_km} km, from {Math.min(...r.dishes.map((d) => d.eta_minutes))} min
                  </small>
                </span>
              </a>
            </li>
          ))}
        </ul>
        {found?.map((r) => (
          <section key={r.restaurant_id} className="outlet">
            <h4>
              <a href={`#restaurant=${r.restaurant_id}`}>{r.name}</a>
              <small>{r.cuisine}</small>
            </h4>
            <ul className="lines menu">
              {r.dishes.map((dish) => (
                <DishRow key={dish.dish_id} dish={dish}>
                  <AddButton dish={dish} basket={basket} />
                </DishRow>
              ))}
            </ul>
          </section>
        ))}
        {found?.length === 0 && !shown.length && (
          <div className="card preferences">
            <p>Nothing that suits you matches “{words}”.</p>
            <button onClick={() => onAsk(words)}>Ask Genie for something close</button>
          </div>
        )}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
      </section>
    </>
  )
}

function describe({ diet, allergens, city, budget }: Profile) {
  const food = { veg: 'vegetarian', jain: 'Jain', eggetarian: 'eggetarian', nonveg: 'all' }[diet]
  const avoid = allergens.length ? `, without ${allergens.join(', ').replaceAll('_', ' ')}` : ''
  const limit = budget ? `, around ₹${budget}` : ''
  return `Showing ${food} food in ${city}${avoid}${limit}.`
}
