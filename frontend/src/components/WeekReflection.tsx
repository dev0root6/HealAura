import { useState } from 'react'
import { CalendarClock, Sparkle } from 'lucide-react'
import { getWeek } from '../api'
import type { Week } from '../api'

function shortDate(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' })
}

/** The last 7 days in a few sentences. Written when asked for, not on every visit. */
export default function WeekReflection() {
  const [week, setWeek] = useState<Week | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function load() {
    setBusy(true)
    setError(null)
    try {
      setWeek(await getWeek())
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="glass panel week">
      <div className="plan-head">
        <h3>My week</h3>
        {!week && (
          <button type="button" className="ghost" onClick={load} disabled={busy}>
            {busy ? 'Looking back…' : 'Look back on my week'}
          </button>
        )}
      </div>
      {error && <p className="error">{error}</p>}
      {week && (
        <>
          <p className="muted small">
            {shortDate(week.start)} to {shortDate(week.end)} · you wrote on {week.days_written}{' '}
            {week.days_written === 1 ? 'day' : 'days'}
          </p>
          {week.very_heavy && <p>Part of this week was very heavy. Reaching out to someone matters.</p>}
          {week.summary && <p>{week.summary}</p>}
          {!week.enough && <p className="muted">There isn’t enough here for a reflection yet. A few more entries will do.</p>}
          {week.topics.length > 0 && (
            <p>
              Came up most:{' '}
              {week.topics.map((t) => `${t.label} (${t.days} days)`).join(', ')}
            </p>
          )}
          {week.wins.length > 0 && (
            <div className="diary-list">
              <h4>
                <Sparkle size={14} aria-hidden="true" /> Wins, in your words
              </h4>
              <ul>
                {week.wins.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
          )}
          {week.upcoming.length > 0 && (
            <div className="diary-list">
              <h4>
                <CalendarClock size={14} aria-hidden="true" /> Next 7 days
              </h4>
              <ul>
                {week.upcoming.map((u, i) => (
                  <li key={i}>
                    {u.title} · {shortDate(u.event_date)}
                    {u.event_time ? `, ${u.event_time.slice(0, 5)}` : ''}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  )
}
