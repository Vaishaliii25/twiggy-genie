import { type FormEvent, useEffect, useRef, useState } from 'react'
import { api } from './api'
import { keepPreferences, ProfileFields, readProfile } from './ProfileFields'
import type { Profile } from './types'

interface Props {
  profile: Profile
  onSaved: (profile: Profile) => void
  onClose: () => void
  onSignOut: () => void
}

export function ProfileDialog({ profile, onSaved, onClose, onSignOut }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [error, setError] = useState('')
  const [token, setToken] = useState('')

  useEffect(() => dialog.current?.showModal(), [])

  const save = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    const changes = readProfile(new FormData(event.currentTarget), profile)
    try {
      const saved = await api<Profile>('PATCH', '/me', changes)
      keepPreferences(saved)
      onSaved(saved)
      onClose()
    } catch (problem) {
      setError((problem as Error).message)
    }
  }
  const connect = async () => {
    try {
      setToken((await api<{ token: string }>('POST', '/mcp-token')).token)
    } catch (problem) {
      setError((problem as Error).message)
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="profile-title">
      <form onSubmit={save}>
        <h2 id="profile-title">Your profile</h2>
        <p className="muted">
          These are your default preferences. Genie uses them for every order, so you don’t have to repeat
          them.
        </p>
        <ProfileFields profile={profile} />
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="actions">
          <button className="primary">Save</button>
          <button type="button" onClick={onClose}>
            Close
          </button>
          <button type="button" className="link" onClick={onSignOut}>
            Log out
          </button>
        </div>
      </form>
      <section className="connect">
        <h3>Use Twiggy from another assistant</h3>
        {token ? (
          <>
            <p>Add this as a Streamable HTTP server. The token is shown only once.</p>
            <pre>{`${location.origin}/mcp\nAuthorization: Bearer ${token}`}</pre>
          </>
        ) : (
          <>
            <p>Claude, Cursor and other MCP apps can order for you with a personal token.</p>
            <button onClick={connect}>Create a token</button>
          </>
        )}
      </section>
    </dialog>
  )
}
