import React, { useEffect, useRef, useState } from 'react'
import { streamChat, fetchChatHealth } from '../api.js'

const SUGGESTIONS = [
  'Which states have the most flagged facilities?',
  'Show the top 5 facilities by review leverage',
  'How many claims are disputed vs verified?',
  'What are the WHO guidelines for dialysis capacity in India?',
]

// One assistant turn accumulates tool activity as it streams in.
function blankTurn() {
  return { role: 'assistant', content: '', steps: [], genie: [], sources: [], error: null, pending: true }
}

function ToolActivity({ turn }) {
  if (!turn.steps.length && !turn.genie.length && !turn.sources.length) return null
  return (
    <div className="chat__activity">
      {turn.steps.map((s, i) => (
        <div key={i} className={'chat__step' + (s.done ? ' done' : '')}>
          <span className="chat__step-ic">{s.done ? '✓' : '⋯'}</span>{s.text}
        </div>
      ))}
      {turn.genie.map((g, i) => (
        <details key={'g' + i} className="chat__genie">
          <summary>🧞 Genie · {g.row_count != null ? `${g.row_count} rows` : 'query'}</summary>
          {g.sql && <pre className="chat__sql">{g.sql}</pre>}
          {g.columns?.length > 0 && g.rows?.length > 0 && (
            <div className="chat__tbl-wrap">
              <table className="chat__tbl">
                <thead><tr>{g.columns.map((c, j) => <th key={j}>{c}</th>)}</tr></thead>
                <tbody>
                  {g.rows.slice(0, 8).map((r, ri) => (
                    <tr key={ri}>{r.map((v, ci) => <td key={ci}>{String(v)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </details>
      ))}
      {turn.sources.length > 0 && (
        <div className="chat__sources">
          {turn.sources.map((s, i) => (
            <a key={i} href={s.url} target="_blank" rel="noreferrer" className="chat__source">
              🔗 {s.title || s.url}
            </a>
          ))}
        </div>
      )}
    </div>
  )
}

export default function ChatDock() {
  const [open, setOpen] = useState(() => localStorage.getItem('chatOpen') !== 'false')
  const [messages, setMessages] = useState([])   // {role, content, ...}
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [agent, setAgent] = useState(null)       // {configured, model, genie, web_search}
  const abortRef = useRef(null)
  const scrollRef = useRef(null)

  useEffect(() => { localStorage.setItem('chatOpen', open) }, [open])
  useEffect(() => { if (open && !agent) fetchChatHealth().then(setAgent).catch(() => setAgent({ configured: false })) }, [open])
  useEffect(() => { scrollRef.current?.scrollTo(0, scrollRef.current.scrollHeight) }, [messages, busy])

  const send = async (text) => {
    const q = (text ?? input).trim()
    if (!q || busy) return
    setInput('')
    // history sent to the agent: prior turns as {role, content}
    const history = messages.map(m => ({ role: m.role, content: m.content }))
    const userMsg = { role: 'user', content: q }
    const turn = blankTurn()
    setMessages(m => [...m, userMsg, turn])
    setBusy(true)
    const ctrl = new AbortController(); abortRef.current = ctrl

    const patch = (fn) => setMessages(m => { const c = [...m]; fn(c[c.length - 1]); return c })

    try {
      await streamChat([...history, { role: 'user', content: q }], (ev) => {
        if (ev.type === 'status') {
          patch(t => {
            if (ev.done) { const s = t.steps.find(x => x.key === ev.key); if (s) s.done = true }
            else t.steps.push({ key: ev.key, text: ev.text, done: false })
          })
        } else if (ev.type === 'genie') {
          patch(t => t.genie.push(ev))
        } else if (ev.type === 'sources') {
          patch(t => { t.sources = ev.items || [] })
        } else if (ev.type === 'answer') {
          patch(t => { t.content = ev.text })
        } else if (ev.type === 'error') {
          patch(t => { t.error = ev.message })
        }
      }, ctrl.signal)
    } catch (e) {
      patch(t => { t.error = e.message })
    } finally {
      patch(t => { t.pending = false; t.steps.forEach(s => s.done = true) })
      setBusy(false); abortRef.current = null
    }
  }

  const stop = () => abortRef.current?.abort()
  const reset = () => { stop(); setMessages([]) }

  if (!open) {
    return (
      <button className="chatdock chatdock--rail" onClick={() => setOpen(true)} title="Open assistant">
        <span className="chatdock__rail-ic">💬</span>
        <span className="chatdock__rail-label">Assistant</span>
      </button>
    )
  }

  return (
    <aside className="chatdock">
      <div className="chatdock__head">
        <div>
          <div className="chatdock__title">Readiness Assistant</div>
          <div className="chatdock__sub">
            {agent?.configured
              ? <>web search{agent.genie ? ' · Genie' : ''} · {agent.model}</>
              : <span style={{ color: 'var(--warn)' }}>set OPENAI_API_KEY to enable</span>}
          </div>
        </div>
        <div className="chatdock__head-btns">
          {messages.length > 0 && <button className="iconbtn" title="New chat" onClick={reset}>⟲</button>}
          <button className="iconbtn" title="Collapse" onClick={() => setOpen(false)}>✕</button>
        </div>
      </div>

      <div className="chatdock__body" ref={scrollRef}>
        {messages.length === 0 && (
          <div className="chat__empty">
            <p>Ask about the dataset (answered by <b>Genie</b> over the Delta tables) or the web (live <b>search</b>).</p>
            <div className="chat__suggest">
              {SUGGESTIONS.map((s, i) => (
                <button key={i} className="chat__chip" onClick={() => send(s)}>{s}</button>
              ))}
            </div>
          </div>
        )}
        {messages.map((m, i) => (
          <div key={i} className={`chat__msg chat__msg--${m.role}`}>
            {m.role === 'assistant' && <ToolActivity turn={m} />}
            {m.content && <div className="chat__bubble">{m.content}</div>}
            {m.pending && !m.content && !m.error && <div className="chat__bubble chat__typing">…</div>}
            {m.error && <div className="chat__bubble chat__err">{m.error}</div>}
          </div>
        ))}
      </div>

      <form className="chatdock__input" onSubmit={e => { e.preventDefault(); send() }}>
        <textarea
          rows={1} placeholder="Ask the assistant…" value={input}
          onChange={e => setInput(e.target.value)}
          onKeyDown={e => { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); send() } }} />
        {busy
          ? <button type="button" className="btn btn--ghost btn--sm" onClick={stop}>Stop</button>
          : <button type="submit" className="btn btn--primary btn--sm" disabled={!input.trim()}>Send</button>}
      </form>
    </aside>
  )
}
