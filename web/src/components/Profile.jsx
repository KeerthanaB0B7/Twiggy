import React, { useState } from 'react'
import { api } from '../api.js'

const CITIES = ['Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const DIETS = ['veg', 'nonveg', 'egg']

export default function Profile({ profile, onClose, onSaved }) {
  const [city, setCity] = useState(profile?.city || '')
  const [diet, setDiet] = useState(profile?.diet || 'veg')
  const [allergens, setAllergens] = useState((profile?.allergens || []).join(', '))
  const [budget, setBudget] = useState(profile?.default_budget ?? 500)
  const [address, setAddress] = useState(profile?.address || '')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function save(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const d = await api('/api/me', {
        method: 'PATCH',
        body: {
          city: city || null,
          diet,
          allergens: allergens.split(',').map((s) => s.trim()).filter(Boolean),
          budget: Number(budget),
          address: address || null,
        },
      })
      onSaved(d.profile)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h2>Your profile</h2>
        <p className="muted small">Genie uses this for diet, allergen and budget guardrails.</p>
        <form onSubmit={save}>
          <label>City</label>
          <select value={city} onChange={(e) => setCity(e.target.value)}>
            <option value="">(choose)</option>
            {CITIES.map((c) => <option key={c}>{c}</option>)}
          </select>
          <label>Diet</label>
          <select value={diet} onChange={(e) => setDiet(e.target.value)}>
            {DIETS.map((d) => <option key={d}>{d}</option>)}
          </select>
          <label>Allergens to avoid (comma separated)</label>
          <input value={allergens} onChange={(e) => setAllergens(e.target.value)} placeholder="peanut, dairy" />
          <label>Default budget (₹)</label>
          <input type="number" min="0" value={budget} onChange={(e) => setBudget(e.target.value)} />
          <label>Delivery address</label>
          <input value={address} onChange={(e) => setAddress(e.target.value)} />
          {error && <div className="error">{error}</div>}
          <div className="modal-buttons">
            <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
            <button className="btn primary" disabled={busy}>{busy ? '…' : 'Save'}</button>
          </div>
        </form>
      </div>
    </div>
  )
}