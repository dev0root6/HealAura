import { useEffect, useState } from 'react'
import { getSources } from '../api'
import type { Sources } from '../api'

const FELT: Record<string, string> = { positive: 'good', mixed: 'so-so', neutral: 'neutral', negative: 'hard' }

function days(n: number, kind: string): string {
  return `${n} ${kind} ${n === 1 ? 'day' : 'days'}`
}

/** Topics that came up on heavy days, and how events turned out. */
export default function StressSources({ range }: { range: number }) {
  const [data, setData] = useState<Sources | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    setError(null)
    getSources(range)
      .then((d) => !cancelled && setData(d))
      .catch((err) => !cancelled && setError(err instanceof Error ? err.message : String(err)))
    return () => {
      cancelled = true
    }
  }, [range])

  if (error) return <p className="error">Could not load topics: {error}</p>
  if (!data) return null
  return (
    <>
      <div className="panel glass">
        <h3>What came up on heavy days</h3>
        {data.topics.length > 0 ? (
          <>
            <p className="muted small">
              A heavy day is one where at least half of your moments were negative. This shows what came up, not what
              caused it.
            </p>
            <ul className="sources">
              {data.topics.map((t) => (
                <li key={t.topic}>
                  <strong>{t.label}</strong>
                  <span className="source-bar" aria-hidden="true">
                    <i style={{ width: `${(100 * t.heavy_days) / data.heavy_days}%` }} />
                  </span>
                  <span className="small">
                    {t.heavy_days} of your {days(data.heavy_days, 'heavy')}
                    {data.other_days > 0 && `, and ${t.other_days} of ${days(data.other_days, 'other')}`}
                  </span>
                </li>
              ))}
            </ul>
          </>
        ) : (
          <p className="muted">
            {data.enough
              ? 'No topic stands out on your heavy days.'
              : `Not enough to say yet. This appears after ${data.needed} heavy days with topics; there ${data.heavy_days === 1 ? 'is' : 'are'} ${data.heavy_days} so far. Topics are picked up from new entries.`}
          </p>
        )}
      </div>
      {data.events.length > 0 && (
        <div className="panel glass">
          <h3>Before and after</h3>
          {data.dreaded > 0 && (
            <p>
              {data.went_better} of {data.dreaded} {data.dreaded === 1 ? 'event' : 'events'} you were dreading turned out
              better than that.
            </p>
          )}
          <table className="trend-table">
            <thead>
              <tr>
                <th>Event</th>
                <th>Before</th>
                <th>After</th>
              </tr>
            </thead>
            <tbody>
              {data.events.map((e, i) => (
                <tr key={i}>
                  <td>{e.title}</td>
                  <td>{FELT[e.before]}</td>
                  <td>{FELT[e.after]}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
