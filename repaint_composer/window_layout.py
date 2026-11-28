"""Qt controls and synchronized timeline layout for the main window."""

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

from .timeline import Timeline


class WindowLayout:
    """Build the transport, selection and waveform view controls."""

    def _button(self, layout, label, callback):
        """Add one compact control button to a toolbar layout."""
        button = QPushButton(label)
        button.clicked.connect(callback)
        layout.addWidget(button)
        return button

    def _layout(self):
        """Build transport controls, selection controls and synchronized timeline."""
        container = QWidget()
        outer = QVBoxLayout(container)
        transport = QHBoxLayout()
        for label, callback in [("▶ Play", self.play_current), ("Ⅱ Pause", self.pause_audio),
                                ("■ Stop", self.stop_audio), ("Original", lambda: self.switch_audio("original")),
                                ("Master", lambda: self.switch_audio("master")),
                                ("Repaint", lambda: self.switch_audio("generation")),
                                ("Replay", lambda: self.replay_selected()), ("Interval…", self.play_interval)]:
            self._button(transport, label, callback)
        self.time_label = QLabel("00:00.000")
        transport.addWidget(self.time_label)
        transport.addStretch()
        outer.addLayout(transport)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("Track"))
        self.track_box = QComboBox()
        self.track_box.setMinimumWidth(180)
        self.track_box.currentIndexChanged.connect(self.track_changed)
        controls.addWidget(self.track_box)
        controls.addWidget(QLabel("Offset, s"))
        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setRange(-3600, 3600)
        self.offset_spin.setDecimals(4)
        self.offset_spin.setSingleStep(.1)
        self.offset_spin.valueChanged.connect(self.update_offset)
        controls.addWidget(self.offset_spin)
        self.exact_label = QLabel("Exact: —")
        controls.addWidget(self.exact_label)
        controls.addWidget(QLabel("Context, s"))
        self.context_spin = QDoubleSpinBox()
        self.context_spin.setRange(0, 60)
        self.context_spin.setValue(2)
        self.context_spin.valueChanged.connect(self.context_changed)
        controls.addWidget(self.context_spin)
        controls.addWidget(QLabel("Zoom"))
        self.zoom_spin = QDoubleSpinBox()
        self.zoom_spin.setRange(5, 300)
        self.zoom_spin.setValue(40)
        self.zoom_spin.setSuffix(" px/s")
        self.zoom_spin.valueChanged.connect(lambda value: self.timeline.set_zoom(value))
        controls.addWidget(self.zoom_spin)
        controls.addStretch()
        self.auto_scan = QCheckBox("Auto-scan")
        stored = str(self.settings.value("scan/automatic", True)).lower()
        self.auto_scan.setChecked(stored in ("true", "1"))
        self.auto_scan.toggled.connect(self.toggle_auto_scan)
        controls.addWidget(self.auto_scan)
        self.scan_button = self._button(controls, "Scan", self.scan_now)
        self.scan_button.setToolTip(self.scan_folder or "Choose the ACE-Step results folder")
        self.scan_source_label = QLabel("Source: —")
        self.scan_source_label.setMaximumWidth(160)
        controls.addWidget(self.scan_source_label)
        outer.addLayout(controls)
        edits = QHBoxLayout()
        edits.addWidget(QLabel("Accepted edits"))
        self.edits_box = QComboBox()
        edits.addWidget(self.edits_box, 1)
        self._button(edits, "Accept", self.accept_selected)
        self._button(edits, "Compare Original", lambda: self.replay_selected("original"))
        self._button(edits, "Compare Master", lambda: self.replay_selected("master"))
        self._button(edits, "Remove edit", self.delete_accepted)
        self._button(edits, "Undo", lambda: self.history(False))
        self._button(edits, "Redo", lambda: self.history(True))
        outer.addLayout(edits)
        self.timeline = Timeline()
        self.timeline.region_clicked.connect(self.choose_region)
        self.timeline.position_clicked.connect(self.choose_position)
        scroll = QScrollArea()
        scroll.setWidgetResizable(False)
        scroll.setWidget(self.timeline)
        outer.addWidget(scroll, 1)
        self.setCentralWidget(container)
        self.setStyleSheet("QMainWindow,QWidget { background:#101925; color:#e2edf7; }"
                           "QPushButton { background:#2b4054; padding:6px; border-radius:4px; }"
                           "QPushButton:hover { background:#41617c; }"
                           "QComboBox,QDoubleSpinBox { background:#203143; padding:4px; }")
