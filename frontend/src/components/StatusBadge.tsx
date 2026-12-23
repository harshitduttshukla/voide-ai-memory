import type { RecordingState } from '../types'

interface StatusBadgeProps {
  state: RecordingState
}

export function StatusBadge({ state }: StatusBadgeProps) {
  const styles: Record<RecordingState, { label: string; badge: string; dot: string }> = {
    recording: {
      label: 'Recording',
      badge: 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300',
      dot: 'bg-emerald-400',
    },
    paused: {
      label: 'Paused',
      badge: 'border-amber-500/40 bg-amber-500/10 text-amber-300',
      dot: 'bg-amber-400',
    },
    private_mode: {
      label: 'Private Mode',
      badge: 'border-rose-500/40 bg-rose-500/10 text-rose-300',
      dot: 'bg-rose-400',
    },
    stopped: {
      label: 'Idle',
      badge: 'border-zinc-700 bg-zinc-900 text-zinc-400',
      dot: 'bg-zinc-500',
    },
  }
  const s = styles[state]
  return (
    <span className={`inline-flex items-center gap-2 rounded-full border px-2.5 py-1 text-xs font-medium ${s.badge}`}>
      <span className={`h-2 w-2 rounded-full ${s.dot}`} />
      {s.label}
    </span>
  )
}
