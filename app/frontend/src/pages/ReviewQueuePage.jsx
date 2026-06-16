import React, { useEffect, useState } from 'react'
import { useParams, useNavigate } from 'react-router-dom'
import FilterBar from '../components/FilterBar.jsx'
import QueueTable from '../components/QueueTable.jsx'
import FacilityDetail from '../components/FacilityDetail.jsx'
import { fetchQueue, fetchMeta } from '../api.js'

const DEFAULT_FILTERS = { issue_type: '', state: '', severity: '', status: 'all', search: '', limit: 150, offset: 0 }

export default function ReviewQueuePage() {
  const { uid } = useParams()
  const navigate = useNavigate()
  const [meta, setMeta] = useState(null)
  const [filters, setFilters] = useState(DEFAULT_FILTERS)
  const [data, setData] = useState({ rows: [], total: 0 })
  const [loading, setLoading] = useState(true)
  const [err, setErr] = useState(null)
  const [bump, setBump] = useState(0)   // re-fetch trigger after a decision

  useEffect(() => { fetchMeta().then(setMeta).catch(() => {}) }, [])

  // debounce search; fetch queue on filter/bump change
  useEffect(() => {
    const t = setTimeout(() => {
      setLoading(true)
      fetchQueue(filters)
        .then(d => { setData(d); setLoading(false) })
        .catch(e => { setErr(e.response?.data?.detail || e.message); setLoading(false) })
    }, filters.search ? 250 : 0)
    return () => clearTimeout(t)
  }, [filters, bump])

  const select = (id) => navigate(id === uid ? '/review' : `/review/${id}`)
  const selected = uid || data.rows[0]?.unique_id

  return (
    <div className="page">
      <FilterBar meta={meta} filters={filters} setFilters={setFilters} total={data.total} />

      {err ? (
        <div className="errbox">{err}</div>
      ) : (
        <div className="review">
          <div>
            {loading ? <div className="spinner" />
              : <QueueTable rows={data.rows} selected={selected} onSelect={select} />}
            {data.total > data.rows.length && (
              <div className="muted" style={{ fontSize: 12, textAlign: 'center', marginTop: 10 }}>
                showing top {data.rows.length} of {data.total.toLocaleString()} by leverage — narrow with filters
              </div>
            )}
          </div>
          <div>
            {selected
              ? <FacilityDetail key={selected} uid={selected} onDecision={() => setBump(b => b + 1)} />
              : <div className="card empty">Select a record to review.</div>}
          </div>
        </div>
      )}
    </div>
  )
}
