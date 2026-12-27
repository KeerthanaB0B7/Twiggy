import React, { useCallback, useEffect, useState } from 'react'
import { api } from '../api.js'

export default function Cart() {
  const [cart, setCart] = useState(null)
  const [error, setError] = useState('')
  const [busyDish, setBusyDish] = useState(null)

  const refresh = useCallback(() => {
    api('/api/cart')
      .then((d) => {
        setCart(d)
        setError('')
      })
      .catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    refresh()
    window.addEventListener('cart-refresh', refresh)
    const t = setInterval(refresh, 15000) // keep the panel live while the agent works
    return () => {
      window.removeEventListener('cart-refresh', refresh)
      clearInterval(t)
    }
  }, [refresh])

  async function remove(dishId) {
    setBusyDish(dishId)
    try {
      await api('/api/cart/items', { method: 'POST', body: { dish_id: dishId, quantity: 0 } })
      refresh()
    } catch (e) {
      setError(e.message)
    } finally {
      setBusyDish(null)
    }
  }

  return (
    <div className="panel">
      <h2>🛒 Cart</h2>
      {error && <div className="error">{error}</div>}
      {!cart && !error && <p className="muted">Loading…</p>}
      {cart && cart.item_count === 0 && <p className="muted">Empty — ask Genie to add something!</p>}
      {cart && cart.item_count > 0 && (
        <>
          <div className="cart-restaurant">from {cart.restaurant_id}</div>
          <ul className="cart-items">
            {cart.items.map((it) => (
              <li key={it.dish_id}>
                <div>
                  <b>{it.name}</b>
                  <div className="muted">₹{it.unit_price} × {it.quantity} = ₹{it.line_total}</div>
                </div>
                <button className="btn ghost small" disabled={busyDish === it.dish_id} onClick={() => remove(it.dish_id)}>
                  remove
                </button>
              </li>
            ))}
          </ul>
          <div className={'cart-total' + (cart.over_profile_budget ? ' over' : '')}>
            Total: ₹{cart.total}
            {cart.over_profile_budget && <span className="hv"> over your budget (₹{cart.profile_budget})</span>}
          </div>
        </>
      )}
    </div>
  )
}