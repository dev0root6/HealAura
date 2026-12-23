import { useEffect, useState } from 'react'
import { X } from 'lucide-react'
import { answerFollowUp, answerFriendAsk, getCheckins } from '../api'
import type { Checkins as CheckinsData, Felt } from '../api'

const FELT: { felt: Felt; label: string }[] = [
  { felt: 'positive', label: 'It went well' },
  { felt: 'mixed', label: 'So-so' },
  { felt: 'negative', label: 'It was hard' },
]

const AFTER: Record<Felt, string> = {
  positive: 'Glad it went well.',
  mixed: 'Thanks for telling me. Some of both is normal.',
  negative: 'I’m sorry it was hard. You got through it.',
}

/** "Ravi", "Ravi and Meena", "Ravi, Meena and Sam". */
function names(list: string[]): string {
  return list.length < 2 ? (list[0] ?? '') : `${list.slice(0, -1).join(', ')} and ${list[list.length - 1]}`
}

function dayLabel(iso: string): string {
  return new Date(`${iso}T00:00:00`).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short' })
}

/** Questions HealAura asks: may it tell your friends, and how did an event go. One at a time. */
export default function Checkins({ refreshKey }: { refreshKey: number }) {
  const [data, setData] = useState<CheckinsData | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [thanks, setThanks] = useState<string | null>(null)

  useEffect(() => {
    let cancelled = false
    getCheckins()
      .then((d) => !cancelled && setData(d))
      .catch(() => {
        /* these can wait for the next visit */
      })
    return () => {
      cancelled = true
    }
  }, [refreshKey])

  async function run(work: () => Promise<string | null>, answered: Partial<CheckinsData>) {
    if (busy) return
    setBusy(true)
    setError(null)
    try {
      setThanks(await work())
      setData((d) => d && { ...d, ...answered })
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
    } finally {
      setBusy(false)
    }
  }

  const friends = data?.friends ?? []
  const event = data?.event

  function tell(send: boolean) {
    return run(
      async () => {
        await answerFriendAsk(send)
        return send ? `Done. ${names(friends)} will get a short note, with nothing you wrote.` : 'Okay. Nobody was told.'
      },
      { friends: [] },
    )
  }

  function felt(value: Felt | null) {
    if (!event) return
    return run(
      async () => {
        const { before, after } = await answerFollowUp(event.id, value)
        if (!after) return null
        const better = before === 'negative' && after !== 'negative'
        return `${AFTER[after]}${better ? ' You were dreading this one, and it turned out better than that.' : ''} Want to tell me about it?`
      },
      { event: null },
    )
  }

  if (thanks) {
    return (
      <div className="checkin glass" role="status">
        <p>{thanks}</p>
        <button type="button" className="icon-btn" onClick={() => setThanks(null)} aria-label="Close">
          <X size={16} />
        </button>
      </div>
    )
  }

  if (friends.length > 0) {
    return (
      <div className="checkin glass" role="group" aria-label="Tell your friends?">
        <p>
          <strong>It’s been a heavy day. Shall I let {names(friends)} know you could use a check-in?</strong>
          <span className="muted">They won’t see anything you wrote. If you don’t answer, nobody is told.</span>
        </p>
        <div className="checkin-actions">
          <button type="button" className="primary" disabled={busy} onClick={() => tell(true)}>
            Yes, let them know
          </button>
          <button type="button" className="ghost" disabled={busy} onClick={() => tell(false)}>
            Not now
          </button>
        </div>
        {error && <p className="error">{error}</p>}
      </div>
    )
  }

  if (event) {
    return (
      <div className="checkin glass" role="group" aria-label="How did it go?">
        <p>
          <strong>How did it go?</strong>
          <span className="muted">
            {event.title} · {dayLabel(event.event_date)}
          </span>
        </p>
        <div className="checkin-actions">
          {FELT.map((f) => (
            <button key={f.felt} type="button" className="chip" disabled={busy} onClick={() => felt(f.felt)}>
              {f.label}
            </button>
          ))}
          <button type="button" className="link small" disabled={busy} onClick={() => felt(null)}>
            Skip
          </button>
        </div>
        {error && <p className="error">{error}</p>}
      </div>
    )
  }
  return null
}
