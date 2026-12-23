import { useState } from 'react'
import { Download } from 'lucide-react'
import { getReport } from '../api'

/** A PDF of the numbers, for the person to give to a counsellor if they want to. */
export default function ShareReport({ range }: { range: number }) {
  const [topics, setTopics] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function download() {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      const url = URL.createObjectURL(await getReport(range, topics))
      const link = document.createElement('a')
      link.href = url
      link.download = 'mood-summary.pdf'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 60_000)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="panel glass">
      <h3>Share the trend, not the text</h3>
      <p className="muted small">
        A one-page PDF of the last {range} days for a counsellor, if you choose to give it to one. It has counts only:
        nothing you wrote, and no event or friend names. HealAura doesn’t send it to anyone.
      </p>
      <div className="checkin-actions">
        <button type="button" className="ghost" onClick={download} disabled={busy}>
          <Download size={15} aria-hidden="true" className="inline-icon" /> {busy ? 'Making it…' : 'Download PDF'}
        </button>
        <label className="check">
          <input type="checkbox" checked={topics} onChange={(e) => setTopics(e.target.checked)} /> Include topics
        </label>
      </div>
      {error && <p className="error">{error}</p>}
    </div>
  )
}
