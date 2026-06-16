import React, { useEffect, useState } from 'react'
import MapView from './MapView.jsx'
import DecisionForm from './DecisionForm.jsx'
import { fetchFacility } from '../api.js'
import { issueMeta, sevClass, fixed, fmtDate, parseList } from '../lib/format.js'

const F = (fac, k) => (fac && fac[k] != null && String(fac[k]).trim() !== '' && String(fac[k]).toLowerCase() !== 'nan') ? fac[k] : null

function ClaimRow({ c }) {
  return (
    <div className="claim-row">
      <div className="claim-row__top">
        <span style={{ fontWeight: 600 }}>{c.specialty}</span>
        <span className={`badge badge--${c.badge}`}>{c.badge}</span>
        <span className="faint mono" style={{ fontSize: 11 }}>tier {c.tier} · trust {fixed(c.trust)}</span>
        {c.same_facility === false && <span className="pill pill--bad" style={{ fontSize: 10 }}>other facility</span>}
      </div>
      {c.citations?.length > 0 && <div className="claim-row__cite">“{c.citations[0]}”</div>}
    </div>
  )
}

export default function FacilityDetail({ uid, onDecision }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState(null)
  const [showAllClaims, setShowAllClaims] = useState(false)

  const load = () => {
    setLoading(true)
    fetchFacility(uid)
      .then(d => { setData(d); setLoading(false) })
      .catch(e => { setErr(e.response?.data?.detail || e.message); setLoading(false) })
  }
  useEffect(() => { setShowAllClaims(false); load() }, [uid])

  if (loading) return <div className="card detail"><div className="spinner" /></div>
  if (err) return <div className="card detail errbox">{err}</div>
  if (!data) return null

  const { facility: fac, queue: q, issues, claims, decisions } = data
  const name = fac?.name || q?.name || uid
  const lat = q?.lat ?? F(fac, 'lat'), lng = q?.lng ?? F(fac, 'lon')
  const hasGeo = lat != null && lng != null
  const shownClaims = showAllClaims ? claims : claims.slice(0, 8)
  const states = [F(fac, 's_coord'), F(fac, 's_pin'), F(fac, 's_addr')].filter(Boolean)

  return (
    <div className="card detail col" style={{ gap: 14 }}>
      <div className="detail__head">
        <div>
          <div className="detail__name">{name}</div>
          <div className="muted" style={{ fontSize: 12.5 }}>
            {F(fac, 'address_city') || q?.state || '—'}
            {q && <> · coherence <b className="mono">{fixed(q.coherence)}</b> · leverage <b className="mono">{fixed(q.leverage, 0)}</b></>}
          </div>
        </div>
        {q && <span className={`pill pill--${sevClass(q.severity_max)}`}>{issueMeta(q.primary_issue).label}</span>}
      </div>

      {/* key fields */}
      <dl className="kv">
        <dt>State (pincode)</dt><dd>{F(fac, 'pincode') || '—'} · {F(fac, 'address_stateOrRegion') || '—'}</dd>
        <dt>Coordinates</dt><dd>{hasGeo ? `${fixed(lat, 3)}, ${fixed(lng, 3)}` : '— (missing)'}</dd>
        <dt>Last updated</dt><dd>{F(fac, 'recency_date') || '—'}</dd>
        <dt>Doctors / beds</dt><dd>{F(fac, 'numberDoctors_n') || '—'} / {F(fac, 'capacity_n') || '—'}</dd>
        <dt>Specialties</dt><dd>{parseList(fac?.specialties).slice(0, 8).join(', ') || '—'}</dd>
      </dl>

      {hasGeo && (
        <MapView single selectable={false} height={180} zoom={11}
                 center={[Number(lat), Number(lng)]}
                 points={[{ unique_id: uid, name, state: q?.state, lat: Number(lat), lng: Number(lng),
                            primary_issue: q?.primary_issue, coherence: q?.coherence, leverage: q?.leverage, n_disputed: q?.n_disputed }]} />
      )}

      {/* issues */}
      <div>
        <div className="section-title" style={{ margin: '2px 0 8px' }}>Why it's flagged</div>
        {issues.map((it, i) => (
          <div className="issue-item" key={i}>
            <div className="issue-item__top">
              <span className={`pill pill--${sevClass(it.severity)}`}>{issueMeta(it.issue_type).icon} {issueMeta(it.issue_type).label}</span>
              <span className="faint" style={{ fontSize: 11 }}>{it.n_claims_affected} claims affected</span>
            </div>
            <div className="issue-item__detail">{it.detail}</div>
            {it.evidence_snippet && <div className="snippet">“{it.evidence_snippet}”</div>}
            {it.suggested_action && <div className="issue-item__action">→ {it.suggested_action}</div>}
          </div>
        ))}
        {states.length > 1 && (
          <div className="faint" style={{ fontSize: 11.5, marginTop: 2 }}>
            states seen across fields: {states.join(' · ')}
          </div>
        )}
      </div>

      {/* claims / evidence */}
      <div>
        <div className="section-title" style={{ margin: '2px 0 4px' }}>
          Claims &amp; evidence ({claims.length})
        </div>
        {shownClaims.map((c, i) => <ClaimRow key={i} c={c} />)}
        {claims.length > 8 && (
          <button className="btn btn--ghost btn--sm" style={{ marginTop: 8 }}
                  onClick={() => setShowAllClaims(v => !v)}>
            {showAllClaims ? 'Show fewer' : `Show all ${claims.length} claims`}
          </button>
        )}
      </div>

      {/* decision */}
      <DecisionForm uid={uid} name={name} issues={issues}
                    onSaved={() => { load(); onDecision && onDecision() }} />

      {decisions.length > 0 && (
        <div>
          <div className="section-title" style={{ margin: '2px 0 4px' }}>Decision history</div>
          {decisions.map(d => (
            <div className="history-item" key={d.decision_id}>
              <b>{d.decision}</b>
              {d.issue_type && <span className="faint"> · {issueMeta(d.issue_type).label}</span>}
              <span className="faint"> · {d.reviewer} · {fmtDate(d.decided_at)}</span>
              {d.note && <div className="muted" style={{ marginTop: 2 }}>{d.note}</div>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
