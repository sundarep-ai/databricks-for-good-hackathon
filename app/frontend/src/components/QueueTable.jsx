import React from 'react'
import { issueMeta, fixed, sevClass } from '../lib/format.js'

export default function QueueTable({ rows = [], selected, onSelect }) {
  if (!rows.length) return <div className="card empty">No records match these filters.</div>
  return (
    <div className="card card--pad0 queue-wrap">
      <table className="table">
        <thead>
          <tr>
            <th>Facility</th>
            <th>Primary issue</th>
            <th style={{ textAlign: 'right' }}>Claims</th>
            <th style={{ textAlign: 'right' }}>Disp.</th>
            <th style={{ textAlign: 'right' }}>Coh.</th>
            <th>Leverage</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => {
            const m = issueMeta(r.primary_issue)
            const st = r.decision_status || (r.decision ? 'complete' : 'pending')
            const cls = (selected === r.unique_id ? ' selected' : '') + (st !== 'pending' ? ' decided' : '')
            const stTxt = st === 'complete' ? ` · ✓ ${r.decision || 'done'}`
              : st === 'partial' ? ` · ◑ ${r.n_decided || ''}/${r.n_issues} decided` : ''
            return (
              <tr key={r.unique_id} className={cls} onClick={() => onSelect(r.unique_id)}>
                <td>
                  <div style={{ fontWeight: 600 }}>{r.name}</div>
                  <div className="faint" style={{ fontSize: 11.5 }}>
                    {r.state}{r.n_issues > 1 ? ` · ${r.n_issues} issues` : ''}
                    {stTxt}
                  </div>
                </td>
                <td><span className={`pill pill--${sevClass(r.severity_max)}`}>{m.icon} {m.label}</span></td>
                <td className="mono" style={{ textAlign: 'right' }}>{r.n_claims}</td>
                <td className="mono" style={{ textAlign: 'right', color: r.n_disputed ? 'var(--bad)' : 'var(--muted)' }}>
                  {r.n_disputed || '—'}
                </td>
                <td className="mono" style={{ textAlign: 'right' }}>{fixed(r.coherence)}</td>
                <td>
                  <div className="lev">
                    <div className="lev__bar"><div className="lev__fill" style={{ width: `${r.leverage}%` }} /></div>
                    <span className="mono faint">{fixed(r.leverage, 0)}</span>
                  </div>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
