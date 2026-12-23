import { useEffect, useRef, useState } from 'react'
import { ExternalLink, MapPin, MapPinOff, Trash2 } from 'lucide-react'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import { deletePlace, getPlaces } from '../api'
import type { Place } from '../api'

const nameAndArea = (p: Place) => [p.name, p.area].filter(Boolean).join(', ')

const googleLink = (p: Place) =>
  `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(nameAndArea(p))}`

const PIN = L.divIcon({ className: 'place-pin', html: '<span></span>', iconSize: [26, 26], iconAnchor: [13, 26] })

/** Every saved place as a pin, on OpenStreetMap. */
function PinMap({ places, selected, onSelect }: { places: Place[]; selected: string | null; onSelect: (id: string) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const map = useRef<L.Map | null>(null)
  const pins = useRef(new Map<string, L.Marker>())

  useEffect(() => {
    if (!box.current) return
    const made = L.map(box.current, { scrollWheelZoom: false })
    L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(made)
    map.current = made
    return () => {
      made.remove()
      map.current = null
    }
  }, [])

  useEffect(() => {
    const m = map.current
    if (!m) return
    const shown = new Map<string, L.Marker>()
    for (const p of places) {
      if (p.lat === null || p.lon === null) continue
      const label = document.createElement('strong')
      label.textContent = p.name // as text: names come from outside
      shown.set(
        p.id,
        L.marker([p.lat, p.lon], { icon: PIN, title: p.name, alt: p.name })
          .bindPopup(label)
          .on('click', () => onSelect(p.id))
          .addTo(m),
      )
    }
    pins.current = shown
    if (shown.size) m.fitBounds(L.featureGroup([...shown.values()]).getBounds(), { padding: [40, 40], maxZoom: 14 })
    return () => shown.forEach((pin) => pin.remove())
  }, [places, onSelect])

  useEffect(() => {
    const pin = selected ? pins.current.get(selected) : undefined
    if (!pin || !map.current) return
    map.current.setView(pin.getLatLng(), Math.max(map.current.getZoom(), 14))
    pin.openPopup()
  }, [selected])

  return <div ref={box} className="place-map" />
}

/** Places HealAura was asked to remember, on a map and in a list. */
export default function Places() {
  const [places, setPlaces] = useState<Place[] | null>(null)
  const [selected, setSelected] = useState<string | null>(null)
  const [view, setView] = useState<'osm' | 'google'>('google')
  const [removing, setRemoving] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getPlaces()
      .then(setPlaces)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)))
  }, [])

  async function remove(id: string) {
    try {
      await deletePlace(id)
      setPlaces((prev) => prev && prev.filter((p) => p.id !== id))
      setSelected((s) => (s === id ? null : s))
      setRemoving(null)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const current = places?.find((p) => p.id === selected) ?? places?.[0]

  return (
    <section className="places">
      <div className="places-head">
        <h2>
          <MapPin size={20} aria-hidden="true" /> My places
        </h2>
        {!!places?.length && (
          <div className="chat-options" role="radiogroup" aria-label="Map">
            {(
              [
                ['google', 'Google Maps'],
                ['osm', 'All pins'],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="radio"
                aria-checked={view === id}
                className={`chip${view === id ? ' active' : ''}`}
                onClick={() => setView(id)}
              >
                {label}
              </button>
            ))}
          </div>
        )}
      </div>
      <p className="muted small">
        Only you can see these. Save one in Live talk: “I went to Marina Beach and loved it, save it as a best place.”
      </p>
      {error && <p className="error">{error}</p>}
      {!places && !error && <p className="muted">Loading…</p>}
      {places?.length === 0 && <p className="muted">No places saved yet.</p>}
      {!!places?.length && view === 'osm' && places.some((p) => p.lat !== null) && (
        <PinMap places={places} selected={selected} onSelect={setSelected} />
      )}
      {view === 'google' && current && (
        <>
          <iframe
            className="place-map"
            title={`${current.name} on Google Maps`}
            src={`https://www.google.com/maps?q=${encodeURIComponent(nameAndArea(current))}&output=embed`}
            loading="lazy"
          />
          <p className="muted small">Google Maps shows one place at a time. Tap a place below to see it.</p>
        </>
      )}
      <ul className="place-list">
        {places?.map((p) => (
          <li key={p.id} className={`place-card${p.id === selected ? ' selected' : ''}`}>
            <button type="button" className="place-open" onClick={() => setSelected(p.id)}>
              <strong>{p.name}</strong>
              {p.area && <span className="muted small">{p.area}</span>}
              {p.note && <span className="place-note">“{p.note}”</span>}
            </button>
            <span className="place-meta">
              <span className="tag person">{p.list_name}</span>
              {p.mood && <span className={`tag sentiment-${p.mood}`}>{p.mood}</span>}
              {p.lat === null && (
                <span className="muted small">
                  <MapPinOff size={13} aria-hidden="true" className="inline-icon" /> Google Maps only
                </span>
              )}
              <span className="muted small">
                {new Date(p.created_at).toLocaleDateString(undefined, { dateStyle: 'medium' })}
              </span>
              <a href={googleLink(p)} target="_blank" rel="noreferrer" className="small">
                <ExternalLink size={13} aria-hidden="true" className="inline-icon" /> Open in Google Maps
              </a>
              {removing === p.id ? (
                <>
                  <button type="button" className="link" onClick={() => remove(p.id)}>
                    Remove
                  </button>
                  <button type="button" className="link" onClick={() => setRemoving(null)}>
                    Keep
                  </button>
                </>
              ) : (
                <button type="button" className="icon-btn" onClick={() => setRemoving(p.id)} aria-label={`Remove ${p.name}`}>
                  <Trash2 size={14} />
                </button>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  )
}
