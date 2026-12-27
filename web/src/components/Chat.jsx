import React, { useEffect, useRef, useState } from 'react'
import { api, streamChat } from '../api.js'

const SUGGESTIONS = [
  'Something spicy under ₹300, no peanuts, I\'m vegetarian',
  'Show me biryani options in my city',
  'What\'s in my cart?',
]

let threadId = sessionStorage.getItem('twiggy_thread')
if (!threadId) {
  threadId = 'web-' + Math.random().toString(36).slice(2, 10)
  sessionStorage.setItem('twiggy_thread', threadId)
}

export default function Chat({ onProfileChange }) {
  const [messages, setMessages] = useState([
    { role: 'genie', text: 'Hi! I\'m Genie 🧞 Tell me what you\'d like to eat — I\'ll find it, build your cart, and only order after you say yes.' },
  ])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const listRef = useRef(null)

  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: 'smooth' })
  }, [messages])

  function upsertLastAssistant(mutate) {
    setMessages((msgs) => {
      const next = [...msgs]
      const last = next[next.length - 1]
      if (last.role === 'genie') next[next.length - 1] = mutate(last)
      else next.push(mutate({ role: 'genie', text: '', tools: [] }))
      return next
    })
  }

  async function send(text) {
    const message = (text ?? input).trim()
    if (!message || busy) return
    setInput('')
    setBusy(true)
    setMessages((m) => [...m, { role: 'user', text: message }])
    setMessages((m) => [...m, { role: 'genie', text: '', tools: [], streaming: true }])
    try {
      await streamChat(message, threadId, (ev) => {
        if (ev.type === 'tool_call') {
          upsertLastAssistant((a) => ({ ...a, tools: [...(a.tools || []), { name: ev.name, args: ev.args, running: true }] }))
        } else if (ev.type === 'tool_result') {
          upsertLastAssistant((a) => {
            const tools = [...(a.tools || [])]
            for (let i = tools.length - 1; i >= 0; i--) {
              if (tools[i].name === ev.name && tools[i].running) {
                tools[i] = { ...tools[i], running: false, ok: ev.ok, summary: ev.summary }
                break
              }
            }
            return { ...a, tools }
          })
        } else if (ev.type === 'reply') {
          upsertLastAssistant((a) => ({ ...a, text: ev.text }))
        } else if (ev.type === 'placed_order') {
          upsertLastAssistant((a) => ({ ...a, placed: ev.order }))
        } else if (ev.type === 'error') {
          upsertLastAssistant((a) => ({ ...a, text: `⚠️ ${ev.detail}` }))
        } else if (ev.type === 'done') {
          upsertLastAssistant((a) => ({
            ...a,
            text: ev.reply || a.text,
            pending: ev.pending_confirmation || null,
            placed: ev.placed_order || a.placed || null,
            streaming: false,
          }))
          if (onProfileChange) onProfileChange()
        }
      })
    } catch (err) {
      upsertLastAssistant((a) => ({ ...a, text: `⚠️ ${err.message}`, streaming: false }))
    } finally {
      setMessages((m) => m.map((x) => ({ ...x, streaming: false })))
      setBusy(false)
      window.dispatchEvent(new Event('cart-refresh'))
    }
  }

  const last = messages[messages.length - 1]
  const showConfirm =
    !busy && last && last.role === 'genie' && last.pending && !last.placed

  return (
    <div className="chat">
      <div className="messages" ref={listRef}>
        {messages.map((m, i) => (
          <div key={i} className={`msg ${m.role}`}>
            {m.tools && m.tools.length > 0 && (
              <div className="trace">
                {m.tools.map((t, j) => (
                  <span key={j} className={`tool-chip ${t.running ? 'running' : t.ok ? 'ok' : 'err'}`}>
                    {t.running ? '⏳' : t.ok ? '✓' : '✗'} {t.name}
                    <code>{JSON.stringify(t.args)}</code>
                    {!t.running && t.summary && <em>{t.summary.slice(0, 90)}</em>}
                  </span>
                ))}
              </div>
            )}
            {m.text && <div className="bubble">{m.text}</div>}
            {m.placed && (
              <div className="order-card placed">
                🎉 Order <code>{m.placed.order_id}</code> · {m.placed.status} · ₹{m.placed.total}
              </div>
            )}
            {showConfirm && i === messages.length - 1 && (
              <div className="confirm-card">
                <div>Preview ready — total <b>₹{last.pending.total}</b>
                  {last.pending.high_value && <span className="hv"> above ₹2,000 — two yeses needed</span>}
                </div>
                <div className="confirm-buttons">
                  <button className="btn primary" disabled={busy} onClick={() => send('yes')}>✓ Yes, order it</button>
                  <button className="btn ghost" disabled={busy} onClick={() => send('no')}>✗ No</button>
                </div>
              </div>
            )}
            {m.streaming && !m.text && !(m.tools && m.tools.length) && <div className="bubble typing">…</div>}
          </div>
        ))}
      </div>

      {messages.length <= 1 && (
        <div className="suggestions">
          {SUGGESTIONS.map((s) => (
            <button key={s} className="chip clickable" onClick={() => send(s)}>{s}</button>
          ))}
        </div>
      )}

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault()
          send()
        }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Tell Genie what you want to eat…"
          disabled={busy}
        />
        <button className="btn primary" disabled={busy || !input.trim()}>{busy ? '…' : 'Send'}</button>
      </form>
    </div>
  )
}