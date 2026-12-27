// Tiny API helper: JWT in localStorage, JSON fetch, and an SSE stream reader for chat.

export function getToken() {
  return localStorage.getItem('twiggy_token')
}
export function setToken(t) {
  if (t) localStorage.setItem('twiggy_token', t)
  else localStorage.removeItem('twiggy_token')
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail || `HTTP ${status}`)
    this.status = status
  }
}

export async function api(path, { method = 'GET', body } = {}) {
  const headers = { 'Content-Type': 'application/json' }
  const t = getToken()
  if (t) headers.Authorization = `Bearer ${t}`
  const r = await fetch(path, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (r.status === 401) {
    setToken(null)
    throw new ApiError(401, 'Please log in again')
  }
  if (!r.ok) {
    const d = await r.json().catch(() => ({}))
    throw new ApiError(r.status, d.detail || `HTTP ${r.status}`)
  }
  return r.json()
}

// POST /api/chat/stream and parse Server-Sent Events from the response body.
export async function streamChat(message, threadId, onEvent) {
  const r = await fetch('/api/chat/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${getToken()}` },
    body: JSON.stringify({ message, thread_id: threadId }),
  })
  if (!r.ok || !r.body) {
    const d = await r.json().catch(() => ({}))
    throw new ApiError(r.status, d.detail || 'Chat stream failed')
  }
  const reader = r.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let sep
    while ((sep = buf.indexOf('\n\n')) >= 0) {
      const chunk = buf.slice(0, sep)
      buf = buf.slice(sep + 2)
      for (const line of chunk.split('\n')) {
        if (line.startsWith('data: ')) {
          try {
            onEvent(JSON.parse(line.slice(6)))
          } catch {
            /* ignore partial/invalid frames */
          }
        }
      }
    }
  }
}