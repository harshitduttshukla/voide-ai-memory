import AppKit
import AVFoundation
import CoreAudio
import CoreGraphics
import CoreMedia
import Foundation
import ScreenCaptureKit

// MARK: - Protocol Framing

final class StreamWriter: @unchecked Sendable {
    private let lock = NSLock()
    private let handle = FileHandle.standardOutput

    func writePacket(tag: UInt8, timestampMs: UInt64, payload: Data) {
        var header = Data(capacity: 13)
        header.append(tag)
        var tsBE = timestampMs.bigEndian
        withUnsafeBytes(of: &tsBE) { header.append(contentsOf: $0) }
        var lenBE = UInt32(payload.count).bigEndian
        withUnsafeBytes(of: &lenBE) { header.append(contentsOf: $0) }

        lock.lock()
        defer { lock.unlock() }
        do {
            try handle.write(contentsOf: header)
            if !payload.isEmpty {
                try handle.write(contentsOf: payload)
            }
        } catch {
            // Broken pipe when parent exits
            exit(0)
        }
    }

    func emitEvent(_ type: String, extra: [String: Any] = [:]) {
        var dict = extra
        dict["type"] = type
        dict["timestamp_ms"] = nowMs()
        if let data = try? JSONSerialization.data(withJSONObject: dict) {
            writePacket(tag: UInt8(ascii: "E"), timestampMs: nowMs(), payload: data)
        }
    }
}

func nowMs() -> UInt64 {
    UInt64(Date().timeIntervalSince1970 * 1000.0)
}

// MARK: - Permissions & Device Discovery

func micAuthStatusString() -> String {
    switch AVCaptureDevice.authorizationStatus(for: .audio) {
    case .authorized:
        return "authorized"
    case .denied:
        return "denied"
    case .restricted:
        return "restricted"
    case .notDetermined:
        return "not_determined"
    @unknown default:
        return "unknown"
    }
}

func systemAudioAuthStatusString() -> String {
    CGPreflightScreenCaptureAccess() ? "authorized" : "not_determined_or_denied"
}

func listInputDevices() -> [[String: Any]] {
    let discovery = AVCaptureDevice.DiscoverySession(
        deviceTypes: [.microphone, .external],
        mediaType: .audio,
        position: .unspecified
    )
    let defaultUID = defaultInputDeviceUID()
    return discovery.devices.map { dev in
        [
            "id": dev.uniqueID,
            "name": dev.localizedName,
            "is_default": dev.uniqueID == defaultUID,
        ]
    }
}

func defaultInputDeviceUID() -> String? {
    var deviceID = AudioDeviceID(0)
    var size = UInt32(MemoryLayout<AudioDeviceID>.size)
    var address = AudioObjectPropertyAddress(
        mSelector: kAudioHardwarePropertyDefaultInputDevice,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain
    )
    let status = AudioObjectGetPropertyData(
        AudioObjectID(kAudioObjectSystemObject),
        &address,
        0,
        nil,
        &size,
        &deviceID
    )
    guard status == noErr, deviceID != kAudioObjectUnknown else {
        return nil
    }
    var uidRef: CFString = "" as CFString
    var uidSize = UInt32(MemoryLayout<CFString>.size)
    var uidAddress = AudioObjectPropertyAddress(
        mSelector: kAudioDevicePropertyDeviceUID,
        mScope: kAudioObjectPropertyScopeGlobal,
        mElement: kAudioObjectPropertyElementMain
    )
    let uidStatus = withUnsafeMutablePointer(to: &uidRef) { ptr in
        AudioObjectGetPropertyData(deviceID, &uidAddress, 0, nil, &uidSize, ptr)
    }
    guard uidStatus == noErr else { return nil }
    return uidRef as String
}

func currentStatusDictionary() -> [String: Any] {
    let devices = listInputDevices()
    let defaultDev = devices.first(where: { ($0["is_default"] as? Bool) == true }) ?? devices.first
    return [
        "mic_permission": micAuthStatusString(),
        "system_audio_permission": systemAudioAuthStatusString(),
        "default_input_device": defaultDev?["name"] ?? NSNull(),
        "input_devices": devices,
        "macos_version": ProcessInfo.processInfo.operatingSystemVersionString,
    ]
}

// MARK: - Microphone Capture (AVFoundation)

