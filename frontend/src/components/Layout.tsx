import type { ReactNode } from 'react'
import { CalendarDays, Clock, Search, Settings, ShieldAlert } from 'lucide-react'
import type { RecordingState } from '../types'
import { StatusBadge } from './StatusBadge'

export type NavTab = 'today' | 'timeline' | 'search' | 'settings'

interface LayoutProps {
  activeTab: NavTab
  onSelectTab: (tab: NavTab) => void
  recordingState: RecordingState
  privateMode: boolean
  ollamaAvailable: boolean
  pendingJobs: number
  onTogglePrivateMode: () => void
  children: ReactNode
}

const TABS: Array<{ id: NavTab; label: string; icon: typeof CalendarDays }> = [
  { id: 'today', label: 'Today', icon: CalendarDays },
  { id: 'timeline', label: 'Timeline', icon: Clock },
  { id: 'search', label: 'Memory Search', icon: Search },
  { id: 'settings', label: 'Settings', icon: Settings },
]

export function Layout({
  activeTab,
  onSelectTab,
  recordingState,
  privateMode,
  ollamaAvailable,
  pendingJobs,
  onTogglePrivateMode,
  children,
}: LayoutProps) {
  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="sticky top-0 z-20 border-b border-zinc-800/80 bg-zinc-950/90 backdrop-blur">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-3">
            <span className="text-base font-semibold tracking-tight text-zinc-100">
              Voide
            </span>
            <span className="hidden text-xs text-zinc-500 sm:inline">
              Local-First Personal Memory
            </span>
            <StatusBadge state={recordingState} />
          </div>

          <nav className="flex items-center gap-1">
            {TABS.map((tab) => {
              const Icon = tab.icon
              const active = activeTab === tab.id
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => onSelectTab(tab.id)}
                  className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium ${
                    active
                      ? 'bg-zinc-800 text-zinc-100'
                      : 'text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200'
                  }`}
                >
                  <Icon className="h-4 w-4" />
                  {tab.label}
                </button>
              )
            })}
          </nav>

          <div className="flex items-center gap-2 text-xs">
            <span
              className={`rounded-md border px-2 py-1 ${
                ollamaAvailable
                  ? 'border-zinc-800 bg-zinc-900 text-zinc-300'
                  : 'border-amber-500/40 bg-amber-500/10 text-amber-300'
              }`}
            >
              Ollama: {ollamaAvailable ? 'Ready' : 'Offline'}
            </span>
            {pendingJobs > 0 && (
              <span className="rounded-md border border-zinc-800 bg-zinc-900 px-2 py-1 text-zinc-300">
                Queue: {pendingJobs}
              </span>
            )}
            <button
              type="button"
              onClick={onTogglePrivateMode}
              title="Toggle Private Mode immediately"
              className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 font-medium ${
                privateMode
                  ? 'border-rose-500/40 bg-rose-500/15 text-rose-300'
                  : 'border-zinc-800 bg-zinc-900 text-zinc-400 hover:text-zinc-200'
              }`}
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              {privateMode ? 'Private' : 'Lock'}
            </button>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">{children}</main>
    </div>
  )
}
