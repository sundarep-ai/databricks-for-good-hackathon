import axios from 'axios'

const BASE = import.meta.env.VITE_API_BASE ?? ''
const api = axios.create({ baseURL: BASE })

export const fetchHealth        = ()       => api.get('/api/health').then(r => r.data)
export const fetchSummary       = ()       => api.get('/api/summary').then(r => r.data)
export const fetchColumns       = ()       => api.get('/api/columns').then(r => r.data)
export const fetchDistributions = ()       => api.get('/api/distributions').then(r => r.data)
export const fetchMap           = ()       => api.get('/api/map').then(r => r.data)
export const fetchMeta          = ()       => api.get('/api/meta').then(r => r.data)
export const fetchQueue         = (params) => api.get('/api/queue', { params }).then(r => r.data)
export const fetchFacility      = (uid)    => api.get(`/api/facilities/${uid}`).then(r => r.data)
export const fetchDecisions     = (limit)  => api.get('/api/decisions', { params: { limit } }).then(r => r.data)
export const postDecision       = (body)   => api.post('/api/decisions', body).then(r => r.data)
export const fetchChatHealth    = ()       => api.get('/api/chat/health').then(r => r.data)

/**
 * Stream a chat turn from the agent. POSTs the running message history to
 * /api/chat and parses the Server-Sent-Events response, invoking onEvent for
 * each event ({type:'status'|'genie'|'web_search'|'answer'|'sources'|'error'|'done', ...}).
 * Returns a promise that resolves when the stream ends. Pass an AbortSignal to cancel.
 */
export async function streamChat(messages, onEvent, signal) {
  const res = await fetch(`${BASE}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ messages }),
    signal,
  })
  if (!res.ok || !res.body) {
    let detail = ''
    try { detail = (await res.json()).detail } catch { try { detail = await res.text() } catch {} }
    throw new Error(detail || `chat request failed (${res.status})`)
  }
  const reader = res.body.getReader()
  const dec = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += dec.decode(value, { stream: true })
    let idx
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const frame = buf.slice(0, idx); buf = buf.slice(idx + 2)
      const line = frame.split('\n').find(l => l.startsWith('data:'))
      if (!line) continue
      const payload = line.slice(5).trim()
      if (!payload) continue
      try { onEvent(JSON.parse(payload)) } catch { /* ignore malformed frame */ }
    }
  }
}
