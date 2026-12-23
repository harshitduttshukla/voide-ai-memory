import { ChevronDown, ChevronRight, Link2, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { TranscriptCard } from '../components/TranscriptCard'
import type { MemoryEventItem } from '../types'
import { formatLocalTimeRange } from '../utils/time'

const CATEGORIES = [
  'All',
  'Learning',
  'Work',
  'Coding',
  'Meeting',
  'Personal',
  'Finance',
  'Task',
  'General',
]

export function TimelinePage() {
  const [events, setEvents] = useState<MemoryEventItem[]>([])
  const [category, setCategory] = useState('All')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [expanded, setExpanded] = useState<Record<number, boolean>>({})
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const loadEvents = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await api.getMemories({
        category: category === 'All' ? undefined : category,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        limit: 100,
      })
      setEvents(res.items)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load timeline')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void loadEvents()
  }, [category, startDate, endDate])

  const handleDeleteEvent = async (id: number) => {
    await api.deleteMemoryEvent(id)
    await loadEvents()
  }

  const handleDeleteTranscript = async (id: number) => {
    await api.deleteTranscript(id)
    await loadEvents()
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4 rounded-xl border border-zinc-800 bg-zinc-900/50 p-4">
        <div className="flex flex-wrap gap-1.5">
          {CATEGORIES.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setCategory(cat)}
              className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
                category === cat
                  ? 'bg-zinc-100 text-zinc-900'
                  : 'border border-zinc-800 bg-zinc-950 text-zinc-400 hover:text-zinc-200'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <label className="text-zinc-400">
            From{' '}
            <input
              type="date"
              value={startDate}
              onChange={(e) => setStartDate(e.target.value)}
              className="ml-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-zinc-200"
            />
          </label>
          <label className="text-zinc-400">
            To{' '}
            <input
              type="date"
              value={endDate}
              onChange={(e) => setEndDate(e.target.value)}
              className="ml-1 rounded border border-zinc-700 bg-zinc-950 px-2 py-1 text-zinc-200"
            />
          </label>
          {(startDate || endDate) && (
            <button
              type="button"
              onClick={() => {
                setStartDate('')
                setEndDate('')
              }}
              className="rounded border border-zinc-700 px-2 py-1 text-zinc-300 hover:bg-zinc-800"
            >
              Clear
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {loading && events.length === 0 ? (
        <p className="text-sm text-zinc-500">Loading chronological timeline...</p>
      ) : events.length === 0 ? (
        <div className="rounded-xl border border-zinc-800 bg-zinc-900/40 p-8 text-center text-sm text-zinc-500">
          No memory events match the current filters.
        </div>
      ) : (
        <div className="space-y-4">
          {events.map((ev) => {
            const isOpen = Boolean(expanded[ev.id])
            return (
              <article
                key={ev.id}
                className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-5"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="rounded bg-zinc-800 px-2 py-0.5 font-medium text-zinc-200">
                        {ev.category}
                      </span>
                      {ev.is_important && (
                        <span className="rounded bg-emerald-500/15 px-2 py-0.5 text-emerald-300">
                          Important
                        </span>
                      )}
                      <span className="text-zinc-400">
                        {formatLocalTimeRange(ev.start_time, ev.end_time)}
                      </span>
                    </div>
                    <h3 className="mt-2 text-base font-semibold text-zinc-100">{ev.title}</h3>
                  </div>

                  <button
                    type="button"
                    onClick={() => void handleDeleteEvent(ev.id)}
                    title="Delete memory event and embedding"
                    className="rounded p-1.5 text-zinc-500 hover:bg-zinc-800 hover:text-rose-400"
                  >
                    <Trash2 className="h-4 w-4" />
                  </button>
                </div>

                <p className="mt-2 text-sm text-zinc-200">{ev.summary}</p>
                {ev.detailed_notes && (
                  <p className="mt-2 whitespace-pre-wrap text-xs leading-relaxed text-zinc-400">
                    {ev.detailed_notes}
                  </p>
                )}

                {ev.keywords.length > 0 && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    {ev.keywords.map((kw, i) => (
                      <span
                        key={i}
                        className="rounded border border-zinc-800 bg-zinc-950 px-2 py-0.5 text-xs text-zinc-400"
                      >
                        {kw}
                      </span>
                    ))}
                  </div>
                )}

                {ev.linked_events && ev.linked_events.length > 0 && (
                  <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-zinc-800/70 pt-3 text-xs">
                    <span className="inline-flex items-center gap-1 text-zinc-400">
                      <Link2 className="h-3.5 w-3.5" />
                      Related Memories:
                    </span>
                    {ev.linked_events.map((lk) => (
                      <span
                        key={lk.id}
                        className="rounded border border-emerald-500/25 bg-emerald-500/10 px-2 py-0.5 text-emerald-300"
                      >
                        #{lk.id} {lk.title} ({Math.round(lk.similarity_score * 100)}%)
                      </span>
                    ))}
                  </div>
                )}

                {ev.transcripts && ev.transcripts.length > 0 && (
                  <div className="mt-3 border-t border-zinc-800/70 pt-3">
                    <button
                      type="button"
                      onClick={() =>
                        setExpanded((prev) => ({ ...prev, [ev.id]: !prev[ev.id] }))
                      }
                      className="inline-flex items-center gap-1 text-xs font-medium text-zinc-300 hover:text-zinc-100"
                    >
                      {isOpen ? (
                        <ChevronDown className="h-4 w-4" />
                      ) : (
                        <ChevronRight className="h-4 w-4" />
                      )}
                      {isOpen ? 'Hide' : 'Show'} Original Transcripts ({ev.transcripts.length})
                    </button>
                    {isOpen && (
                      <div className="mt-3 space-y-2">
                        {ev.transcripts.map((tx) => (
                          <TranscriptCard
                            key={tx.id}
                            transcript={tx}
                            onDelete={(id) => void handleDeleteTranscript(id)}
                          />
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}
