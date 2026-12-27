import React, { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'

const STATUS_EMOJI = {
  PLACED: '📝',
  ACCEPTED: '✅',
  PREPARING: '🍳',
  OUT_FOR_DELIVERY: '🛵',
  DELIVERED: '🎉',
  CANCELLED: '❌',
}

export default function Orders() {
  const [orders, setOrders] = useState([])
  const [error, setError] = useState('')
  const [openId, setOpenId] = useState(null)
  const [busyId, setBusyId] = useState(null)

  const refresh = useCallback(() => {
    api('/api/orders')
      .then((d) => {
        setOrders(d.orders || [])
        setError('')
      })
      .catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    refresh()
    const t = setInterval(refresh, 20000) // orders advance via the simulator
    return () => clearInterval(t)
  }, [refresh])

  async function cancel(orderId) {
    setBusyId(orderId)
    try {
      await api(`/api/orders/${orderId}/cancel`, { method: 'POST' })
      refresh()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusyId(null)
    }
  }

  return (
    <div className="panel">
      <h2>📦 Orders</h2>
      {error && <div className="error">{error}</div>}
      {orders.length === 0 && !error && <p className="muted">No orders yet.</p>}
      {orders.map((o) => (
        <div key={o.order_id} className="order-card">
          <div className="order-row" onClick={() => setOpenId(openId === o.order_id ? null : o.order_id)}>
            <span>
              {STATUS_EMOJI[o.status] || '📦'} <b>{o.status}</b> · ₹{o.total}
            </span>
            <code className="muted">{o.order_id.slice(0, 8)}</code>
          </div>
          <div className="muted small">{o.placed_at ? new Date(o.placed_at).toLocaleString() : ''}</div>
          {openId === o.order_id && (
            <ul className="cart-items">
              {o.items.map((it) => (
                <li key={it.dish_id}>
                  <div>
                    <b>{it.name}</b>
                    <div className="muted">₹{it.unit_price} × {it.quantity}</div>
                  </div>
                </li>
              ))}
            </ul>
          )}
          {(o.status === 'PLACED' || o.status === 'ACCEPTED') && (
            <button className="btn ghost small" disabled={busyId === o.order_id} onClick={() => cancel(o.order_id)}>
              cancel order
            </button>
          )}
        </div>
      ))}
    </div>
  )
}