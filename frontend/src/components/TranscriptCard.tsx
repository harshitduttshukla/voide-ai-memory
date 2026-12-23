import { Trash2 } from 'lucide-react'
import type { TranscriptItem } from '../types'
import { formatLocalDateTime } from '../utils/time'

interface TranscriptCardProps {
  transcript: TranscriptItem
  onDelete?: (id: number) => void
  showDate?: boolean
}

export function TranscriptCard({ transcript, onDelete }: TranscriptCardProps) {
  const isSystem = transcript.audio_source === 'system'
  return (
    <div className="rounded-lg border border-zinc-800/90 bg-zinc-950/60 p-3.5">
      <div className="flex items-center justify-between gap-2 text-xs text-zinc-400">
        <div className="flex flex-wrap items-center gap-2">
          <span
            className={`rounded px-1.5 py-0.5 font-medium uppercase ${
              isSystem
                ? 'bg-sky-500/15 text-sky-300'
                : 'bg-emerald-500/15 text-emerald-300'
            }`}
          >
            {transcript.audio_source}
          </span>
          <span>{formatLocalDateTime(transcript.start_time)}</span>
          <span className="rounded bg-zinc-800 px-1.5 py-0.5 text-zinc-300">
            {transcript.language}
          </span>
          {transcript.confidence !== null && (
            <span className="text-zinc-500">
              conf {Math.round(transcript.confidence * 100)}%
            </span>
          )}
          <span className="text-zinc-600">#{transcript.id}</span>
        </div>
        {onDelete && (
          <button
            type="button"
            onClick={() => onDelete(transcript.id)}
            title="Delete transcript and embedding"
            className="rounded p-1 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
      <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-zinc-200">
        {transcript.original_text}
      </p>
    </div>
  )
}
