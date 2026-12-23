import type { VoiceOption } from '../api'

interface VoiceSelectProps {
  voice: string
  voices: VoiceOption[]
  onChange: (id: string) => void
}

export default function VoiceSelect({ voice, voices, onChange }: VoiceSelectProps) {
  return (
    <select className="voice-select" value={voice} onChange={(e) => onChange(e.target.value)} aria-label="Reply voice">
      {(['Indian', 'International'] as const).map((family) => (
        <optgroup key={family} label={family === 'Indian' ? 'Indian · all languages' : 'International · English'}>
          {voices
            .filter((v) => v.family === family)
            .map((v) => (
              <option key={v.id} value={v.id} disabled={!v.available}>
                {v.label} ({v.gender === 'f' ? 'female' : 'male'})
                {v.available ? '' : ' · not enabled yet'}
              </option>
            ))}
        </optgroup>
      ))}
    </select>
  )
}
