import React from 'react'
import { issueMeta } from '../lib/format.js'

export default function FilterBar({ meta, filters, setFilters, total }) {
  const set = (k, v) => setFilters(f => ({ ...f, [k]: v, offset: 0 }))
  const toggleIssue = (t) => set('issue_type', filters.issue_type === t ? '' : t)

  return (
    <div>
      <div className="filters">
        <input style={{ width: 220 }} placeholder="Search facility name…"
               value={filters.search} onChange={e => set('search', e.target.value)} />

        <div className="field">
          <label>State</label>
          <select value={filters.state} onChange={e => set('state', e.target.value)}>
            <option value="">All states</option>
            {(meta?.states || []).map(s => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>

        <div className="field">
          <label>Severity</label>
          <select value={filters.severity} onChange={e => set('severity', e.target.value)}>
            <option value="">Any</option>
            <option value="high">High</option>
            <option value="med">Medium</option>
            <option value="low">Low</option>
          </select>
        </div>

        <div className="field">
          <label>Status</label>
          <div style={{ display: 'flex', gap: 6 }}>
            {['all', 'pending', 'partial', 'complete'].map(s => (
              <button key={s} className={'chip' + (filters.status === s ? ' active' : '')}
                      onClick={() => set('status', s)}>{s}</button>
            ))}
          </div>
        </div>

        <div style={{ marginLeft: 'auto', alignSelf: 'flex-end' }} className="muted mono">
          {total?.toLocaleString()} records
        </div>
      </div>

      <div className="filters" style={{ marginBottom: 16 }}>
        <button className={'chip' + (filters.issue_type === '' ? ' active' : '')}
                onClick={() => set('issue_type', '')}>All issues</button>
        {(meta?.issue_types || []).map(t => {
          const m = issueMeta(t)
          return (
            <button key={t} className={'chip' + (filters.issue_type === t ? ' active' : '')}
                    onClick={() => toggleIssue(t)}>
              {m.icon} {m.label}
            </button>
          )
        })}
      </div>
    </div>
  )
}
