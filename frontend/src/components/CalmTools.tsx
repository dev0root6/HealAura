import { useEffect, useState } from 'react'

const PATTERNS = [
  {
    id: 'slow',
    name: 'Slow breath',
    hint: 'In for 4, out for 6',
    steps: [
      { label: 'Breathe in', seconds: 4, size: 1 },
      { label: 'Breathe out', seconds: 6, size: 0.55 },
    ],
  },
  {
    id: 'box',
    name: 'Box breath',
    hint: 'In, hold, out, hold, 4 each',
    steps: [
      { label: 'Breathe in', seconds: 4, size: 1 },
      { label: 'Hold', seconds: 4, size: 1 },
      { label: 'Breathe out', seconds: 4, size: 0.55 },
      { label: 'Hold', seconds: 4, size: 0.55 },
    ],
  },
]
const ROUNDS = 6

const SENSES = [
  { n: 5, text: 'things you can see' },
  { n: 4, text: 'things you can touch' },
  { n: 3, text: 'things you can hear' },
  { n: 2, text: 'things you can smell' },
  { n: 1, text: 'thing you can taste' },
]

function Breathing() {
  const [pattern, setPattern] = useState(PATTERNS[0])
  // Seconds since the start; null when not running.
  const [clock, setClock] = useState<number | null>(null)
  const [finished, setFinished] = useState(false)
  const round = pattern.steps.reduce((sum, s) => sum + s.seconds, 0)
  const total = round * ROUNDS
  const running = clock !== null

  useEffect(() => {
    if (!running) return
    const started = Date.now()
    const id = setInterval(() => {
      const passed = Math.floor((Date.now() - started) / 1000)
      if (passed >= total) {
        setClock(null)
        setFinished(true)
      } else {
        setClock(passed)
      }
    }, 200)
    return () => clearInterval(id)
  }, [running, total])

  let left = (clock ?? 0) % round
  let step = pattern.steps[0]
  for (const s of pattern.steps) {
    step = s
    if (left < s.seconds) break
    left -= s.seconds
  }

  function start() {
    setFinished(false)
    setClock(0)
  }

  return (
    <div className="glass panel">
      <h3>Breathe</h3>
      <div className="calm-options" role="radiogroup" aria-label="Breathing pattern">
        {PATTERNS.map((p) => (
          <button
            key={p.id}
            type="button"
            role="radio"
            aria-checked={p.id === pattern.id}
            className={`chip${p.id === pattern.id ? ' active' : ''}`}
            onClick={() => {
              setPattern(p)
              setClock(null)
              setFinished(false)
            }}
          >
            {p.name}
          </button>
        ))}
      </div>
      <div className="breath">
        <span
          className="breath-circle"
          aria-hidden="true"
          style={{
            transform: `scale(${running ? step.size : 0.55})`,
            transitionDuration: `${running ? step.seconds : 0.6}s`,
          }}
        />
        <p className="breath-text" aria-live="polite">
          {running ? step.label : finished ? 'Well done' : 'Ready?'}
          {running && (
            <span className="breath-count" aria-hidden="true">
              {step.seconds - left}
            </span>
          )}
        </p>
      </div>
      <div className="breath-foot">
        <button type="button" className={running ? 'ghost' : 'primary'} onClick={running ? () => setClock(null) : start}>
          {running ? 'Stop' : finished ? 'Again' : 'Start'}
        </button>
        <span className="muted small">
          {running ? `Round ${Math.floor(clock / round) + 1} of ${ROUNDS}` : `${pattern.hint}, for about a minute. Stop if you feel dizzy.`}
        </span>
      </div>
    </div>
  )
}

function Grounding() {
  const [at, setAt] = useState<number | null>(null)
  const done = at !== null && at >= SENSES.length
  return (
    <div className="glass panel">
      <h3>Come back to the room</h3>
      {at === null && (
        <p className="muted">The 5-4-3-2-1 exercise uses your senses to bring you back when your thoughts race.</p>
      )}
      {at !== null && !done && (
        <p className="grounding" aria-live="polite">
          <strong>{SENSES[at].n}</strong> {SENSES[at].text}
          <span className="muted small">Take your time. Name them in your head or out loud.</span>
        </p>
      )}
      {done && <p aria-live="polite">You’re here, now. Notice your feet on the floor.</p>}
      <button
        type="button"
        className={at === null || done ? 'ghost' : 'primary'}
        onClick={() => setAt(at === null || done ? 0 : at + 1)}
      >
        {at === null ? 'Start' : done ? 'Again' : 'Next'}
      </button>
    </div>
  )
}

/** Exercises that run entirely on the device. */
export default function CalmTools() {
  return (
    <div className="calm-grid">
      <Breathing />
      <Grounding />
    </div>
  )
}
