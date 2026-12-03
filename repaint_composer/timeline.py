"""Scrollable multi-track waveform view with aligned mask and edit overlays."""

import math

from PySide6.QtCore import QLineF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .project import Project
from .waveform import Waveform


class Timeline(QWidget):
    """Draw synchronized waveforms and expose clicks on interactive repaint masks."""

    region_clicked = Signal(str, int, int)
    position_clicked = Signal(int, int)
    lane_height = 112
    top = 34

    def __init__(self):
        """Initialize view scale, cursors and cached waveform envelopes."""
        super().__init__()
        self.project: Project | None = None
        self.scale = 40.0
        self.position = 0
        self.selected: tuple[str, int] | None = None
        self.conflict: tuple[str, int] | None = None
        self.conflict_edit = None
        self.cache: dict[str, Waveform] = {}
        self.setMinimumSize(900, 260)

    def set_project(self, project: Project, cache=None) -> None:
        """Replace displayed state and build waveform caches for each track."""
        self.project = project
        if cache is None:
            from .waveform import build_cache
            _, cache = build_cache(project)
        self.cache = cache
        self.refresh_geometry()

    def refresh_master(self) -> None:
        """Update the master envelope after an edit and repaint the view."""
        if self.project:
            self.cache["master"] = Waveform(self.project.master())
            self.refresh_geometry()

    def refresh_geometry(self) -> None:
        """Resize the shared timeline to encompass all track extents."""
        if not self.project:
            return
        rate = self.project.original.rate
        duration = max([len(self.project.original.samples)] + [
            len(t.audio.samples) + max(0, t.cached_offset if t.cached_offset is not None else t.approximate)
            for t in self.project.tracks]) / rate
        self.resize(max(900, math.ceil(duration * self.scale) + 20),
                    self.top + (2 + len(self.project.tracks)) * self.lane_height)
        self.update()

    def set_zoom(self, scale: float) -> None:
        """Set pixels per second for every lane simultaneously."""
        self.scale = scale
        self.refresh_geometry()

    def _x(self, sample: int) -> int:
        """Convert ORIGINAL timeline samples to horizontal pixels."""
        return round(sample / self.project.original.rate * self.scale)

    def paintEvent(self, event):
        """Paint visible cached waveform segments and edit overlays."""
        painter = QPainter(self)
        painter.fillRect(event.rect(), QColor("#111823"))
        if not self.project:
            painter.setPen(QColor("#dbe6f4"))
            painter.drawText(20, 30, "Open an original WAV or FLAC file")
            return
        p, rect = self.project, event.rect()
        rate = p.original.rate
        painter.setPen(QColor("#aabed2"))
        tick = max(1, math.ceil(85 / self.scale))
        for second in range((int(rect.left() / self.scale) // tick) * tick,
                            int(rect.right() / self.scale) + tick + 1, tick):
            x = round(second * self.scale)
            painter.drawText(x + 3, 21, f"{second // 60}:{second % 60:02d}")
        lanes = [("ORIGINAL", "original", 0), ("MASTER", "master", 0)] + [
            (t.name, t.id, t.cached_offset if t.cached_offset is not None else t.approximate)
            for t in p.tracks]
        for row, (name, key, offset) in enumerate(lanes):
            y = self.top + row * self.lane_height
            if y > rect.bottom() or y + self.lane_height < rect.top():
                continue
            painter.fillRect(0, y, self.width(), self.lane_height - 2,
                             QColor("#1b2838") if row % 2 == 0 else QColor("#172231"))
            if row == 1:
                for edit in p.edits:
                    a, b = self._x(edit.start), self._x(edit.end)
                    color = QColor(220, 60, 70, 150) if edit == self.conflict_edit else QColor(49, 140, 108, 100)
                    painter.fillRect(a, y, max(2, b - a), self.lane_height - 2, color)
                    painter.setPen(QColor("#9df0c1"))
                    painter.drawText(a + 3, y + 38, p.track(edit.track_id).name)
            if row >= 2:
                track = p.tracks[row - 2]
                for index, region in enumerate(track.regions):
                    a, b = self._x(region.start + offset), self._x(region.end + offset)
                    active = self.selected == (track.id, index)
                    bad = self.conflict == (track.id, index)
                    color = QColor(220, 60, 70, 155) if bad else QColor(235, 172, 47, 150 if active else 80)
                    painter.fillRect(a, y, max(2, b - a), self.lane_height - 2, color)
            wave = self.cache.get(key)
            if wave:
                painter.setPen(QPen(QColor("#8bc9ed") if row != 1 else QColor("#89e4ba"), 1))
                center = y + self.lane_height * .64
                first, last = max(0, rect.left()), min(self.width(), rect.right() + 1)
                lows, highs = wave.visible(first, last, rate, self.scale, offset)
                lines = [QLineF(x, center - float(hi) * 34, x, center - float(lo) * 34)
                         for x, lo, hi in zip(range(first, last), lows, highs)]
                painter.drawLines(lines)
            painter.fillRect(rect.left(), y, 178, 25, QColor(13, 22, 33, 220))
            painter.setPen(QColor("#e7f1fa"))
            painter.drawText(rect.left() + 7, y + 17, name[:26])
        painter.setPen(QPen(QColor("#ff736f"), 2))
        cursor = self._x(self.position)
        painter.drawLine(cursor, self.top, cursor, self.height())

    def mousePressEvent(self, event):
        """Select a repaint on click, otherwise move the shared playback cursor."""
        if not self.project:
            return
        sample = round(event.position().x() / self.scale * self.project.original.rate)
        row = int((event.position().y() - self.top) // self.lane_height)
        if 2 <= row < 2 + len(self.project.tracks):
            track = self.project.tracks[row - 2]
            offset = track.cached_offset if track.cached_offset is not None else track.approximate
            for index, region in enumerate(track.regions):
                if region.start + offset <= sample < region.end + offset:
                    self.selected, self.conflict = (track.id, index), None
                    self.conflict_edit = None
                    self.region_clicked.emit(track.id, index, max(0, sample))
                    self.update()
                    return
        self.position = max(0, sample)
        self.position_clicked.emit(row, self.position)
        self.update()
