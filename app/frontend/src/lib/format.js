// Display helpers + shared metadata for issue types / decisions.

export const ISSUE_META = {
  merged_record:   { label: 'Merged record',    cat: 'Contradiction', color: '#ef4444', icon: '⛓' },
  geo_conflict:    { label: 'Geo conflict',      cat: 'Contradiction', color: '#f97316', icon: '📍' },
  disputed_claims: { label: 'Disputed claims',   cat: 'Suspicious',    color: '#e11d48', icon: '⚠' },
  sparse_evidence: { label: 'Sparse evidence',   cat: 'Sparse field',  color: '#f59e0b', icon: '◌' },
  missing_geo:     { label: 'Missing coords',    cat: 'Sparse field',  color: '#eab308', icon: '🛰' },
  future_date:     { label: 'Corrupted date',    cat: 'Quality',       color: '#a855f7', icon: '⏱' },
  offtopic_source: { label: 'Off-topic source',  cat: 'Quality',       color: '#8b5cf6', icon: '🔗' },
}

export const issueMeta = (t) => ISSUE_META[t] || { label: t, cat: 'Other', color: '#64748b', icon: '•' }

export const DECISION_META = {
  accept:      { label: 'Accept',       hint: 'Record is trustworthy as-is' },
  reject:      { label: 'Reject',       hint: 'Drop / quarantine this record' },
  needs_split: { label: 'Needs split',  hint: 'Merged — separate into real facilities' },
  fix_field:   { label: 'Fix field',    hint: 'Correct a specific field (geo/date/…)' },
  defer:       { label: 'Defer',        hint: 'Revisit later / needs more info' },
}

export const sevClass = (s) => (s === 'high' || s === 'bad') ? 'bad'
  : (s === 'med' || s === 'warn') ? 'warn' : 'good'

export const sevColor = (s) => sevClass(s) === 'bad' ? 'var(--bad)'
  : sevClass(s) === 'warn' ? 'var(--warn)' : 'var(--good)'

export const num = (v) => v == null ? '—'
  : Number(v).toLocaleString(undefined, { maximumFractionDigits: 0 })

export const fixed = (v, d = 2) => v == null || isNaN(v) ? '—' : Number(v).toFixed(d)

export function fmtDate(s) {
  if (!s) return '—'
  try { return new Date(s).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' }) }
  catch { return s }
}

// parse a stringified python/JSON list (specialties/procedure/equipment cells)
export function parseList(x) {
  if (Array.isArray(x)) return x
  if (x == null) return []
  const s = String(x).trim()
  if (!s || ['nan', 'none', 'null', '[]'].includes(s.toLowerCase())) return []
  try { const v = JSON.parse(s); return Array.isArray(v) ? v : [v] } catch {}
  try { const v = JSON.parse(s.replace(/'/g, '"')); return Array.isArray(v) ? v : [v] } catch {}
  return [s]
}
