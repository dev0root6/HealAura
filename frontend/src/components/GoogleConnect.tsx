import { useEffect, useState } from 'react'
import { Check } from 'lucide-react'
import { disconnectGoogle, getGoogleConnection, goToGoogle, setRoutine } from '../api'
import type { GoogleConnection, GoogleFeature, RoutineKind } from '../api'
import { GoogleMark } from './GoogleButton'

const FEATURES: { id: GoogleFeature; name: string; what: string }[] = [
  {
    id: 'calendar',
    name: 'Reminders in Google Calendar',
    what: 'Makes a separate “HealAura” calendar. Only short names, days and times go there, never your journal.',
  },
  {
    id: 'calendar_read',
    name: 'Know my week',
    what: 'Reads the next 7 days of your main calendar, so HealAura can ask about that exam. Event names are sent to the AI that writes its replies.',
  },
  {
    id: 'drive',
    name: 'Diary copy in Google Drive',
    what: 'Saves your diary as a Google Doc, when you ask, or on a schedule you choose in “Daily life”. HealAura can’t see your other files.',
  },
]

const ROUTINES: { kind: RoutineKind; name: string; time: string }[] = [
  { kind: 'checkin', name: 'Check in with HealAura', time: '21:00' },
  { kind: 'breathe', name: 'Short break', time: '16:00' },
  { kind: 'winddown', name: 'Wind down', time: '22:30' },
]

/** One repeating slot in the HealAura calendar. */
function RoutineRow({
  routine,
  saved,
  onSave,
}: {
  routine: (typeof ROUTINES)[number]
  saved?: { time: string; weekdays_only: boolean }
  onSave: (at: string | null, weekdaysOnly: boolean) => Promise<void>
}) {
  const [time, setTime] = useState(saved?.time ?? routine.time)
  const [weekdays, setWeekdays] = useState(saved?.weekdays_only ?? false)
  const [busy, setBusy] = useState(false)
  const changed = !saved || saved.time !== time || saved.weekdays_only !== weekdays

  async function run(at: string | null) {
    setBusy(true)
    await onSave(at, weekdays)
    setBusy(false)
  }

  return (
    <li className="routine-row">
      <span className="routine-name">{routine.name}</span>
      <input type="time" value={time} onChange={(e) => setTime(e.target.value)} aria-label={`${routine.name}: time`} />
      <label className="small">
        <input type="checkbox" checked={weekdays} onChange={(e) => setWeekdays(e.target.checked)} /> Weekdays only
      </label>
      {changed ? (
        <button type="button" className="ghost" disabled={busy || !time} onClick={() => run(time)}>
          {busy ? 'Saving…' : saved ? 'Update' : 'Add'}
        </button>
      ) : (
        <button type="button" className="link" disabled={busy} onClick={() => run(null)}>
          {busy ? 'Removing…' : 'Remove'}
        </button>
      )}
    </li>
  )
}

/** Optional Google access, one permission at a time. Separate from signing in. */
export default function GoogleConnect() {
  const [google, setGoogle] = useState<GoogleConnection | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    getGoogleConnection()
      .then(setGoogle)
      .catch(() => {
        /* the section just stays hidden */
      })
  }, [])

  if (!google?.enabled) return null

  async function attempt(action: () => Promise<void>) {
    setError(null)
    try {
      await action()
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    }
  }

  return (
    <div className="field google-block">
      <span className="field-label">
        <GoogleMark /> Google (optional)
      </span>
      {google.email && <p className="muted small">Connected to {google.email}</p>}
      {google.needs_reconnect && (
        <p className="notice">Google ended HealAura's access. Connect again to keep using it.</p>
      )}
      <ul className="google-features">
        {FEATURES.map((f) => (
          <li key={f.id}>
            <span>
              <strong>{f.name}</strong>
              <span className="muted small">{f.what}</span>
            </span>
            {google[f.id] ? (
              <span className="ok small">
                <Check size={14} aria-hidden="true" className="inline-icon" /> On
              </span>
            ) : (
              <button type="button" className="ghost" onClick={() => attempt(() => goToGoogle(f.id))}>
                Connect
              </button>
            )}
          </li>
        ))}
      </ul>
      {google.calendar && (
        <>
          <span className="field-label">Time for yourself, in your calendar</span>
          <ul className="google-features">
            {ROUTINES.map((r) => (
              <RoutineRow
                key={r.kind}
                routine={r}
                saved={google.routines[r.kind]}
                onSave={(at, weekdaysOnly) =>
                  attempt(async () => {
                    const routines = await setRoutine(r.kind, at, weekdaysOnly)
                    setGoogle((g) => g && { ...g, routines })
                  })
                }
              />
            ))}
          </ul>
        </>
      )}
      {google.email && (
        <button
          type="button"
          className="link"
          onClick={() =>
            attempt(async () => {
              await disconnectGoogle()
              setGoogle(await getGoogleConnection())
            })
          }
        >
          Disconnect Google (what's already in your Calendar and Drive stays)
        </button>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  )
}
