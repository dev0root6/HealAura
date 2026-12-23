import { useState } from 'react'
import { ChevronRight, LogOut, MessagesSquare, Moon, UserRound, Volume2 } from 'lucide-react'
import type { ChatMode, User } from '../api'
import type { useVoiceReply } from '../hooks/useVoiceReply'
import { currentTheme, setTheme } from '../theme'
import Sheet from './Sheet'
import VoiceSelect from './VoiceSelect'

interface AccountSheetProps {
  user: User
  voice: ReturnType<typeof useVoiceReply>
  chatMode: ChatMode
  onChatMode: (mode: ChatMode) => void
  onProfile: () => void
  onLogout: () => void
  onClose: () => void
}

/** Phone only: the account and settings that sit in the page header on bigger screens. */
export default function AccountSheet({
  user,
  voice,
  chatMode,
  onChatMode,
  onProfile,
  onLogout,
  onClose,
}: AccountSheetProps) {
  const [dark, setDark] = useState(() => currentTheme() === 'dark')

  function toggleDark() {
    setTheme(dark ? 'light' : 'dark')
    setDark(!dark)
  }

  return (
    <Sheet title={user.preferred_name || user.username} onClose={onClose}>
      <button type="button" className="row" onClick={onProfile}>
        <UserRound size={20} aria-hidden="true" />
        <span>Profile and Google</span>
        <ChevronRight size={18} aria-hidden="true" />
      </button>
      <button type="button" className="row" role="switch" aria-checked={dark} onClick={toggleDark}>
        <Moon size={20} aria-hidden="true" />
        <span>Dark mode</span>
        <i className="switch" aria-hidden="true" />
      </button>
      <button type="button" className="row" role="switch" aria-checked={voice.enabled} onClick={voice.toggle}>
        <Volume2 size={20} aria-hidden="true" />
        <span>Read replies aloud</span>
        <i className="switch" aria-hidden="true" />
      </button>
      {voice.enabled && voice.voices.length > 0 && (
        <VoiceSelect voice={voice.voice} voices={voice.voices} onChange={voice.setVoice} />
      )}
      <div className="row">
        <MessagesSquare size={20} aria-hidden="true" />
        <span>Replies</span>
        <div className="segments" role="radiogroup" aria-label="Reply style">
          {(
            [
              ['short', 'Short'],
              ['long', 'Chatty'],
            ] as const
          ).map(([id, label]) => (
            <button key={id} type="button" role="radio" aria-checked={chatMode === id} onClick={() => onChatMode(id)}>
              {label}
            </button>
          ))}
        </div>
      </div>
      <button type="button" className="row danger" onClick={onLogout}>
        <LogOut size={20} aria-hidden="true" />
        <span>Sign out</span>
      </button>
    </Sheet>
  )
}
