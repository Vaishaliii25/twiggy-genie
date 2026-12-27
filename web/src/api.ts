const TOKEN = 'twiggy-token'

export const session = {
  get: () => localStorage.getItem(TOKEN),
  set: (token: string) => localStorage.setItem(TOKEN, token),
  clear: () => localStorage.removeItem(TOKEN),
}

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code = '',
    public body: any = null,
  ) {
    super(message)
  }
}

async function send(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
  token = session.get(),
) {
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal,
      headers: {
        ...(body !== undefined && { 'Content-Type': 'application/json' }),
        ...(token && { Authorization: `Bearer ${token}` }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch (error) {
    if (signal?.aborted) throw error
    throw new ApiError("Can't reach Twiggy. Check your connection and try again.", 0)
  }
  if (response.ok) return response
  const problem = await response.json().catch(() => null)
  const invalid = Array.isArray(problem?.detail) ? problem.detail[0] : null
  const message =
    problem?.message ??
    (invalid && `${String(invalid.loc.at(-1))}: ${invalid.msg}`) ??
    'Something went wrong. Try again.'
  throw new ApiError(message, response.status, problem?.error, problem)
}

export async function api<T>(
  method: string,
  path: string,
  body?: unknown,
  token?: string,
): Promise<T> {
  const response = await send(method, path, body, undefined, token)
  return response.status === 204 ? (undefined as T) : response.json()
}

/** Read server-sent events with fetch, because EventSource can't send the token. */
export async function* stream<T>(
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
): AsyncGenerator<T> {
  const response = await send(method, path, body, signal)
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return
      buffer += value
      const events = buffer.split('\n\n')
      buffer = events.pop()!
      for (const event of events) if (event.startsWith('data: ')) yield JSON.parse(event.slice(6))
    }
  } finally {
    reader.cancel().catch(() => {})
  }
}
