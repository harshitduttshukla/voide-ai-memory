import { HardDrive, Save, ShieldCheck } from 'lucide-react'
import { FormEvent, useEffect, useState } from 'react'
import { api } from '../api/client'
import type { AppSettings, HealthResponse } from '../types'

interface SettingsPageProps {
  onRefreshGlobal: () => Promise<void>
}

export function SettingsPage({ onRefreshGlobal }: SettingsPageProps) {
  const [settings, setSettings] = useState<AppSettings | null>(null)
  const [presets, setPresets] = useState<Record<string, string>>({})
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [saving, setSaving] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const loadAll = async () => {
    try {
      const [sRes, hRes] = await Promise.all([api.getSettings(), api.getHealth()])
      setSettings(sRes.settings)
      setPresets(sRes.whisper_presets)
      setHealth(hRes)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load settings')
    }
  }

  useEffect(() => {
    void loadAll()
  }, [])

  const handleSave = async (e: FormEvent) => {
    e.preventDefault()
    if (!settings) return
    setSaving(true)
    setMessage(null)
    setError(null)
    try {
      const res = await api.updateSettings(settings)
      setSettings(res.settings)
      await Promise.all([onRefreshGlobal(), loadAll()])
      setMessage('Settings saved locally.')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update settings')
    } finally {
      setSaving(false)
    }
  }

  if (!settings) {
    return <p className="text-sm text-zinc-500">Loading settings...</p>
  }

  const installedOllamaModels = health?.ollama.models ?? []

  return (
    <div className="space-y-6">
      {message && (
        <div className="rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-sm text-emerald-200">
          {message}
        </div>
      )}
      {error && (
        <div className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-sm text-rose-200">
          {error}
        </div>
      )}

      <form onSubmit={(e) => void handleSave(e)} className="space-y-6">
        <div className="grid gap-6 md:grid-cols-2">
          {/* AI Models */}
          <section className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
              Local AI Models
            </h2>

            <label className="block text-xs text-zinc-400">
              Transcription Model (MLX Whisper)
              <select
                value={settings.whisper_model}
                onChange={(e) => setSettings({ ...settings, whisper_model: e.target.value })}
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
              >
                {Object.entries(presets).map(([key, repo]) => (
                  <option key={key} value={repo}>
                    {key} ({repo})
                  </option>
                ))}
              </select>
            </label>

            <label className="block text-xs text-zinc-400">
              Speech Language Mode
              <select
                value={settings.language_mode}
                onChange={(e) => setSettings({ ...settings, language_mode: e.target.value })}
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
              >
                <option value="auto">Auto-detect (English / Hindi / Multilingual)</option>
                <option value="en">English (en)</option>
                <option value="hi">Hindi (hi)</option>
                <option value="hinglish">Hinglish (Code-switched EN/HI)</option>
              </select>
            </label>

            <label className="block text-xs text-zinc-400">
              Local LLM (Ollama)
              {installedOllamaModels.length > 0 ? (
                <select
                  value={settings.ollama_model}
                  onChange={(e) => setSettings({ ...settings, ollama_model: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                >
                  {!installedOllamaModels.includes(settings.ollama_model) && (
                    <option value={settings.ollama_model}>{settings.ollama_model}</option>
                  )}
                  {installedOllamaModels.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={settings.ollama_model}
                  onChange={(e) => setSettings({ ...settings, ollama_model: e.target.value })}
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              )}
            </label>

            <label className="block text-xs text-zinc-400">
              Embedding Model
              <input
                type="text"
                value={settings.embedding_model}
                onChange={(e) => setSettings({ ...settings, embedding_model: e.target.value })}
                className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
              />
            </label>
          </section>

          {/* Audio & VAD */}
          <section className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
              Audio Capture &amp; VAD
            </h2>

            <div className="flex flex-wrap gap-4 text-sm">
              <label className="inline-flex items-center gap-2 text-zinc-200">
                <input
                  type="checkbox"
                  checked={settings.capture_mic}
                  onChange={(e) => setSettings({ ...settings, capture_mic: e.target.checked })}
                  className="rounded border-zinc-700 bg-zinc-950"
                />
                Capture Microphone
              </label>
              <label className="inline-flex items-center gap-2 text-zinc-200">
                <input
                  type="checkbox"
                  checked={settings.capture_system}
                  onChange={(e) => setSettings({ ...settings, capture_system: e.target.checked })}
                  className="rounded border-zinc-700 bg-zinc-950"
                />
                Capture System Audio
              </label>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <label className="block text-xs text-zinc-400">
                Silence Threshold (sec)
                <input
                  type="number"
                  step="0.5"
                  min="0.5"
                  max="30"
                  value={settings.silence_threshold_sec}
                  onChange={(e) =>
                    setSettings({ ...settings, silence_threshold_sec: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
              <label className="block text-xs text-zinc-400">
                Max Audio Chunk (sec)
                <input
                  type="number"
                  step="5"
                  min="5"
                  max="300"
                  value={settings.max_chunk_sec}
                  onChange={(e) =>
                    setSettings({ ...settings, max_chunk_sec: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
              <label className="block text-xs text-zinc-400">
                Min Speech (ms)
                <input
                  type="number"
                  step="50"
                  min="100"
                  max="10000"
                  value={settings.min_speech_ms}
                  onChange={(e) =>
                    setSettings({ ...settings, min_speech_ms: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
              <label className="block text-xs text-zinc-400">
                Pre / Post Roll (ms)
                <input
                  type="number"
                  step="50"
                  min="0"
                  max="5000"
                  value={settings.pre_roll_ms}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      pre_roll_ms: Number(e.target.value),
                      post_roll_ms: Number(e.target.value),
                    })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
            </div>
          </section>

          {/* Scheduling & Memory */}
          <section className="space-y-4 rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
              Memory &amp; Retention Schedule
            </h2>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-xs text-zinc-400">
                Context Processing (min)
                <input
                  type="number"
                  min="1"
                  max="240"
                  value={settings.context_interval_min}
                  onChange={(e) =>
                    setSettings({ ...settings, context_interval_min: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
              <label className="block text-xs text-zinc-400">
                Daily Summary Time
                <input
                  type="time"
                  value={settings.daily_summary_time}
                  onChange={(e) =>
                    setSettings({ ...settings, daily_summary_time: e.target.value })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
              <label className="block text-xs text-zinc-400">
                Failed Audio Retention (hours)
                <input
                  type="number"
                  min="1"
                  max="720"
                  value={settings.failed_audio_retention_hours}
                  onChange={(e) =>
                    setSettings({
                      ...settings,
                      failed_audio_retention_hours: Number(e.target.value),
                    })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
              <label className="block text-xs text-zinc-400">
                Link Similarity Threshold
                <input
                  type="number"
                  step="0.02"
                  min="0.3"
                  max="0.99"
                  value={settings.similarity_threshold}
                  onChange={(e) =>
                    setSettings({ ...settings, similarity_threshold: Number(e.target.value) })
                  }
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100"
                />
              </label>
            </div>
          </section>

          {/* Privacy */}
          <section className="space-y-3 rounded-xl border border-zinc-800 bg-zinc-900/50 p-5">
            <h2 className="text-sm font-semibold uppercase tracking-wider text-zinc-400">
              Privacy &amp; Security
            </h2>
            <label className="flex items-start gap-2.5 text-sm text-zinc-200">
              <input
                type="checkbox"
                checked={settings.private_mode}
                onChange={(e) => setSettings({ ...settings, private_mode: e.target.checked })}
                className="mt-1 rounded border-zinc-700 bg-zinc-950"
              />
              <span>
                <strong>Private Mode</strong>
                <span className="block text-xs text-zinc-400">
                  Immediately stops all audio capture and blocks recording until disabled.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-2.5 text-sm text-zinc-200">
              <input
                type="checkbox"
                checked={settings.redact_sensitive_info}
                onChange={(e) =>
                  setSettings({ ...settings, redact_sensitive_info: e.target.checked })
                }
                className="mt-1 rounded border-zinc-700 bg-zinc-950"
              />
              <span>
                <strong>Redact Sensitive Information</strong>
                <span className="block text-xs text-zinc-400">
                  Locally masks emails, phone numbers, card patterns, and API keys before saving.
                </span>
              </span>
            </label>
            <label className="flex items-start gap-2.5 text-sm text-zinc-200">
              <input
                type="checkbox"
                checked={settings.offline_only}
                onChange={(e) => setSettings({ ...settings, offline_only: e.target.checked })}
                className="mt-1 rounded border-zinc-700 bg-zinc-950"
              />
              <span>
                <strong>Strict Offline Model Mode</strong>
                <span className="block text-xs text-zinc-400">
                  Requires cached local Whisper/embedding weights without HuggingFace lookups.
                </span>
              </span>
            </label>
          </section>
        </div>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={saving}
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40"
          >
            <Save className="h-4 w-4" />
            {saving ? 'Saving...' : 'Save Settings'}
          </button>
        </div>
      </form>

      {/* Local Storage & Security Info */}
      {health && (
        <section className="rounded-xl border border-zinc-800 bg-zinc-900/50 p-5 text-xs text-zinc-300">
          <div className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
            <HardDrive className="h-4 w-4 text-zinc-400" />
            Local Storage, Telemetry &amp; Hardware
          </div>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <div className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-3">
              <div className="text-zinc-400">SQLite Database (WAL + sqlite-vec)</div>
              <div className="mt-1 break-all font-mono text-zinc-200">
                {health.system.storage_locations.database_path}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-3">
              <div className="text-zinc-400">Temporary Audio Buffer Directory</div>
              <div className="mt-1 break-all font-mono text-zinc-200">
                {health.system.storage_locations.temp_audio_dir}
              </div>
              <div className="mt-1 text-zinc-500">
                Files remaining: {health.system.temp_audio_files} ({health.system.temp_audio_kb} KB)
              </div>
            </div>
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-4 text-zinc-400">
            <span className="inline-flex items-center gap-1 text-emerald-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              FileVault: {health.system.filevault_status}
              {health.system.filevault_status === 'off' &&
                ' (Recommended: enable macOS FileVault disk encryption)'}
            </span>
            <span>Arch: {health.system.architecture}</span>
            <span>Backend RSS: {health.system.process_rss_mb} MB</span>
            <span>
              RAM: {health.system.system_memory_used_gb} / {health.system.system_memory_total_gb} GB
            </span>
            <span>Free Disk: {health.system.disk_free_gb} GB</span>
            <span>Telemetry: Disabled</span>
          </div>
        </section>
      )}
    </div>
  )
}
