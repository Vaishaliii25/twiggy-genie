import { type FormEvent, useState } from 'react'
import { api, session } from './api'
import { ProfileFields, readProfile } from './ProfileFields'

export function SignIn({ onSignedIn }: { onSignedIn: () => void }) {
  const [creating, setCreating] = useState(true)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const enter = async (path: string, body: unknown) => {
    setBusy(true)
    setError('')
    try {
      const { token } = await api<{ token: string }>('POST', path, body)
      session.set(token)
      onSignedIn()
    } catch (problem) {
      setError((problem as Error).message)
      setBusy(false)
    }
  }

  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    const login = { email: form.get('email'), password: form.get('password') }
    if (creating) enter('/auth/signup', { ...login, ...readProfile(form) })
    else enter('/auth/login', login)
  }

  return (
    <main className="signin">
      <section className="pitch">
        <h1>
          Twiggy <span>Genie</span>
        </h1>
        <p className="big">Tell Genie what you feel like eating.</p>
        <p>
          It remembers your diet and allergies, shows you the order, and waits for your yes before
          placing it.
        </p>
        <button
          className="primary"
          disabled={busy}
          onClick={() => enter('/eval/token', { diet: 'veg', allergens: ['peanut'], budget: 500 })}
        >
          Try it without an account
        </button>
        <small>Opens a vegetarian profile in Bengaluru with a peanut allergy. You can change it.</small>
      </section>
      <form className="card" onSubmit={submit}>
        <h2>{creating ? 'Create your account' : 'Log in'}</h2>
        <label>
          Email
          <input name="email" type="email" autoComplete="email" required />
        </label>
        <label>
          Password
          <input
            name="password"
            type="password"
            minLength={creating ? 8 : undefined}
            autoComplete={creating ? 'new-password' : 'current-password'}
            required
          />
          {creating && <small>At least 8 characters</small>}
        </label>
        {creating && <ProfileFields />}
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <button className="primary" disabled={busy}>
          {creating ? 'Create account' : 'Log in'}
        </button>
        <button type="button" className="link" onClick={() => setCreating(!creating)}>
          {creating ? 'I already have an account' : 'Create a new account'}
        </button>
      </form>
    </main>
  )
}
