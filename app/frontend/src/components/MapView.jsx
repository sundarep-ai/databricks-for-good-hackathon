import React from 'react'
import { MapContainer, TileLayer, CircleMarker, Popup, Tooltip } from 'react-leaflet'
import { useNavigate } from 'react-router-dom'
import { issueMeta, fixed } from '../lib/format.js'

const TILE = 'https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png'
const ATTR = '&copy; OpenStreetMap &copy; CARTO'

// radius scaled by leverage (overview) — keeps high-value records visually loud
const radiusFor = (lev) => 4 + (Number(lev) || 0) / 100 * 12

export default function MapView({ points = [], center = [22.5, 80], zoom = 5,
                                  height = 460, selectable = true, single = false }) {
  const navigate = useNavigate()
  const valid = points.filter(p => p.lat != null && p.lng != null)

  return (
    <div className="card map-card" style={{ height }}>
      <MapContainer center={center} zoom={zoom} scrollWheelZoom={true}
                    key={`${center[0]},${center[1]},${zoom}`} style={{ height: '100%' }}>
        <TileLayer url={TILE} attribution={ATTR} subdomains="abcd" />
        {valid.map((p) => {
          const m = issueMeta(p.primary_issue)
          return (
            <CircleMarker
              key={p.unique_id}
              center={[p.lat, p.lng]}
              radius={single ? 9 : radiusFor(p.leverage)}
              pathOptions={{ color: m.color, weight: 1.5, fillColor: m.color, fillOpacity: 0.6 }}
              eventHandlers={selectable ? { click: () => navigate(`/review/${p.unique_id}`) } : {}}
            >
              <Tooltip>{p.name} — {m.label}</Tooltip>
              <Popup>
                <b>{p.name}</b><br />
                <span style={{ color: '#8892a4' }}>{p.state}</span><br />
                <span style={{ color: m.color, fontWeight: 700 }}>{m.icon} {m.label}</span><br />
                coherence {fixed(p.coherence)} · {p.n_disputed ?? 0} disputed · leverage {fixed(p.leverage, 0)}<br />
                {selectable && <a href={`/review/${p.unique_id}`}>Open in review →</a>}
              </Popup>
            </CircleMarker>
          )
        })}
      </MapContainer>
      {!single && (
        <div className="map-legend">
          <div style={{ fontWeight: 700, marginBottom: 4, color: '#cbd5e1' }}>Primary issue</div>
          {['merged_record', 'geo_conflict', 'disputed_claims', 'sparse_evidence', 'offtopic_source'].map(t => {
            const m = issueMeta(t)
            return (
              <div className="lg-row" key={t}>
                <span className="dot" style={{ background: m.color }} /> {m.label}
              </div>
            )
          })}
          <div className="faint" style={{ marginTop: 5 }}>size ∝ leverage</div>
        </div>
      )}
    </div>
  )
}
