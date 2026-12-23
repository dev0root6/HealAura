import { CalendarCheck, CalendarClock, CalendarPlus, ChartSpline, MapPin, X } from 'lucide-react'
import type { LiveAction } from '../api'

interface LiveCardProps {
  action: LiveAction
  busy: boolean
  onAnswer: (save: boolean) => void
  onClose: () => void
}

/** Shows what HealAura is about to do, or has just done, in Live talk. */
export default function LiveCard({ action, busy, onAnswer, onClose }: LiveCardProps) {
  const { kind, title, when, items, counts, place } = action
  if (kind === 'cancelled') return null
  const Icon = place
    ? MapPin
    : kind === 'saved' ? CalendarCheck : kind === 'mood' ? ChartSpline : kind === 'upcoming' ? CalendarClock : CalendarPlus

  return (
    <div className={`live-card ${kind}`}>
      <Icon size={20} aria-hidden="true" />
      <div className="live-card-body">
        {place && (
          <>
            <strong>
              {kind === 'saved' ? `Saved to ${place.list_name}: ` : ''}
              {title ?? 'Which place?'}
            </strong>
            {title && <span>{place.on_map ? place.area : (place.area ?? 'Opens in Google Maps')}</span>}
            {kind === 'saved' && <span className="muted small">See it in My places</span>}
          </>
        )}
        {!place && (kind === 'ask' || kind === 'confirm') && (
          <>
            <strong>{title}</strong>
            <span>{when ?? 'Which day?'}</span>
          </>
        )}
        {!place && kind === 'saved' && (
          <>
            <strong>Reminder saved: {title}</strong>
            {when && <span>{when}</span>}
            {action.calendar === 'added' &&
              (action.calendar_link ? (
                <a className="small" href={action.calendar_link} target="_blank" rel="noreferrer">
                  Open in Google Calendar
                </a>
              ) : (
                <span className="muted small">In your “HealAura” Google calendar</span>
              ))}
            {action.calendar === 'off' && (
              <span className="muted small">Connect Google in Profile to see it in your calendar too.</span>
            )}
            {action.calendar === 'failed' && (
              <span className="muted small">
                Google Calendar didn't respond. You can add it from Reminders below.
              </span>
            )}
          </>
        )}
        {kind === 'upcoming' && (
          <>
            <strong>{items.length ? 'Coming up' : 'Nothing coming up'}</strong>
            {items.map((item) => (
              <span key={`${item.title}${item.when}`}>
                {item.title} <span className="muted">· {item.when}</span>
              </span>
            ))}
          </>
        )}
        {kind === 'mood' && counts && (
          <>
            <strong>Your week</strong>
            <span>
              {counts.good} good · {counts.hard} hard · {counts.other} in between
            </span>
          </>
        )}
      </div>
      {kind === 'confirm' ? (
        <div className="live-card-actions">
          <button type="button" className="primary" disabled={busy} onClick={() => onAnswer(true)}>
            Save
          </button>
          <button type="button" className="ghost" disabled={busy} onClick={() => onAnswer(false)}>
            Cancel
          </button>
        </div>
      ) : (
        <div className="live-card-actions">
          {action.can_undo && (
            <button type="button" className="ghost" disabled={busy} onClick={() => onAnswer(false)}>
              Undo
            </button>
          )}
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
      )}
    </div>
  )
}