final class MicrophoneCapture: @unchecked Sendable {
    private let writer: StreamWriter
    private var engine: AVAudioEngine?
    private var converter: AVAudioConverter?
    private let targetFormat: AVAudioFormat
    private let queue = DispatchQueue(label: "local.voide.mic.queue")
    private var isRunning = false
    private var configObserver: NSObjectProtocol?

    init(writer: StreamWriter) {
        self.writer = writer
        self.targetFormat = AVAudioFormat(
            commonFormat: .pcmFormatInt16,
            sampleRate: 16000.0,
            channels: 1,
            interleaved: true
        )!
    }

    func start() {
        queue.async { [weak self] in
            self?.startInternal()
        }
    }

    func stop() {
        queue.async { [weak self] in
            self?.stopInternal()
        }
    }

    func reconfigure() {
        queue.async { [weak self] in
            guard let self, self.isRunning else { return }
            self.stopInternal()
            self.startInternal()
        }
    }

    private func startInternal() {
        if isRunning { return }

        let status = AVCaptureDevice.authorizationStatus(for: .audio)
        if status == .denied || status == .restricted {
            writer.emitEvent("permission_denied", extra: ["source": "mic", "status": micAuthStatusString()])
            return
        }
        if status == .notDetermined {
            let sem = DispatchSemaphore(value: 0)
            var granted = false
            AVCaptureDevice.requestAccess(for: .audio) { ok in
                granted = ok
                sem.signal()
            }
            sem.wait()
            if !granted {
                writer.emitEvent("permission_denied", extra: ["source": "mic", "status": "denied"])
                return
            }
        }

        let eng = AVAudioEngine()
        let inputNode = eng.inputNode
        let inputFormat = inputNode.outputFormat(forBus: 0)
        guard inputFormat.sampleRate > 0, inputFormat.channelCount > 0 else {
            writer.emitEvent("device_disconnected", extra: ["source": "mic", "reason": "No active audio input device"])
            return
        }

        guard let conv = AVAudioConverter(from: inputFormat, to: targetFormat) else {
            writer.emitEvent("error", extra: ["source": "mic", "message": "Failed to initialize AVAudioConverter"])
            return
        }
        self.converter = conv
        self.engine = eng

        if let obs = configObserver {
            NotificationCenter.default.removeObserver(obs)
        }
        configObserver = NotificationCenter.default.addObserver(
            forName: .AVAudioEngineConfigurationChange,
            object: eng,
            queue: nil
        ) { [weak self] _ in
            self?.writer.emitEvent("device_changed", extra: ["source": "mic", "devices": listInputDevices()])
            self?.reconfigure()
        }

        inputNode.installTap(onBus: 0, bufferSize: 1024, format: inputFormat) { [weak self] buffer, _ in
            self?.processBuffer(buffer)
        }

        do {
            eng.prepare()
            try eng.start()
            isRunning = true
            let devName = listInputDevices().first(where: { ($0["is_default"] as? Bool) == true })?["name"] as? String ?? "Default Microphone"
            writer.emitEvent("source_started", extra: ["source": "mic", "device": devName])
        } catch {
            inputNode.removeTap(onBus: 0)
            self.engine = nil
            self.converter = nil
            writer.emitEvent("error", extra: ["source": "mic", "message": error.localizedDescription])
        }
    }

    private func stopInternal() {
        if let obs = configObserver {
            NotificationCenter.default.removeObserver(obs)
            configObserver = nil
        }
        if let eng = engine {
            eng.inputNode.removeTap(onBus: 0)
            eng.stop()
        }
        engine = nil
        converter = nil
        if isRunning {
            isRunning = false
            writer.emitEvent("source_stopped", extra: ["source": "mic"])
        }
    }

    private func processBuffer(_ inputBuffer: AVAudioPCMBuffer) {
        guard let conv = converter else { return }
        let ratio = targetFormat.sampleRate / inputBuffer.format.sampleRate
        let outFrameCapacity = AVAudioFrameCount(ceil(Double(inputBuffer.frameLength) * ratio)) + 16
        guard let outBuffer = AVAudioPCMBuffer(pcmFormat: targetFormat, frameCapacity: outFrameCapacity) else {
            return
        }

        var consumed = false
        var convError: NSError?
        let status = conv.convert(to: outBuffer, error: &convError) { _, outStatus in
            if consumed {
                outStatus.pointee = .noDataNow
                return nil
            }
            consumed = true
            outStatus.pointee = .haveData
            return inputBuffer
        }

        if status == .error || convError != nil {
            return
        }
        let frameLen = Int(outBuffer.frameLength)
        guard frameLen > 0, let int16Ptr = outBuffer.int16ChannelData?[0] else {
            return
        }
        let byteCount = frameLen * MemoryLayout<Int16>.size
        let pcmData = Data(bytes: int16Ptr, count: byteCount)
        writer.writePacket(tag: UInt8(ascii: "M"), timestampMs: nowMs(), payload: pcmData)
    }
}

