import React from 'react'
import { sevColor } from '../lib/format.js'

export default function ColumnProfile({ columns = [] }) {
  return (
    <div className="card">
      <div className="section-title" style={{ margin: '0 0 12px' }}>
        Field completeness — what's missing before this is plannable
      </div>
      <div className="col" style={{ gap: 10 }}>
        {columns.map(c => {
          const pct = Math.round((c.fill_rate ?? 0) * 100)
          return (
            <div key={c.column}>
              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, marginBottom: 3 }}>
                <span>{c.label} <span className="faint">· {c.group}</span></span>
                <span className="mono" style={{ color: sevColor(c.severity) }}>
                  {pct}% filled
                  <span className="faint"> · {c.missing_pct}% missing</span>
                </span>
              </div>
              <div className="bar-track">
                <div className="bar-fill" style={{ width: `${pct}%`, background: sevColor(c.severity) }} />
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}
