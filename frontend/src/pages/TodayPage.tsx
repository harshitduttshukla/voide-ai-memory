import { AlertTriangle, RefreshCw, Sparkles, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { RecordingControls } from '../components/RecordingControls'
import { TranscriptCard } from '../components/TranscriptCard'
import type {
  DailySummaryItem,
  JobItem,
  MemoryEventItem,
  QueueStats,
  RecordingStatus,
  TranscriptItem,
} from '../types'
import { formatLocalTimeRange, todayLocalDateString } from '../utils/time'

interface TodayPageProps {
  recordingStatus: RecordingStatus
  onRefreshGlobal: () => Promise<void>
}

export function TodayPage({ recordingStatus, onRefreshGlobal }: TodayPageProps) {
  const todayStr = todayLocalDateString()
  const [busy, setBusy] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [transcripts, setTranscripts] = useState<TranscriptItem[]>([])
  const [events, setEvents] = useState<MemoryEventItem[]>([])
  const [summary, setSummary] = useState<DailySummaryItem | null>(null)
  const [queueStats, setQueueStats] = useState<QueueStats | null>(null)
  const [failedJobs, setFailedJobs] = useState<JobItem[]>([])

  const loadToday = async () => {
    try {
      const [txRes, evRes, sumRes, jobsRes, failedRes] = await Promise.all([
        api.getTranscripts({ date: todayStr, limit: 50 }),
        api.getMemories({ date: todayStr, limit: 30 }),
        api.getDailySummary(todayStr),
        api.getJobs(),
        api.getJobs('failed'),
      ])
      setTranscripts(txRes.items)
      setEvents(evRes.items)
      setSummary(sumRes.summary)
      setQueueStats(jobsRes.stats)
      setFailedJobs(failedRes.items)
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to load dashboard data')
    }
  }

  useEffect(() => {
    void loadToday()
    const timer = setInterval(() => {
      void loadToday()
    }, 5000)
    return () => clearInterval(timer)
  }, [todayStr])

  const runAction = async (fn: () => Promise<unknown>) => {
    setBusy(true)
    setActionError(null)
    try {
      await fn()
      await Promise.all([onRefreshGlobal(), loadToday()])
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Action failed')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      {actionError && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {actionError}
        </div>
      )}

      {recordingStatus.alerts.length > 0 && (
        <div className="space-y-2">
          {recordingStatus.alerts.slice(-3).map((alert, idx) => (
            <div
              key={`${alert.code}-${idx}`}
              className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3.5 py-2 text-xs text-amber-200"
            >
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>{alert.message}</span>
            </div>
          ))}
        </div>
      )}

      <RecordingControls
        status={recordingStatus}
        busy={busy}
        onStart={() => void runAction(() => api.startRecording())}
        onPause={() => void runAction(() => api.pauseRecording())}
        onResume={() => void runAction(() => api.resumeRecording())}
        onStop={() => void runAction(() => api.stopRecording())}
        onToggleSource={(src, next) =>
          void runAction(() =>
            api.updateSettings(src === 'mic' ? { capture_mic: next } : { capture_system: next })
          )
        }
        onTogglePrivateMode={(enabled) => void runAction(() => api.setPrivateMode(enabled))}
        onRequestPermission={(target) => void runAction(() => api.requestPermission(target))}
      />

      {/* Queue & Expiring Failed Audio Status */}
      <div className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-4 text-sm">
            <span className="font-medium text-zinc-200">Transcription Queue</span>
            <span className="text-zinc-400">
              Pending: <strong className="text-zinc-100">{queueStats?.pending ?? 0}</strong>
            </span>
            <span className="text-zinc-400">
              Processing: <strong className="text-zinc-100">{queueStats?.processing ?? 0}</strong>
            </span>
            <span className="text-zinc-400">
              Completed: <strong className="text-emerald-300">{queueStats?.completed ?? 0}</strong>
            </span>
            <span className="text-zinc-400">
              Failed:{' '}
              <strong className={queueStats?.failed ? 'text-rose-400' : 'text-zinc-100'}>
                {queueStats?.failed ?? 0}
              </strong>
            </span>
            {queueStats?.last_rtf !== null && queueStats?.last_rtf !== undefined && (
              <span className="text-xs text-zinc-500">Last RTF: {queueStats.last_rtf}x</span>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction(() => api.processContextNow())}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-40"
            >
              <Sparkles className="h-3.5 w-3.5" />
              Process Context Now
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => void runAction(() => api.generateDailySummary(todayStr, true))}
              className="inline-flex items-center gap-1.5 rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-900 hover:bg-zinc-200 disabled:opacity-40"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Generate Summary
            </button>
          </div>
        </div>

        {(queueStats?.expiring_failed_audio?.length ?? 0) > 0 && (
          <div className="mt-3 rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
            {queueStats?.expiring_failed_audio.length} unrecoverable audio recording(s) have exceeded
            the retention limit and await retry or manual discard below.
          </div>
        )}

        {failedJobs.length > 0 && (
          <div className="mt-3 space-y-2 border-t border-zinc-800 pt-3">
            {failedJobs.map((job) => (
              <div
                key={job.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-rose-500/30 bg-rose-500/5 px-3 py-2 text-xs"
              >
                <div className="text-zinc-300">
                  Job #{job.id} ({job.audio_source}) · {job.error_message || 'Failed'}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void runAction(() => api.retryJob(job.id))}
                    className="rounded border border-zinc-700 px-2 py-1 text-zinc-200 hover:bg-zinc-800"
                  >
                    Retry
                  </button>
                  <button
                    type="button"
                    onClick={() => void runAction(() => api.discardJobAudio(job.id))}
                    className="inline-flex items-center gap-1 rounded border border-rose-500/40 px-2 py-1 text-rose-300 hover:bg-rose-500/20"
                  >
                    <Trash2 className="h-3 w-3" />
                    Discard Audio
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Daily Summary */}
        <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
              Daily Summary ({todayStr})
            </h2>
          </div>
          {!summary ? (
            <p className="mt-4 text-sm text-zinc-500">
              No daily summary generated for today yet. Record speech and click Generate Summary, or
              Voide will generate it automatically at the configured daily summary time.
            </p>
          ) : (
            <div className="mt-4 space-y-4 text-sm">
              <div>
                <h3 className="text-xs font-medium uppercase text-zinc-400">Overview</h3>
                <p className="mt-1 text-zinc-200">{summary.overview}</p>
              </div>
              {summary.learning_summary && (
                <div>
                  <h3 className="text-xs font-medium uppercase text-zinc-400">What I Learned</h3>
                  <p className="mt-1 text-zinc-300">{summary.learning_summary}</p>
                </div>
              )}
              {summary.important_events.length > 0 && (
                <div>
                  <h3 className="text-xs font-medium uppercase text-zinc-400">Important Events</h3>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-zinc-300">
                    {summary.important_events.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
              {summary.action_items.length > 0 && (
                <div>
                  <h3 className="text-xs font-medium uppercase text-zinc-400">Pending Tasks</h3>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-zinc-300">
                    {summary.action_items.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
              {summary.decisions.length > 0 && (
                <div>
                  <h3 className="text-xs font-medium uppercase text-zinc-400">Decisions</h3>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-zinc-300">
                    {summary.decisions.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
              {summary.possible_expenses.length > 0 && (
                <div>
                  <h3 className="text-xs font-medium uppercase text-zinc-400">
                    Possible Expenses (Unconfirmed)
                  </h3>
                  <ul className="mt-1 list-disc space-y-1 pl-4 text-amber-200/90">
                    {summary.possible_expenses.map((item, i) => (
                      <li key={i}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}
              {summary.detailed_summary && (
                <div>
                  <h3 className="text-xs font-medium uppercase text-zinc-400">Detailed Timeline</h3>
                  <p className="mt-1 whitespace-pre-wrap text-xs leading-relaxed text-zinc-400">
                    {summary.detailed_summary}
                  </p>
                </div>
              )}
            </div>
          )}
        </section>

        {/* Today's Important Events */}
        <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
          <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
            Today&apos;s Memory Events ({events.length})
          </h2>
          {events.length === 0 ? (
            <p className="mt-4 text-sm text-zinc-500">
              No structured events extracted yet today. Context runs automatically every 30 minutes
              or on demand.
            </p>
          ) : (
            <div className="mt-4 space-y-3">
              {events.map((ev) => (
                <div
                  key={ev.id}
                  className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-3.5"
                >
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <span className="rounded bg-zinc-800 px-2 py-0.5 font-medium text-zinc-200">
                      {ev.category}
                    </span>
                    <span className="text-zinc-500">
                      {formatLocalTimeRange(ev.start_time, ev.end_time)}
                    </span>
                  </div>
                  <div className="mt-1.5 font-medium text-zinc-100">{ev.title}</div>
                  <p className="mt-1 text-sm text-zinc-300">{ev.summary}</p>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>

      {/* Recent Transcripts */}
      <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
        <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
          Recent Transcripts Today ({transcripts.length})
        </h2>
        {transcripts.length === 0 ? (
          <p className="mt-4 text-sm text-zinc-500">
            No transcripts recorded today yet. Click Start above and speak into your microphone.
          </p>
        ) : (
          <div className="mt-4 space-y-2.5">
            {transcripts.map((tx) => (
              <TranscriptCard
                key={tx.id}
                transcript={tx}
                onDelete={(id) => void runAction(() => api.deleteTranscript(id))}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