// MARK: - System Audio Capture (ScreenCaptureKit)

@available(macOS 13.0, *)
final class SystemAudioCapture: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    private let writer: StreamWriter
    private var stream: SCStream?
    private let queue = DispatchQueue(label: "local.voide.system.queue")
    private var isRunning = false

    init(writer: StreamWriter) {
        self.writer = writer
        super.init()
    }

    func start() {
        queue.async { [weak self] in
            self?.startInternal()
        }
    }

    func stop() {
        queue.async { [weak self] in
            self?.stopInternal()
        }
    }

    private func startInternal() {
        if isRunning { return }
        if !CGPreflightScreenCaptureAccess() {
            writer.emitEvent("permission_denied", extra: ["source": "system", "status": "denied"])
            return
        }

        Task {
            do {
                let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: false)
                guard let display = content.displays.first else {
                    writer.emitEvent("error", extra: ["source": "system", "message": "No display available for ScreenCaptureKit"])
                    return
                }
                let filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
                let config = SCStreamConfiguration()
                config.capturesAudio = true
                config.excludesCurrentProcessAudio = true
                config.sampleRate = 16000
                config.channelCount = 1
                config.width = 2
                config.height = 2
                config.minimumFrameInterval = CMTime(value: 1, timescale: 1)

                let newStream = SCStream(filter: filter, configuration: config, delegate: self)
                try newStream.addStreamOutput(self, type: .audio, sampleHandlerQueue: self.queue)
                try await newStream.startCapture()
                self.stream = newStream
                self.isRunning = true
                self.writer.emitEvent("source_started", extra: ["source": "system", "device": "macOS System Audio"])
            } catch {
                self.writer.emitEvent("permission_denied", extra: [
                    "source": "system",
                    "message": error.localizedDescription,
                ])
            }
        }
    }

    private func stopInternal() {
        guard let existing = stream else {
            isRunning = false
            return
        }
        stream = nil
        let wasRunning = isRunning
        isRunning = false
        Task {
            try? await existing.stopCapture()
            if wasRunning {
                self.writer.emitEvent("source_stopped", extra: ["source": "system"])
            }
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        isRunning = false
        self.stream = nil
        writer.emitEvent("error", extra: ["source": "system", "message": error.localizedDescription])
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sampleBuffer: CMSampleBuffer, of type: SCStreamOutputType) {
        guard type == .audio, CMSampleBufferDataIsReady(sampleBuffer) else { return }
        guard let formatDesc = CMSampleBufferGetFormatDescription(sampleBuffer),
              let asbdPtr = CMAudioFormatDescriptionGetStreamBasicDescription(formatDesc) else {
            return
        }
        let asbd = asbdPtr.pointee
        let numSamples = CMSampleBufferGetNumSamples(sampleBuffer)
        guard numSamples > 0 else { return }

        var blockBuffer: CMBlockBuffer?
        var audioBufferListSizeNeeded = 0
        CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer,
            bufferListSizeNeededOut: &audioBufferListSizeNeeded,
            bufferListOut: nil,
            bufferListSize: 0,
            blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil,
            flags: 0,
            blockBufferOut: &blockBuffer
        )

        let rawList = UnsafeMutableRawPointer.allocate(
            byteCount: audioBufferListSizeNeeded,
            alignment: MemoryLayout<AudioBufferList>.alignment
        )
        defer { rawList.deallocate() }
        let ablPtr = rawList.bindMemory(to: AudioBufferList.self, capacity: 1)

        let status = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer,
            bufferListSizeNeededOut: nil,
            bufferListOut: ablPtr,
            bufferListSize: audioBufferListSizeNeeded,
            blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil,
            flags: kCMSampleBufferFlag_AudioBufferList_Assure16ByteAlignment,
            blockBufferOut: &blockBuffer
        )
        guard status == noErr else { return }

        let buffers = UnsafeMutableAudioBufferListPointer(ablPtr)
        let isFloat = (asbd.mFormatFlags & kAudioFormatFlagIsFloat) != 0
        let isSignedInt = (asbd.mFormatFlags & kAudioFormatFlagIsSignedInteger) != 0
        let isNonInterleaved = (asbd.mFormatFlags & kAudioFormatFlagIsNonInterleaved) != 0
        let channels = max(1, Int(asbd.mChannelsPerFrame))

        var monoFloats = [Float](repeating: 0.0, count: numSamples)

        if isFloat {
            if isNonInterleaved {
                for ch in 0..<min(channels, buffers.count) {
                    guard let ptr = buffers[ch].mData?.assumingMemoryBound(to: Float.self) else { continue }
                    let count = min(numSamples, Int(buffers[ch].mDataByteSize) / MemoryLayout<Float>.size)
                    for i in 0..<count {
                        monoFloats[i] += ptr[i] / Float(channels)
                    }
                }
            } else if let ptr = buffers[0].mData?.assumingMemoryBound(to: Float.self) {
                let totalFloats = Int(buffers[0].mDataByteSize) / MemoryLayout<Float>.size
                let frames = min(numSamples, totalFloats / channels)
                for i in 0..<frames {
                    var sum: Float = 0.0
                    for ch in 0..<channels {
                        sum += ptr[i * channels + ch]
                    }
                    monoFloats[i] = sum / Float(channels)
                }
            }
        } else if isSignedInt && asbd.mBitsPerChannel == 16 {
            if let ptr = buffers[0].mData?.assumingMemoryBound(to: Int16.self) {
                let totalInts = Int(buffers[0].mDataByteSize) / MemoryLayout<Int16>.size
                let frames = min(numSamples, totalInts / channels)
                for i in 0..<frames {
                    var sum: Float = 0.0
                    for ch in 0..<channels {
                        sum += Float(ptr[i * channels + ch]) / 32768.0
                    }
                    monoFloats[i] = sum / Float(channels)
                }
            }
        } else {
            return
        }

        // Resample to 16000 Hz if ScreenCaptureKit delivered a different rate
        let resampled: [Float]
        if abs(asbd.mSampleRate - 16000.0) > 1.0, asbd.mSampleRate > 0 {
            let ratio = 16000.0 / asbd.mSampleRate
            let outLen = max(1, Int(Double(monoFloats.count) * ratio))
            var out = [Float](repeating: 0.0, count: outLen)
            for i in 0..<outLen {
                let srcPos = Double(i) / ratio
                let idx0 = min(monoFloats.count - 1, Int(srcPos))
                let idx1 = min(monoFloats.count - 1, idx0 + 1)
                let frac = Float(srcPos - Double(idx0))
                out[i] = monoFloats[idx0] * (1.0 - frac) + monoFloats[idx1] * frac
            }
            resampled = out
        } else {
            resampled = monoFloats
        }

        var int16Samples = [Int16](repeating: 0, count: resampled.count)
        for i in 0..<resampled.count {
            let clamped = max(-1.0, min(1.0, resampled[i]))
            int16Samples[i] = Int16(clamped * 32767.0)
        }
        let pcmData = int16Samples.withUnsafeBytes { Data($0) }
        writer.writePacket(tag: UInt8(ascii: "S"), timestampMs: nowMs(), payload: pcmData)
    }
}

