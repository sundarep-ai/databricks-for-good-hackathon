import React, { useState } from 'react'
import { DECISION_META, issueMeta } from '../lib/format.js'
import { postDecision } from '../api.js'
import { useReviewer } from '../context/ReviewerContext.jsx'

export default function DecisionForm({ uid, name, issues = [], onSaved }) {
  const { reviewer } = useReviewer()
  const issueTypes = [...new Set(issues.map(i => i.issue_type))]
  const [decision, setDecision] = useState('')
  const [scope, setScope] = useState('overall')
  const [note, setNote] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [err, setErr] = useState(null)

  const submit = async () => {
    if (!decision) return
    setSaving(true); setErr(null)
    try {
      await postDecision({
        unique_id: uid, facility_name: name,
        issue_type: scope === 'overall' ? null : scope,
        decision, note, reviewer: reviewer || 'anonymous',
      })
      setSaved(true); setNote(''); setDecision('')
      onSaved && onSaved()
      setTimeout(() => setSaved(false), 2500)
    } catch (e) {
      setErr(e.response?.data?.detail || e.message)
    } finally { setSaving(false) }
  }

  return (
    <div className="decision">
      <div className="section-title" style={{ margin: 0 }}>Reviewer decision</div>

      <div className="decision__opts">
        {Object.entries(DECISION_META).map(([k, v]) => (
          <button key={k} title={v.hint}
                  className={'chip' + (decision === k ? ' active' : '')}
                  onClick={() => setDecision(k)}>{v.label}</button>
        ))}
      </div>

      {issueTypes.length > 0 && (
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, margin: '6px 0' }}>
          <span className="faint" style={{ fontSize: 12 }}>applies to</span>
          <select value={scope} onChange={e => setScope(e.target.value)}>
            <option value="overall">whole record</option>
            {issueTypes.map(t => <option key={t} value={t}>{issueMeta(t).label}</option>)}
          </select>
        </div>
      )}

      <textarea placeholder="Note for downstream (what's wrong / what to do)…"
                value={note} onChange={e => setNote(e.target.value)} />

      <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginTop: 8 }}>
        <button className="btn btn--primary" disabled={!decision || saving} onClick={submit}>
          {saving ? 'Saving…' : 'Save decision'}
        </button>
        {!reviewer && <span className="faint" style={{ fontSize: 12 }}>set your name in the top bar</span>}
        {saved && <span className="decision__saved">✓ saved for downstream</span>}
        {err && <span style={{ color: 'var(--bad)', fontSize: 12 }}>{err}</span>}
      </div>
    </div>
  )
}
