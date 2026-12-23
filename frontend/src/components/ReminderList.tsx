import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { CalendarCheck, CalendarPlus, MailCheck, Pencil, Trash2, User } from 'lucide-react'
import { getEvents, getGoogleConnection, goToGoogle, removeEvent, saveEvent, suggestEventTitle } from '../api'
import type { Entry, GoogleConnection } from '../api'

interface ReminderListProps {
  /** Bumped by the parent whenever entries change, to re-fetch events. */
  refreshKey?: number
}

function formatWhen(entry: Entry): string {
  if (!entry.event_date) return ''
  return entry.event_time ? `${entry.event_date} · ${entry.event_time.slice(0, 5)}` : entry.event_date
}

const message = (err: unknown) => (err instanceof Error ? err.message : String(err))

/** Name, day and time of one reminder, for editing it or adding it to Google Calendar. */
function ReminderForm({
  event,
  toCalendar,
  onDone,
  onCancel,
}: {
  event: Entry
  toCalendar: boolean
  onDone: (notice: string | null) => void
  onCancel: () => void
}) {
  const [title, setTitle] = useState(event.event_title ?? '')
  const [naming, setNaming] = useState(!event.event_title)
  const [day, setDay] = useState(event.event_date ?? '')
  const [time, setTime] = useState(event.event_time?.slice(0, 5) ?? '')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (event.event_title) return
    let cancelled = false
    suggestEventTitle(event.id)
      .then((name) => {
        if (!cancelled) setTitle((typed) => typed || name)
      })
      .catch(() => {
        /* they can type a name */
      })
      .finally(() => {
        if (!cancelled) setNaming(false)
      })
    return () => {
      cancelled = true
    }
  }, [event.id, event.event_title])

  async function submit(e: FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const { calendar } = await saveEvent(event.id, {
        title,
        event_date: day,
        event_time: time || null,
        add_to_calendar: toCalendar,
      })
      const wanted = toCalendar || !!event.calendar_synced_at
      onDone(
        wanted && calendar !== 'added'
          ? 'Saved here, but not in Google Calendar. Try adding it again, or reconnect Google in Profile.'
          : null,
      )
    } catch (err) {
      setError(message(err))
      setBusy(false)
    }
  }

  return (
    <form className="reminder-form" onSubmit={submit}>
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        placeholder={naming ? 'Finding a short name…' : 'Short name, like “Interview”'}
        maxLength={80}
        aria-label="Name"
        required
      />
      <input type="date" value={day} onChange={(e) => setDay(e.target.value)} aria-label="Day" required />
      <input type="time" value={time} onChange={(e) => setTime(e.target.value)} aria-label="Time (optional)" />
      <button type="submit" className="primary" disabled={busy || !title.trim() || !day}>
        {busy ? 'Saving…' : toCalendar ? 'Add to Google Calendar' : 'Save'}
      </button>
      <button type="button" className="link" onClick={onCancel}>
        Cancel
      </button>
      {toCalendar && (
        <p className="muted small">
          Only this name, day and time go to Google. Calendars can be shared, so keep the name neutral.
        </p>
      )}
      {error && <p className="error">{error}</p>}
    </form>
  )
}

export default function ReminderList({ refreshKey = 0 }: ReminderListProps) {
  const [events, setEvents] = useState<Entry[]>([])
  const [google, setGoogle] = useState<GoogleConnection | null>(null)
  const [open, setOpen] = useState<{ id: string; toCalendar: boolean } | null>(null)
  const [removing, setRemoving] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)

  const load = useCallback(async () => {
    try {
      setEvents(await getEvents())
      setError(null)
    } catch (err) {
      setError(`Could not load reminders: ${message(err)}`)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load, refreshKey])

  useEffect(() => {
    getGoogleConnection()
      .then(setGoogle)
      .catch(() => {
        /* reminders work without Google */
      })
  }, [])

  async function remove(event: Entry) {
    setNotice(null)
    try {
      const { calendar_copy_left } = await removeEvent(event.id)
      if (calendar_copy_left) {
        setNotice('Removed here. Google is no longer connected, so delete it in Google Calendar yourself.')
      }
      setRemoving(null)
      await load()
    } catch (err) {
      setError(message(err))
    }
  }

  function addToCalendar(event: Entry) {
    if (google?.calendar) setOpen({ id: event.id, toCalendar: true })
    else goToGoogle('calendar').catch((err) => setError(message(err)))
  }

  if (loading && events.length === 0) return <p className="muted">Loading…</p>

  return (
    <>
      {error && <p className="error">{error}</p>}
      {notice && <p className="notice">{notice}</p>}
      {events.length === 0 && !error && <p className="muted">No upcoming events.</p>}
      {events.length > 0 && (
        <p className="muted small reminder-note">
          You'll get an email 1 hour before (or at 8 AM, if there's no time).
          {events.some((e) => e.calendar_synced_at) &&
            ' Not seeing one in Google Calendar? Tick “HealAura” in its list of calendars.'}
        </p>
      )}
      <ul className="reminder-list">
        {events.map((event) => {
          const name = event.event_title ?? event.segment_text
          return (
            <li key={event.id} className="reminder-card">
              <span className="reminder-when">{formatWhen(event)}</span>
              <span className="reminder-text">{name}</span>
              {event.person && (
                <span className="tag person">
                  <User size={13} aria-hidden="true" /> {event.person}
                </span>
              )}
              {event.reminder_sent_at && (
                <span className="tag confirmed-tag" title="Email reminder sent">
                  <MailCheck size={13} aria-hidden="true" /> Emailed
                </span>
              )}
              {event.calendar_synced_at &&
                (event.calendar_link ? (
                  <a className="tag confirmed-tag" href={event.calendar_link} target="_blank" rel="noreferrer">
                    <CalendarCheck size={13} aria-hidden="true" /> Open in Google Calendar
                  </a>
                ) : (
                  <span className="tag confirmed-tag">
                    <CalendarCheck size={13} aria-hidden="true" /> In Google Calendar
                  </span>
                ))}
              {removing === event.id ? (
                <span className="reminder-actions">
                  <span className="small">Remove this reminder?</span>
                  <button type="button" className="link" onClick={() => remove(event)}>
                    Remove
                  </button>
                  <button type="button" className="link" onClick={() => setRemoving(null)}>
                    Keep
                  </button>
                </span>
              ) : (
                open?.id !== event.id && (
                  <span className="reminder-actions">
                    {google?.enabled && !event.calendar_synced_at && (
                      <button type="button" className="link" onClick={() => addToCalendar(event)}>
                        <CalendarPlus size={14} aria-hidden="true" className="inline-icon" />{' '}
                        {google.calendar ? 'Add to Google Calendar' : 'Connect Google Calendar'}
                      </button>
                    )}
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => setOpen({ id: event.id, toCalendar: false })}
                      aria-label={`Edit ${name}`}
                    >
                      <Pencil size={14} />
                    </button>
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => setRemoving(event.id)}
                      aria-label={`Remove ${name}`}
                    >
                      <Trash2 size={14} />
                    </button>
                  </span>
                )
              )}
              {open?.id === event.id && (
                <ReminderForm
                  key={`${event.id}-${open.toCalendar}`}
                  event={event}
                  toCalendar={open.toCalendar}
                  onCancel={() => setOpen(null)}
                  onDone={(note) => {
                    setOpen(null)
                    setNotice(note)
                    load()
                  }}
                />
              )}
            </li>
          )
        })}
      </ul>
    </>
  )
}
