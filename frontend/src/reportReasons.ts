import type { ReportReason } from './api'

export const REPORT_REASONS: { id: ReportReason; label: string }[] = [
  { id: 'hurtful', label: 'Hurtful or bullying' },
  { id: 'unsafe', label: 'Unsafe or sexual' },
  { id: 'spam', label: 'Spam' },
  { id: 'worried', label: 'I’m worried about this person' },
]
