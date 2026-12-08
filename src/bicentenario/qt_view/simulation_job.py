"""Ejecuta cálculos largos de la interfaz sin bloquear el bucle de Qt."""

from concurrent.futures import CancelledError
from threading import Event

from PySide6.QtCore import QThread, Signal


class SimulationJob(QThread):
    progress = Signal(int)

    def __init__(self, parent, operation, total_steps, accept, on_error):
        super().__init__(parent)
        self.operation = operation
        self.total_steps = total_steps
        self.accept = accept
        self.on_error = on_error
        self.result = None
        self.error = None
        self._cancelled = Event()
        self._percent = -1

    @property
    def cancelled(self):
        return self._cancelled.is_set()

    def cancel(self):
        self._cancelled.set()

    def _on_step(self, step):
        if self.cancelled:
            raise CancelledError
        percent = min(99, 100 * step // self.total_steps)
        if percent != self._percent:
            self._percent = percent
            self.progress.emit(percent)

    def run(self):
        try:
            self.result = self.operation(self._on_step)
        except CancelledError:
            self.cancel()
        except Exception as error:
            self.error = str(error) or type(error).__name__
