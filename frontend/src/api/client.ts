import type {
  AppSettings,
  AskMemoryResponse,
  DailySummaryItem,
  HealthResponse,
  JobItem,
  MemoryEventItem,
  QueueStats,
  RecordingStatus,
  TranscriptItem,
} from '../types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) },
    ...init,
  })
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const data = await res.json()
      if (data?.detail) detail = String(data.detail)
    } catch {
      // ignore non-json error bodies
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export const api = {
  getRecordingStatus: () => request<RecordingStatus>('/api/recording/status'),
  startRecording: (mic?: boolean, system?: boolean) =>
    request<RecordingStatus>('/api/recording/start', {
      method: 'POST',
      body: JSON.stringify({ mic, system }),
    }),
  pauseRecording: () => request<RecordingStatus>('/api/recording/pause', { method: 'POST' }),
  resumeRecording: () => request<RecordingStatus>('/api/recording/resume', { method: 'POST' }),
  stopRecording: () => request<RecordingStatus>('/api/recording/stop', { method: 'POST' }),
  requestPermission: (target: 'mic' | 'system') =>
    request<Record<string, unknown>>(`/api/recording/permissions/${target}`, { method: 'POST' }),

  setPrivateMode: (enabled: boolean) =>
    request<RecordingStatus>('/api/privacy/private-mode', {
      method: 'POST',
      body: JSON.stringify({ enabled }),
    }),

  getTranscripts: (params?: { date?: string; audio_source?: string; limit?: number }) => {
    const sp = new URLSearchParams()
    if (params?.date) sp.set('date', params.date)
    if (params?.audio_source) sp.set('audio_source', params.audio_source)
    if (params?.limit) sp.set('limit', String(params.limit))
    return request<{ items: TranscriptItem[]; total: number }>(`/api/transcripts?${sp.toString()}`)
  },
  deleteTranscript: (id: number) =>
    request<{ deleted: boolean }>(`/api/transcripts/${id}`, { method: 'DELETE' }),

  getJobs: (status?: string) => {
    const sp = new URLSearchParams()
    if (status) sp.set('status', status)
    return request<{ stats: QueueStats; items: JobItem[] }>(`/api/jobs?${sp.toString()}`)
  },
  retryJob: (id: number) => request<{ retried: boolean }>(`/api/jobs/${id}/retry`, { method: 'POST' }),
  discardJobAudio: (id: number) =>
    request<{ discarded: boolean }>(`/api/jobs/${id}/audio`, { method: 'DELETE' }),

  getMemories: (params?: {
    date?: string
    start_date?: string
    end_date?: string
    category?: string
    important_only?: boolean
    limit?: number
  }) => {
    const sp = new URLSearchParams()
    if (params?.date) sp.set('date', params.date)
    if (params?.start_date) sp.set('start_date', params.start_date)
    if (params?.end_date) sp.set('end_date', params.end_date)
    if (params?.category) sp.set('category', params.category)
    if (params?.important_only) sp.set('important_only', 'true')
    if (params?.limit) sp.set('limit', String(params.limit))
    return request<{ items: MemoryEventItem[]; total: number }>(`/api/memories?${sp.toString()}`)
  },
  processContextNow: () =>
    request<{ processed_transcripts: number; created_events: number }>('/api/memories/process-now', {
      method: 'POST',
    }),
  deleteMemoryEvent: (id: number) =>
    request<{ deleted: boolean }>(`/api/memories/${id}`, { method: 'DELETE' }),

  getDailySummary: (dateStr: string) =>
    request<{ summary: DailySummaryItem | null }>(`/api/summaries/${dateStr}`),
  generateDailySummary: (dateStr: string, force = true) =>
    request<{ generated: boolean; summary: DailySummaryItem | null }>(
      `/api/summaries/${dateStr}/generate`,
      { method: 'POST', body: JSON.stringify({ force }) }
    ),

  searchMemories: (params: {
    q: string
    mode: 'hybrid' | 'semantic' | 'keyword'
    start_date?: string
    end_date?: string
  }) => {
    const sp = new URLSearchParams({ q: params.q, mode: params.mode })
    if (params.start_date) sp.set('start_date', params.start_date)
    if (params.end_date) sp.set('end_date', params.end_date)
    return request<{ memory_events: MemoryEventItem[]; transcripts: TranscriptItem[] }>(
      `/api/search?${sp.toString()}`
    )
  },

  askMyMemory: (question: string, startDate?: string, endDate?: string) =>
    request<AskMemoryResponse>('/api/ask', {
      method: 'POST',
      body: JSON.stringify({
        question,
        start_date: startDate || null,
        end_date: endDate || null,
      }),
    }),

  getSettings: () =>
    request<{ settings: AppSettings; whisper_presets: Record<string, string> }>('/api/settings'),
  updateSettings: (updates: Partial<AppSettings>) =>
    request<{ settings: AppSettings; whisper_presets: Record<string, string> }>('/api/settings', {
      method: 'PUT',
      body: JSON.stringify({ updates }),
    }),

  getHealth: () => request<HealthResponse>('/api/health'),
}
