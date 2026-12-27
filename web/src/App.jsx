import React, { useEffect, useState } from 'react'
import { api, getToken, setToken } from './api.js'
import Auth from './components/Auth.jsx'
import Chat from './components/Chat.jsx'
import Cart from './components/Cart.jsx'
import Orders from './components/Orders.jsx'
import Profile from './components/Profile.jsx'

export default function App() {
  const [token, setTok] = useState(getToken())
  const [profile, setProfile] = useState(null)
  const [showProfile, setShowProfile] = useState(false)
  const [tab, setTab] = useState('chat') // mobile: chat | cart | orders

  useEffect(() => {
    if (token) {
      api('/api/me')
        .then((d) => setProfile(d.profile))
        .catch(() => {})
    }
  }, [token])

  function onAuth(newToken) {
    setToken(newToken)
    setTok(newToken)
  }

  function logout() {
    setToken(null)
    setTok(null)
    setProfile(null)
  }

  if (!token) return <Auth onAuth={onAuth} />

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">🧞 <b>Genie</b> <span className="muted">by Twiggy</span></div>
        <div className="topbar-right">
          {profile && (
            <span className="chip" title="Your profile">
              {profile.city || '?'} · {profile.diet} · ₹{profile.default_budget}
            </span>
          )}
          <button className="btn ghost" onClick={() => setShowProfile(true)}>Profile</button>
          <button className="btn ghost" onClick={logout}>Log out</button>
        </div>
      </header>

      <nav className="tabs mobile-only">
        {['chat', 'cart', 'orders'].map((t) => (
          <button key={t} className={tab === t ? 'tab active' : 'tab'} onClick={() => setTab(t)}>
            {t === 'chat' ? '💬 Chat' : t === 'cart' ? '🛒 Cart' : '📦 Orders'}
          </button>
        ))}
      </nav>

      <main className="layout">
        <section className={'pane chat-pane ' + (tab === 'chat' ? 'show' : '')}>
          <Chat profile={profile} onProfileChange={() => api('/api/me').then((d) => setProfile(d.profile)).catch(() => {})} />
        </section>
        <aside className={'pane side-pane ' + (tab === 'cart' ? 'show' : '')}>
          <Cart onMaybeProfileChange={() => {}} />
          <Orders />
        </aside>
      </main>

      {showProfile && (
        <Profile
          profile={profile}
          onClose={() => setShowProfile(false)}
          onSaved={(p) => {
            setProfile(p)
            setShowProfile(false)
          }}
        />
      )}
    </div>
  )
}