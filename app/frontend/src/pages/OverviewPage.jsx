import React, { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import ScoreCards from '../components/ScoreCards.jsx'
import MapView from '../components/MapView.jsx'
import { BadgeChart, TierChart, IssueChart } from '../components/Charts.jsx'
import { fetchSummary, fetchDistributions, fetchMap } from '../api.js'
import { sevClass } from '../lib/format.js'

function Gauge({ value = 0 }) {
  const r = 56, c = 2 * Math.PI * r
  const pct = Math.max(0, Math.min(100, value))
  const col = sevClass(pct >= 70 ? 'good' : pct >= 50 ? 'warn' : 'bad')
  const stroke = col === 'good' ? '#22c55e' : col === 'warn' ? '#f59e0b' : '#ef4444'
  return (
    <div className="gauge">
      <svg width="132" height="132">
        <circle cx="66" cy="66" r={r} fill="none" stroke="#2a2d3a" strokeWidth="11" />
        <circle cx="66" cy="66" r={r} fill="none" stroke={stroke} strokeWidth="11"
                strokeLinecap="round" strokeDasharray={c}
                strokeDashoffset={c * (1 - pct / 100)}
                transform="rotate(-90 66 66)" style={{ transition: 'stroke-dashoffset .6s ease' }} />
      </svg>
      <div className="gauge__num">
        <div><b>{Math.round(pct)}</b><span>readiness</span></div>
      </div>
    </div>
  )
}

export default function OverviewPage() {
  const [summary, setSummary] = useState([])
  const [dist, setDist] = useState(null)
  const [map, setMap] = useState({ points: [] })
  const [err, setErr] = useState(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    Promise.all([fetchSummary(), fetchDistributions(), fetchMap()])
      .then(([s, d, m]) => { setSummary(s); setDist(d); setMap(m); setLoading(false) })
      .catch(e => { setErr(e.response?.data?.detail || e.message); setLoading(false) })
  }, [])

  if (loading) return <div className="page"><div className="spinner" /></div>
  if (err) return (
    <div className="page">
      <div className="errbox">
        <strong>Could not load readiness data.</strong>
        <p style={{ fontSize: 12, marginTop: 6 }}>{err}</p>
        <p style={{ fontSize: 12, marginTop: 4 }} className="muted">
          Run the local pipeline + <code>src.profile</code> + <code>src.issues</code>, then start the backend
          (or load the Delta tables via the notebooks).
        </p>
      </div>
    </div>
  )

  const score = summary.find(m => m.metric === 'readiness_score')?.value ?? 0
  const flagged = (map.states || []).reduce((a, s) => a + (s.n_flagged || 0), 0)

  return (
    <div className="page">
      {/* hero */}
      <div className="hero">
        <Gauge value={score} />
        <div>
          <div className="hero__q">What needs to be fixed before this dataset can be trusted for planning?</div>
          <div className="hero__sub">
            Every facility is profiled for completeness and contradictions. Records that would
            mislead a planner are flagged, ranked by leverage, and routed to human review.
          </div>
          <Link to="/review" className="btn btn--primary" style={{ display: 'inline-block', marginTop: 14 }}>
            Review {flagged.toLocaleString()}+ flagged records →
          </Link>
        </div>
      </div>

      {/* headline KPIs */}
      <ScoreCards metrics={summary} group="headline" />

      {/* charts */}
      <div className="row wrap" style={{ marginTop: 20 }}>
        {dist && <BadgeChart data={dist.badges} />}
        {dist && <TierChart data={dist.tiers} />}
        {dist && <IssueChart data={dist.issues} />}
      </div>

      {/* map (full width) */}
      <div className="col" style={{ marginTop: 20 }}>
        <div className="section-title" style={{ margin: '0 0 0 2px' }}>
          Where the unreliable records are
        </div>
        <MapView points={map.points} height={640} />
      </div>

      {/* secondary KPIs */}
      <div className="section-title" style={{ marginTop: 24 }}>Quality & completeness signals</div>
      <ScoreCards metrics={summary.filter(m => m.group !== 'headline')} />
    </div>
  )
}