// MARK: - Coordinator & Control Loop

final class CaptureCoordinator: @unchecked Sendable {
    private let writer = StreamWriter()
    private let micCapture: MicrophoneCapture
    private let systemCapture: SystemAudioCapture
    private var wantMic: Bool
    private var wantSystem: Bool
    private var isPaused = false
    private var isSleeping = false
    private let stateLock = NSLock()
    private var deviceListenerBlock: AudioObjectPropertyListenerBlock?

    init(wantMic: Bool, wantSystem: Bool) {
        self.wantMic = wantMic
        self.wantSystem = wantSystem
        self.micCapture = MicrophoneCapture(writer: writer)
        self.systemCapture = SystemAudioCapture(writer: writer)
    }

    func run() {
        setupSleepWakeObservers()
        setupCoreAudioDeviceListener()
        applyDesiredState()
        writer.emitEvent("started", extra: ["mic": wantMic, "system": wantSystem])

        // Read stdin commands on dedicated thread
        Thread.detachNewThread { [weak self] in
            while let line = readLine() {
                self?.handleCommand(line.trimmingCharacters(in: .whitespacesAndNewlines))
            }
            self?.shutdown()
            exit(0)
        }

        // Keep main runloop alive for NSWorkspace sleep/wake notifications
        RunLoop.main.run()
    }

