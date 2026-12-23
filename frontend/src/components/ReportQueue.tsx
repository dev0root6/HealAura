import { useCallback, useEffect, useState } from 'react'
import { getReports, reviewReport } from '../api'
import type { ReportedMessage } from '../api'
import { REPORT_REASONS } from '../reportReasons'

/** Reported messages, for moderators only. */
export default function ReportQueue() {
  const [items, setItems] = useState<ReportedMessage[]>([])
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(() => {
    getReports()
      .then(setItems)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)))
  }, [])
  useEffect(load, [load])

  async function decide(id: string, keep: boolean) {
    setError(null)
    try {
      await reviewReport(id, keep)
      setItems((list) => list.filter((m) => m.id !== id))
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      load()
    }
  }

  return (
    <details className="panel glass report-queue">
      <summary>Reported messages ({items.length})</summary>
      {error && <p className="error">{error}</p>}
      {items.length === 0 && <p className="muted">Nothing to review.</p>}
      <ul>
        {items.map((m) => (
          <li key={m.id}>
            <p>
              <strong>@{m.handle}</strong> <span className="muted small">in #{m.channel}</span>
              {m.hidden && <span className="tag"> hidden</span>}
            </p>
            <p className="community-text">{m.content || '(an image)'}</p>
            <p className="muted small">
              {REPORT_REASONS.filter((r) => m.reasons.includes(r.id))
                .map((r) => `${r.label} ×${m.reasons.filter((x) => x === r.id).length}`)
                .join(' · ')}
            </p>
            <div className="checkin-actions">
              <button type="button" className="ghost" onClick={() => decide(m.id, true)}>
                Keep
              </button>
              <button type="button" className="danger-btn" onClick={() => decide(m.id, false)}>
                Remove for everyone
              </button>
            </div>
          </li>
        ))}
      </ul>
    </details>
  )
}
