/**
 * What Google's page sent back, from the end of the address ("#google-..."), or null.
 * Removes it from the address so a reload or a shared link doesn't repeat it.
 */
export function readGoogleResult(): string | null {
  const { hash, pathname, search } = window.location
  if (!hash.startsWith('#google-')) return null
  window.history.replaceState(null, '', pathname + search)
  return hash.slice('#google-'.length)
}

const NOTICES: Record<string, string> = {
  'connected=calendar': 'Google Calendar is connected. Reminders you save can now go there too.',
  'connected=calendar_read': 'HealAura can now see what your week looks like.',
  'connected=drive': 'Google Drive is connected. You can save your diary from “Daily life”.',
  'error=cancelled': 'Google wasn’t connected. You can try again any time.',
  'error=expired': 'That took too long, or was opened in another browser. Please try again.',
  'error=notallowed': 'That permission wasn’t ticked on Google’s page, so nothing was connected.',
  'error=unverified': 'Google hasn’t verified that email address, so it can’t be used to sign in.',
  'error=usepassword': 'You already have an account with this email. Please sign in with your password.',
}

/** A sentence for the person, or null when there's nothing to say. */
export function googleNotice(result: string | null): string | null {
  if (!result || result.startsWith('signin=')) return null
  return NOTICES[result] ?? 'Something went wrong with Google. Please try again.'
}
