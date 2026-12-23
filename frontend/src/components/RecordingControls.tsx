import { Mic, Monitor, Pause, Play, ShieldAlert, Square } from 'lucide-react'
import type { RecordingStatus } from '../types'
import { StatusBadge } from './StatusBadge'

interface RecordingControlsProps {
  status: RecordingStatus
  busy: boolean
  onStart: () => void
  onPause: () => void
  onResume: () => void
  onStop: () => void
  onToggleSource: (source: 'mic' | 'system', next: boolean) => void
  onTogglePrivateMode: (enabled: boolean) => void
  onRequestPermission: (target: 'mic' | 'system') => void
}

export function RecordingControls({
  status,
  busy,
  onStart,
  onPause,
  onResume,
  onStop,
  onToggleSource,
  onTogglePrivateMode,
  onRequestPermission,
}: RecordingControlsProps) {
  const isRecording = status.state === 'recording'
  const isPaused = status.state === 'paused'
  const isPrivate = status.private_mode

  return (
    <div className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <StatusBadge state={status.state} />
          <span className="text-sm text-zinc-400">
            {status.active_device_name
              ? `Input: ${status.active_device_name}`
              : 'No active input device detected'}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(status.state === 'stopped' || isPrivate) && (
            <button
              type="button"
              disabled={busy || isPrivate}
              onClick={onStart}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Play className="h-4 w-4" />
              Start
            </button>
          )}
          {isRecording && (
            <button
              type="button"
              disabled={busy}
              onClick={onPause}
              className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3.5 py-1.5 text-sm font-medium text-amber-200 hover:bg-amber-500/25 disabled:opacity-40"
            >
              <Pause className="h-4 w-4" />
              Pause
            </button>
          )}
          {isPaused && (
            <button
              type="button"
              disabled={busy || isPrivate}
              onClick={onResume}
              className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3.5 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
            >
              <Play className="h-4 w-4" />
              Resume
            </button>
          )}
          {(isRecording || isPaused) && (
            <button
              type="button"
              disabled={busy}
              onClick={onStop}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3.5 py-1.5 text-sm font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-40"
            >
              <Square className="h-4 w-4" />
              Stop
            </button>
          )}
          <button
            type="button"
            disabled={busy}
            onClick={() => onTogglePrivateMode(!isPrivate)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-sm font-medium ${
              isPrivate
                ? 'border-rose-500/50 bg-rose-500/20 text-rose-200 hover:bg-rose-500/30'
                : 'border-zinc-700 bg-zinc-900 text-zinc-300 hover:bg-zinc-800'
            }`}
          >
            <ShieldAlert className="h-4 w-4" />
            {isPrivate ? 'Disable Private Mode' : 'Private Mode'}
          </button>
        </div>
      </div>

      <div className="mt-4 grid gap-3 border-t border-zinc-800/80 pt-4 sm:grid-cols-2">
        <div className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/60 px-3.5 py-2.5">
          <div className="flex items-center gap-2.5">
            <Mic className={`h-4 w-4 ${status.capture_mic ? 'text-emerald-400' : 'text-zinc-500'}`} />
            <div>
              <div className="text-sm font-medium text-zinc-200">Microphone</div>
              <div className="text-xs text-zinc-400">
                Permission: <span className="text-zinc-300">{status.permissions.mic}</span>
                {status.is_speaking.mic ? ' · Speech active' : ''}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {status.permissions.mic !== 'authorized' && (
              <button
                type="button"
                onClick={() => onRequestPermission('mic')}
                className="rounded border border-zinc-700 px-2 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Grant
              </button>
            )}
            <button
              type="button"
              onClick={() => onToggleSource('mic', !status.capture_mic)}
              className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                status.capture_mic
                  ? 'bg-emerald-500/20 text-emerald-300'
                  : 'bg-zinc-800 text-zinc-400'
              }`}
            >
              {status.capture_mic ? 'On' : 'Off'}
            </button>
          </div>
        </div>

        <div className="flex items-center justify-between rounded-lg border border-zinc-800 bg-zinc-950/60 px-3.5 py-2.5">
          <div className="flex items-center gap-2.5">
            <Monitor className={`h-4 w-4 ${status.capture_system ? 'text-sky-400' : 'text-zinc-500'}`} />
            <div>
              <div className="text-sm font-medium text-zinc-200">System Audio (ScreenCaptureKit)</div>
              <div className="text-xs text-zinc-400">
                Permission: <span className="text-zinc-300">{status.permissions.system_audio}</span>
                {status.is_speaking.system ? ' · Audio active' : ''}
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {status.permissions.system_audio !== 'authorized' && (
              <button
                type="button"
                onClick={() => onRequestPermission('system')}
                className="rounded border border-zinc-700 px-2 py-1 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                Grant
              </button>
            )}
            <button
              type="button"
              onClick={() => onToggleSource('system', !status.capture_system)}
              className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                status.capture_system
                  ? 'bg-sky-500/20 text-sky-300'
                  : 'bg-zinc-800 text-zinc-400'
              }`}
            >
              {status.capture_system ? 'On' : 'Off'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