    private func handleCommand(_ cmd: String) {
        if cmd.isEmpty { return }
        let parts = cmd.split(separator: " ").map(String.init)
        switch parts[0].uppercased() {
        case "PAUSE":
            stateLock.lock()
            isPaused = true
            stateLock.unlock()
            applyDesiredState()
            writer.emitEvent("paused")
        case "RESUME":
            stateLock.lock()
            isPaused = false
            stateLock.unlock()
            applyDesiredState()
            writer.emitEvent("resumed")
        case "SET_MIC":
            let enable = parts.count > 1 && (parts[1] == "1" || parts[1].lowercased() == "true")
            stateLock.lock()
            wantMic = enable
            stateLock.unlock()
            applyDesiredState()
        case "SET_SYSTEM":
            let enable = parts.count > 1 && (parts[1] == "1" || parts[1].lowercased() == "true")
            stateLock.lock()
            wantSystem = enable
            stateLock.unlock()
            applyDesiredState()
        case "STATUS":
            writer.emitEvent("status", extra: currentStatusDictionary())
        case "STOP":
            shutdown()
            writer.emitEvent("stopped")
            exit(0)
        default:
            break
        }
    }

    private func applyDesiredState() {
        stateLock.lock()
        let active = !isPaused && !isSleeping
        let runMic = active && wantMic
        let runSystem = active && wantSystem
        stateLock.unlock()

        if runMic { micCapture.start() } else { micCapture.stop() }
        if runSystem { systemCapture.start() } else { systemCapture.stop() }
    }

    private func shutdown() {
        micCapture.stop()
        systemCapture.stop()
    }

    private func setupSleepWakeObservers() {
        let nc = NSWorkspace.shared.notificationCenter
        nc.addObserver(forName: NSWorkspace.willSleepNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.stateLock.lock()
            self.isSleeping = true
            self.stateLock.unlock()
            self.applyDesiredState()
            self.writer.emitEvent("system_sleep")
        }
        nc.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.stateLock.lock()
            self.isSleeping = false
            self.stateLock.unlock()
            self.writer.emitEvent("system_wake")
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.0) {
                self.applyDesiredState()
            }
        }
    }

    private func setupCoreAudioDeviceListener() {
        var address = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyDefaultInputDevice,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        let block: AudioObjectPropertyListenerBlock = { [weak self] _, _ in
            guard let self else { return }
            self.writer.emitEvent("device_changed", extra: [
                "source": "mic",
                "devices": listInputDevices(),
            ])
            self.micCapture.reconfigure()
        }
        self.deviceListenerBlock = block
        AudioObjectAddPropertyListenerBlock(
            AudioObjectID(kAudioObjectSystemObject),
            &address,
            DispatchQueue.main,
            block
        )
    }
}

// MARK: - CLI Entry Point

let args = CommandLine.arguments

if args.contains("--status") {
    let data = try! JSONSerialization.data(withJSONObject: currentStatusDictionary(), options: [.prettyPrinted])
    print(String(data: data, encoding: .utf8)!)
    exit(0)
}

if args.contains("--request-mic") {
    let sem = DispatchSemaphore(value: 0)
    AVCaptureDevice.requestAccess(for: .audio) { _ in
        sem.signal()
    }
    sem.wait()
    let data = try! JSONSerialization.data(withJSONObject: currentStatusDictionary(), options: [.prettyPrinted])
    print(String(data: data, encoding: .utf8)!)
    exit(0)
}

if args.contains("--request-system") {
    _ = CGRequestScreenCaptureAccess()
    let data = try! JSONSerialization.data(withJSONObject: currentStatusDictionary(), options: [.prettyPrinted])
    print(String(data: data, encoding: .utf8)!)
    exit(0)
}

if args.contains("--capture") {
    let wantMic = args.contains("--mic")
    let wantSystem = args.contains("--system")
    let coordinator = CaptureCoordinator(wantMic: wantMic, wantSystem: wantSystem)
    coordinator.run()
    exit(0)
}

print("Usage: voide-audio-helper [--status | --request-mic | --request-system | --capture [--mic] [--system]]")
exit(1)
