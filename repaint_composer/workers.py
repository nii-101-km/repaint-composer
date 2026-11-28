"""Qt worker wrapper for expensive filesystem and DSP tasks."""

from PySide6.QtCore import QObject, QRunnable, Signal


class WorkerSignals(QObject):
    """Completion and error signals delivered to the GUI thread."""

    done = Signal(object)
    failed = Signal(object)


class Worker(QRunnable):
    """Execute a callable off the main thread and return its result."""

    def __init__(self, operation):
        """Retain the operation and create its signals."""
        super().__init__()
        self.operation = operation
        self.signals = WorkerSignals()

    def run(self):
        """Run the operation and report recoverable errors to the interface."""
        try:
            self.signals.done.emit(self.operation())
        except Exception as exc:
            self.signals.failed.emit(exc)
