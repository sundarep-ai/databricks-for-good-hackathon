import React, { useEffect, useState } from 'react'
import { NavLink } from 'react-router-dom'
import { useReviewer } from '../context/ReviewerContext.jsx'
import { fetchHealth } from '../api.js'

export default function TopNav() {
  const { reviewer, setReviewer } = useReviewer()
  const [health, setHealth] = useState(null)

  useEffect(() => { fetchHealth().then(setHealth).catch(() => {}) }, [])

  return (
    <nav className="nav">
      <div className="nav__brand">
        <div className="nav__logo">🩺</div>
        <div>
          <div className="nav__title">Data Readiness Desk</div>
          <div className="nav__sub">Track 4 · facility dataset review</div>
        </div>
      </div>

      <div className="nav__links">
        <NavLink to="/" end className={({ isActive }) => 'nav__link' + (isActive ? ' active' : '')}>
          Overview
        </NavLink>
        <NavLink to="/review" className={({ isActive }) => 'nav__link' + (isActive ? ' active' : '')}>
          Review Queue
        </NavLink>
      </div>

      <div className="nav__right">
        {health && (
          <span className="pill pill--neutral" title={`catalog ${health.catalog}.${health.schema}`}>
            <span className="dot" style={{ background: health.backend === 'mock' ? 'var(--warn)' : 'var(--good)' }} />
            {{ lakebase: 'Lakebase', sql: 'Delta' }[health.backend] || 'local'}
          </span>
        )}
        <div className="nav__reviewer">
          <span className="faint" style={{ fontSize: 12 }}>reviewer</span>
          <input value={reviewer} placeholder="your name"
                 onChange={e => setReviewer(e.target.value)} />
        </div>
      </div>
    </nav>
  )
}
