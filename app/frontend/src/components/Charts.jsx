import React from 'react'
import {
  BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, Cell, CartesianGrid,
} from 'recharts'
import { issueMeta } from '../lib/format.js'

const BADGE_COLORS = {
  Verified: '#22c55e', Likely: '#84cc16', Claimed: '#f59e0b',
  Unsupported: '#64748b', Disputed: '#ef4444',
}
const TIER_COLORS = ['#64748b', '#f59e0b', '#84cc16', '#22c55e']

const tip = {
  contentStyle: { background: '#1a1d27', border: '1px solid #2a2d3a', borderRadius: 8, fontSize: 12 },
  labelStyle: { color: '#e2e8f0' }, itemStyle: { color: '#e2e8f0' },
}

function Panel({ title, children }) {
  return (
    <div className="card grow" style={{ minWidth: 280 }}>
      <div className="section-title" style={{ margin: '0 0 6px' }}>{title}</div>
      <ResponsiveContainer width="100%" height={186}>{children}</ResponsiveContainer>
    </div>
  )
}

export function BadgeChart({ data = [] }) {
  return (
    <Panel title="Trust badge distribution (claims)">
      <BarChart data={data} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#2a2d3a" vertical={false} />
        <XAxis dataKey="badge" tick={{ fill: '#8892a4', fontSize: 11 }} axisLine={{ stroke: '#2a2d3a' }} />
        <YAxis tick={{ fill: '#8892a4', fontSize: 11 }} axisLine={{ stroke: '#2a2d3a' }} />
        <Tooltip {...tip} cursor={{ fill: '#ffffff08' }} />
        <Bar dataKey="n" radius={[4, 4, 0, 0]}>
          {data.map((d) => <Cell key={d.badge} fill={BADGE_COLORS[d.badge] || '#6366f1'} />)}
        </Bar>
      </BarChart>
    </Panel>
  )
}

export function TierChart({ data = [] }) {
  return (
    <Panel title="Evidence tier (0 = no supporting text)">
      <BarChart data={data} margin={{ top: 4, right: 8, left: -18, bottom: 0 }}>
        <CartesianGrid strokeDasharray="3 3" stroke="#2a2d3a" vertical={false} />
        <XAxis dataKey="tier" tick={{ fill: '#8892a4', fontSize: 11 }} axisLine={{ stroke: '#2a2d3a' }} />
        <YAxis tick={{ fill: '#8892a4', fontSize: 11 }} axisLine={{ stroke: '#2a2d3a' }} />
        <Tooltip {...tip} cursor={{ fill: '#ffffff08' }}
                 formatter={(v) => [v.toLocaleString(), 'claims']}
                 labelFormatter={(t) => `tier ${t}`} />
        <Bar dataKey="n" radius={[4, 4, 0, 0]}>
          {data.map((d) => <Cell key={d.tier} fill={TIER_COLORS[d.tier] || '#6366f1'} />)}
        </Bar>
      </BarChart>
    </Panel>
  )
}

export function IssueChart({ data = [] }) {
  const rows = data.map(d => ({ ...d, label: issueMeta(d.issue_type).label, color: issueMeta(d.issue_type).color }))
  return (
    <Panel title="Flagged issues by type (facilities)">
      <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 12, left: 36, bottom: 0 }}>
        <XAxis type="number" tick={{ fill: '#8892a4', fontSize: 11 }} axisLine={{ stroke: '#2a2d3a' }} />
        <YAxis type="category" dataKey="label" width={92}
               tick={{ fill: '#cbd5e1', fontSize: 11 }} axisLine={false} tickLine={false} />
        <Tooltip {...tip} cursor={{ fill: '#ffffff08' }}
                 formatter={(v, n, p) => [`${v.toLocaleString()} facilities · ~${p.payload.avg_reach} claims each`, '']} />
        <Bar dataKey="n" radius={[0, 4, 4, 0]}>
          {rows.map((d) => <Cell key={d.issue_type} fill={d.color} />)}
        </Bar>
      </BarChart>
    </Panel>
  )
}
