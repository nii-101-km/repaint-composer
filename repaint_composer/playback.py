"""Non-blocking Qt Multimedia playback without editing or resampling source audio."""

import numpy as np
from PySide6.QtCore import QIODevice
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices


class _AudioStream(QIODevice):
    """Provide float32 audio blocks to Qt without copying an entire track."""

    def __init__(self, audio, first, end):
        """Create a readable view of a half-open source frame interval."""
        super().__init__()
        self.audio, self.cursor, self.end = audio, first, end
        self.pending = b""
        self.open(QIODevice.ReadOnly)

    def readData(self, maximum):
        """Return at most *maximum* bytes, preserving interleaved stereo frames."""
        bytes_per_frame = 4 * self.audio.shape[1]
        needed = max(0, maximum - len(self.pending))
        count = (needed + bytes_per_frame - 1) // bytes_per_frame
        end = min(self.end, self.cursor + count)
        if end > self.cursor:
            self.pending += np.asarray(self.audio[self.cursor:end], dtype="<f4").tobytes()
            self.cursor = end
        result, self.pending = self.pending[:maximum], self.pending[maximum:]
        return result

    def writeData(self, _data):
        """Reject writes because the original source is immutable."""
        return -1

    def isSequential(self):
        """Report sequential playback to the Qt audio backend."""
        return True

    def bytesAvailable(self):
        """Report bytes remaining, including partially read frames."""
        return len(self.pending) + (self.end - self.cursor) * self.audio.shape[1] * 4 + super().bytesAvailable()


class Playback:
    """Play a timeline-aligned range through the system's Qt audio device."""

    def __init__(self):
        """Initialize stopped transport state."""
        self.stream = None
        self.device = None
        self.cursor = 0
        self.offset = 0
        self.rate = 0
        self.limit = 0

    def play(self, audio: np.ndarray, rate: int, timeline_position: int,
             offset: int = 0, end: int | None = None) -> None:
        """Play from an ORIGINAL-timeline position, optionally stopping at *end*."""
        self.pause()
        self.rate, self.offset = rate, offset
        self.cursor = max(0, min(len(audio), timeline_position - offset))
        self.limit = min(len(audio), end - offset if end is not None else len(audio))
        if self.cursor >= self.limit:
            raise ValueError("No audio is available in the selected range.")
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            raise ValueError("No audio playback device found.")
        fmt = QAudioFormat()
        fmt.setSampleRate(rate)
        fmt.setChannelCount(audio.shape[1])
        fmt.setSampleFormat(QAudioFormat.Float)
        if not device.isFormatSupported(fmt):
            raise ValueError("The audio device does not support the source sample rate and channel count in float32.")
        self.device = _AudioStream(audio, self.cursor, self.limit)
        self.stream = QAudioSink(device, fmt)
        self.stream.start(self.device)

    def active(self) -> bool:
        """Return whether the audio sink is currently playing."""
        from PySide6.QtMultimedia import QAudio
        return self.stream is not None and self.stream.state() == QAudio.ActiveState

    def position(self) -> int:
        """Return played position in ORIGINAL samples, excluding buffered frames."""
        played = round(self.stream.processedUSecs() * self.rate / 1_000_000) if self.stream else 0
        return min(self.limit, self.cursor + played) + self.offset

    def pause(self) -> None:
        """Stop the output sink and retain the played position."""
        if self.stream is not None:
            self.cursor = self.position() - self.offset
            self.stream.stop()
            self.stream = None
            self.device = None

    def stop(self) -> None:
        """Stop playback and reset the transport position to the start."""
        self.pause()
        self.cursor, self.offset = 0, 0
