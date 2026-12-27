import React, { useState } from 'react'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const DIETS = ['veg', 'nonveg', 'egg']

export default function Auth({ onAuth }) {
  const [mode, setMode] = useState('signup')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [city, setCity] = useState('Bengaluru')
  const [diet, setDiet] = useState('veg')
  const [allergens, setAllergens] = useState('')
  const [budget, setBudget] = useState(400)
  const [address, setAddress] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setError('')
    setBusy(true)
    try {
      const res =
        mode === 'signup'
          ? await fetch('/api/auth/signup', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                email,
                password,
                city,
                diet,
                budget: Number(budget) || 500,
                address: address || null,
                allergens: allergens.split(',').map((s) => s.trim()).filter(Boolean),
              }),
            })
          : await fetch('/api/auth/login', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ email, password }),
            })
      const d = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(d.detail || `Error ${res.status}`)
      onAuth(d.token)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="auth-wrap">
      <div className="auth-card">
        <h1>🧞 Genie</h1>
        <p className="muted">Twiggy's food-ordering agent. Say what you craving — it handles the rest.</p>
        <div className="auth-tabs">
          <button className={mode === 'signup' ? 'tab active' : 'tab'} onClick={() => setMode('signup')}>Sign up</button>
          <button className={mode === 'login' ? 'tab active' : 'tab'} onClick={() => setMode('login')}>Log in</button>
        </div>
        <form onSubmit={submit}>
          <label>Email</label>
          <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@example.com" />
          <label>Password</label>
          <input type="password" required value={password} onChange={(e) => setPassword(e.target.value)} placeholder="••••••••" />
          {mode === 'signup' && (
            <>
              <label>City</label>
              <select value={city} onChange={(e) => setCity(e.target.value)}>
                {CITIES.map((c) => <option key={c}>{c}</option>)}
              </select>
              <label>Diet</label>
              <select value={diet} onChange={(e) => setDiet(e.target.value)}>
                {DIETS.map((d) => <option key={d}>{d}</option>)}
              </select>
              <label>Allergens to avoid (comma separated)</label>
              <input value={allergens} onChange={(e) => setAllergens(e.target.value)} placeholder="peanut, dairy" />
              <label>Budget (₹)</label>
              <input type="number" min="0" value={budget} onChange={(e) => setBudget(e.target.value)} />
              <label>Delivery address (optional)</label>
              <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="Flat 42, MG Road" />
            </>
          )}
          {error && <div className="error">{error}</div>}
          <button className="btn primary wide" disabled={busy}>
            {busy ? '…' : mode === 'signup' ? 'Create account' : 'Log in'}
          </button>
        </form>
      </div>
    </div>
  )
}