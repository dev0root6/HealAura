import { useEffect, useState } from 'react'
import { getGoogleConnection, goToGoogle, saveDiaryToDrive, setBackup } from '../api'
import type { BackupEvery, GoogleConnection } from '../api'
import { GoogleMark } from './GoogleButton'

/** Copies the diary into a Google Doc in the person's own Drive, when they ask or on a schedule. */
export default function DiaryExport() {
  const [google, setGoogle] = useState<GoogleConnection | null>(null)
  const [busy, setBusy] = useState(false)
  const [saved, setSaved] = useState<{ url: string; pages: number } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getGoogleConnection()
      .then(setGoogle)
      .catch(() => {
        /* the button just stays hidden */
      })
  }, [])

  if (!google?.enabled) return null

  async function run() {
    setBusy(true)
    setError(null)
    try {
      if (google?.drive) {
        setSaved(await saveDiaryToDrive())
        setGoogle(await getGoogleConnection())
      } else await goToGoogle('drive')
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  async function changeBackup(every: BackupEvery | null) {
    setError(null)
    try {
      await setBackup(every)
      setGoogle(await getGoogleConnection())
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  const { every, last_at, problem } = google.backup
  return (
    <div className="diary-export">
      <button type="button" className="ghost" onClick={run} disabled={busy}>
        <GoogleMark />{' '}
        {busy ? 'One moment…' : google.drive ? 'Save whole diary to Google Drive' : 'Connect Google Drive to save your diary'}
      </button>
      {saved && (
        <span className="ok small">
          {saved.pages} {saved.pages === 1 ? 'page' : 'pages'} saved.{' '}
          <a href={saved.url} target="_blank" rel="noreferrer">
            Open it
          </a>
        </span>
      )}
      {(google.drive || every) && (
        <label className="backup-row">
          Automatic backup
          <select
            value={every ?? ''}
            onChange={(e) => changeBackup((e.target.value || null) as BackupEvery | null)}
          >
            <option value="">Off</option>
            <option value="daily">Every day</option>
            <option value="weekly">Every week</option>
            <option value="monthly">Every month</option>
          </select>
          <span className="muted small">
            {last_at
              ? `Last backup: ${new Date(last_at).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })}`
              : every
                ? 'The first backup starts within about 30 minutes.'
                : ''}
          </span>
        </label>
      )}
      {every && (!google.drive || problem === 'reconnect') && (
        <p className="notice">Automatic backup is paused because Google ended the access. Connect Google Drive again.</p>
      )}
      {every && google.drive && problem === 'failed' && (
        <p className="notice">The last backup didn't work. HealAura will try again within a couple of hours.</p>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  )
}
