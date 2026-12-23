import { MessageSquare, Search } from 'lucide-react'
import { FormEvent, useState } from 'react'
import { api } from '../api/client'
import { TranscriptCard } from '../components/TranscriptCard'
import type { AskMemoryResponse, MemoryEventItem, TranscriptItem } from '../types'
import { formatLocalTimeRange } from '../utils/time'

const EXAMPLE_QUESTIONS = [
  'What did I learn today?',
  'What did I study yesterday?',
  'What tasks did I mention today?',
  'What have I learned about Docker?',
  'What important decisions did I make this month?',
]

export function SearchPage() {
  const [query, setQuery] = useState('')
  const [mode, setMode] = useState<'hybrid' | 'semantic' | 'keyword'>('hybrid')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [searching, setSearching] = useState(false)
  const [searchEvents, setSearchEvents] = useState<MemoryEventItem[]>([])
  const [searchTranscripts, setSearchTranscripts] = useState<TranscriptItem[]>([])
  const [hasSearched, setHasSearched] = useState(false)

  const [question, setQuestion] = useState('')
  const [asking, setAsking] = useState(false)
  const [qaResult, setQaResult] = useState<AskMemoryResponse | null>(null)
  const [error, setError] = useState<string | null>(null)

  const handleSearch = async (e?: FormEvent) => {
    if (e) e.preventDefault()
    if (!query.trim()) return
    setSearching(true)
    setError(null)
    try {
      const res = await api.searchMemories({
        q: query.trim(),
        mode,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
      })
      setSearchEvents(res.memory_events)
      setSearchTranscripts(res.transcripts)
      setHasSearched(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed')
    } finally {
      setSearching(false)
    }
  }

  const runAsk = async (qText: string) => {
    if (!qText.trim()) return
    setQuestion(qText)
    setAsking(true)
    setError(null)
    try {
      const res = await api.askMyMemory(qText.trim(), startDate || undefined, endDate || undefined)
      setQaResult(res)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ask My Memory failed')
    } finally {
      setAsking(false)
    }
  }

  return (
    <div className="space-y-6">
      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">
          {error}
        </div>
      )}

      {/* Ask My Memory */}
      <section className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-5">
        <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
          <MessageSquare className="h-4 w-4 text-emerald-400" />
          Ask My Memory
        </div>
        <p className="mt-1 text-xs text-zinc-400">
          Retrieves relevant transcripts and memory events locally, then synthesizes a grounded
          answer with timestamps and source IDs via Ollama.
        </p>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            void runAsk(question)
          }}
          className="mt-3 flex flex-wrap gap-2"
        >
          <input
            type="text"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask about your days, learnings, decisions, or conversations..."
            className="min-w-[260px] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3.5 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-emerald-500 focus:outline-none"
          />
          <button
            type="submit"
            disabled={asking || !question.trim()}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
          >
            {asking ? 'Thinking...' : 'Ask'}
          </button>
        </form>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {EXAMPLE_QUESTIONS.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => void runAsk(ex)}
              className="rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 text-xs text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
            >
              {ex}
            </button>
          ))}
        </div>

        {qaResult && (
          <div className="mt-4 space-y-4 rounded-lg border border-zinc-800 bg-zinc-950/70 p-4">
            <div className="flex items-center justify-between text-xs text-zinc-500">
              <span>{qaResult.found ? 'Grounded Local Answer' : 'No Match Found'}</span>
              <span>{qaResult.latency_sec}s</span>
            </div>
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-zinc-100">
              {qaResult.answer}
            </p>
            {(qaResult.memory_events.length > 0 || qaResult.transcripts.length > 0) && (
              <div className="space-y-2 border-t border-zinc-800 pt-3">
                <div className="text-xs font-medium uppercase text-zinc-400">Source References</div>
                {qaResult.memory_events.map((ev) => (
                  <div
                    key={`qa-ev-${ev.id}`}
                    className="rounded border border-zinc-800 bg-zinc-900/50 px-3 py-2 text-xs text-zinc-300"
                  >
                    <strong>Memory #{ev.id}</strong> ({ev.category}) ·{' '}
                    {formatLocalTimeRange(ev.start_time, ev.end_time)} — {ev.title}
                  </div>
                ))}
                {qaResult.transcripts.map((tx) => (
                  <TranscriptCard key={`qa-tx-${tx.id}`} transcript={tx} />
                ))}
              </div>
            )}
          </div>
        )}
      </section>

      {/* Semantic & Keyword Search */}
      <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
        <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
          <Search className="h-4 w-4 text-zinc-400" />
          Search Historical Memories
        </div>

        <form onSubmit={(e) => void handleSearch(e)} className="mt-3 flex flex-wrap gap-2">
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search concepts or exact words (English, Hindi, Hinglish)..."
            className="min-w-[240px] flex-1 rounded-lg border border-zinc-700 bg-zinc-950 px-3.5 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:border-zinc-500 focus:outline-none"
          />
          <select
            value={mode}
            onChange={(e) => setMode(e.target.value as 'hybrid' | 'semantic' | 'keyword')}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-200"
          >
            <option value="hybrid">Hybrid (Semantic + Keyword)</option>
            <option value="semantic">Semantic (sqlite-vec)</option>
            <option value="keyword">Keyword (FTS5)</option>
          </select>
          <input
            type="date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-2 text-xs text-zinc-200"
          />
          <input
            type="date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="rounded-lg border border-zinc-700 bg-zinc-950 px-2.5 py-2 text-xs text-zinc-200"
          />
          <button
            type="submit"
            disabled={searching || !query.trim()}
            className="rounded-lg bg-zinc-100 px-4 py-2 text-sm font-medium text-zinc-900 hover:bg-zinc-200 disabled:opacity-40"
          >
            {searching ? 'Searching...' : 'Search'}
          </button>
        </form>

        {hasSearched && (
          <div className="mt-5 grid gap-5 lg:grid-cols-2">
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Memory Events ({searchEvents.length})
              </h3>
              <div className="mt-2.5 space-y-2.5">
                {searchEvents.length === 0 ? (
                  <p className="text-xs text-zinc-500">No matching memory events.</p>
                ) : (
                  searchEvents.map((ev) => (
                    <div
                      key={ev.id}
                      className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-3.5"
                    >
                      <div className="flex items-center justify-between text-xs text-zinc-400">
                        <span className="rounded bg-zinc-800 px-2 py-0.5 text-zinc-200">
                          {ev.category}
                        </span>
                        <span>
                          {formatLocalTimeRange(ev.start_time, ev.end_time)}
                          {ev.score !== undefined ? ` · score ${ev.score.toFixed(2)}` : ''}
                        </span>
                      </div>
                      <div className="mt-1.5 text-sm font-medium text-zinc-100">{ev.title}</div>
                      <p className="mt-1 text-xs text-zinc-300">{ev.summary}</p>
                    </div>
                  ))
                )}
              </div>
            </div>

            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Original Transcripts ({searchTranscripts.length})
              </h3>
              <div className="mt-2.5 space-y-2.5">
                {searchTranscripts.length === 0 ? (
                  <p className="text-xs text-zinc-500">No matching transcripts.</p>
                ) : (
                  searchTranscripts.map((tx) => <TranscriptCard key={tx.id} transcript={tx} />)
                )}
              </div>
            </div>
          </div>
        )}
      </section>
    </div>
  )
}
