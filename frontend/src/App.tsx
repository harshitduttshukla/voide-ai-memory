import { useCallback, useEffect, useState } from 'react'
import { api } from './api/client'
import { Layout, type NavTab } from './components/Layout'
import { SearchPage } from './pages/SearchPage'
import { SettingsPage } from './pages/SettingsPage'
import { TimelinePage } from './pages/TimelinePage'
import { TodayPage } from './pages/TodayPage'
import type { HealthResponse, RecordingStatus } from './types'

const DEFAULT_RECORDING: RecordingStatus = {
  state: 'stopped',
  active_session_id: null,
  private_mode: false,
  capture_mic: true,
  capture_system: false,
  active_device_name: null,
  permissions: { mic: 'unknown', system_audio: 'unknown', helper_available: false },
  input_devices: [],
  is_speaking: {},
  alerts: [],
}

export function App() {
  const [tab, setTab] = useState<NavTab>('today')
  const [recordingStatus, setRecordingStatus] = useState<RecordingStatus>(DEFAULT_RECORDING)
  const [health, setHealth] = useState<HealthResponse | null>(null)

  const refreshGlobal = useCallback(async () => {
    try {
      const [rec, h] = await Promise.all([api.getRecordingStatus(), api.getHealth()])
      setRecordingStatus(rec)
      setHealth(h)
    } catch {
      // Backend might be restarting
    }
  }, [])

  useEffect(() => {
    void refreshGlobal()
    const timer = setInterval(() => {
      void refreshGlobal()
    }, 5000)
    return () => clearInterval(timer)
  }, [refreshGlobal])

  const handleTogglePrivateMode = async () => {
    const next = await api.setPrivateMode(!recordingStatus.private_mode)
    setRecordingStatus(next)
    await refreshGlobal()
  }

  return (
    <Layout
      activeTab={tab}
      onSelectTab={setTab}
      recordingState={recordingStatus.state}
      privateMode={recordingStatus.private_mode}
      ollamaAvailable={health?.ollama.available ?? false}
      pendingJobs={(health?.queue.pending ?? 0) + (health?.queue.processing ?? 0)}
      onTogglePrivateMode={() => void handleTogglePrivateMode()}
    >
      {tab === 'today' && (
        <TodayPage recordingStatus={recordingStatus} onRefreshGlobal={refreshGlobal} />
      )}
      {tab === 'timeline' && <TimelinePage />}
      {tab === 'search' && <SearchPage />}
      {tab === 'settings' && <SettingsPage onRefreshGlobal={refreshGlobal} />}
    </Layout>
  )
}

export default App
