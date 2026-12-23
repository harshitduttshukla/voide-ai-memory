export type RecordingState = 'stopped' | 'recording' | 'paused' | 'private_mode'

export interface RecordingStatus {
  state: RecordingState
  active_session_id: number | null
  private_mode: boolean
  capture_mic: boolean
  capture_system: boolean
  active_device_name: string | null
  permissions: {
    mic: string
    system_audio: string
    helper_available: boolean
  }
  input_devices: Array<{ id: string; name: string; is_default: boolean }>
  is_speaking: Record<string, boolean>
  alerts: Array<{ level: string; code: string; message: string; timestamp: string }>
}

export interface TranscriptItem {
  id: number
  job_id?: number
  session_id?: number
  audio_source: string
  original_text: string
  language: string
  confidence: number | null
  processing_status?: string
  context_processed_at?: string | null
  start_time: string
  end_time: string
  created_at?: string
  score?: number
}

export interface LinkedEventRef {
  id: number
  title: string
  category: string
  start_time: string
  similarity_score: number
  relationship_type: string
}

export interface MemoryEventItem {
  id: number
  category: string
  title: string
  summary: string
  detailed_notes: string
  start_time: string
  end_time: string
  keywords: string[]
  structured_data?: {
    action_items?: string[]
    decisions?: string[]
    possible_expenses?: string[]
    learning_points?: string[]
  }
  is_important: boolean
  created_at?: string
  updated_at?: string
  linked_events?: LinkedEventRef[]
  transcripts?: TranscriptItem[]
  score?: number
}

export interface DailySummaryItem {
  id: number
  date: string
  overview: string
  learning_summary: string
  important_events: string[]
  action_items: string[]
  decisions: string[]
  possible_expenses: string[]
  detailed_summary: string
  transcript_refs: Array<{ transcript_id: number; start_time: string; audio_source: string }>
  created_at: string
  updated_at: string
}

export interface QueueStats {
  pending: number
  processing: number
  completed: number
  failed: number
  is_busy: boolean
  last_latency_sec: number | null
  last_rtf: number | null
  last_error: string | null
  expiring_failed_audio: Array<{
    job_id: number
    audio_path: string
    created_at: string
    notified_at: string
    error_message: string | null
  }>
}

export interface JobItem {
  id: number
  session_id: number
  audio_source: string
  status: string
  retry_count: number
  error_message: string | null
  start_time: string
  end_time: string
  created_at: string
  completed_at: string | null
  audio_deleted_at: string | null
}

export interface AppSettings {
  whisper_model: string
  language_mode: string
  ollama_model: string
  embedding_model: string
  silence_threshold_sec: number
  min_speech_ms: number
  pre_roll_ms: number
  post_roll_ms: number
  max_chunk_sec: number
  vad_threshold: number
  context_interval_min: number
  daily_summary_time: string
  failed_audio_retention_hours: number
  similarity_threshold: number
  capture_mic: boolean
  capture_system: boolean
  private_mode: boolean
  redact_sensitive_info: boolean
  offline_only: boolean
}

export interface HealthResponse {
  status: string
  ollama: { available: boolean; models: string[]; error: string | null }
  queue: QueueStats
  context_processor: {
    last_run_at: string | null
    last_latency_sec: number | null
    last_error: string | null
  }
  daily_summary: { last_error: string | null }
  recording: RecordingStatus
  system: {
    architecture: string
    macos_version: string
    process_rss_mb: number
    process_cpu_percent: number
    system_memory_used_gb: number
    system_memory_total_gb: number
    disk_free_gb: number
    temp_audio_files: number
    temp_audio_kb: number
    storage_locations: { database_path: string; temp_audio_dir: string }
    filevault_status: string
    telemetry_disabled: boolean
  }
}

export interface AskMemoryResponse {
  answer: string
  found: boolean
  memory_events: MemoryEventItem[]
  transcripts: TranscriptItem[]
  latency_sec: number
}
