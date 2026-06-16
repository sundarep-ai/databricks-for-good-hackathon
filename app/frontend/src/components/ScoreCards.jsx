import React from 'react'
import { sevClass, num } from '../lib/format.js'

function Card({ m }) {
  const cls = sevClass(m.severity)
  const big = Math.abs(m.value) >= 1000 ? num(m.value) : (Number.isInteger(m.value) ? m.value : m.value)
  return (
    <div className={`scorecard scorecard--${cls}`}>
      <div className="scorecard__label">{m.label}</div>
      <div className="scorecard__value mono">
        {big}{m.unit && <span className="scorecard__unit">{m.unit}</span>}
      </div>
      <div className="scorecard__desc">{m.description}</div>
    </div>
  )
}

export default function ScoreCards({ metrics = [], group }) {
  const rows = group ? metrics.filter(m => m.group === group) : metrics
  return (
    <div className="scorecards">
      {rows.map(m => <Card key={m.metric} m={m} />)}
    </div>
  )
}
