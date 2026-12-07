"""Indicadores del instante mostrado en el grafo."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk


class SummaryPanel(ttk.LabelFrame):
    def __init__(self, parent):
        super().__init__(parent, text="Resumen del escenario", padding=(12, 8))
        self._text = tk.StringVar(value="Cargue datos para empezar.")
        self._overloads = tk.StringVar()
        self._peak = tk.StringVar()
        self._discharge = tk.StringVar()
        ttk.Label(self, textvariable=self._text, justify="left", wraplength=184,
                  style="Muted.TLabel").pack(anchor="w")
        self.metrics = ttk.Frame(self)
        ttk.Label(self.metrics, textvariable=self._overloads, style="Warning.Metric.TLabel").pack(anchor="w")
        ttk.Label(self.metrics, text="Tuberías sobre el 100 %", style="Muted.TLabel").pack(anchor="w")
        ttk.Separator(self.metrics).pack(fill="x", pady=5)
        ttk.Label(self.metrics, textvariable=self._peak, style="Section.TLabel", wraplength=184).pack(anchor="w")
        ttk.Label(self.metrics, textvariable=self._discharge, style="Muted.TLabel", wraplength=184).pack(anchor="w")

    def set_text(self, text: str) -> None:
        self.metrics.pack_forget()
        self._text.set(text)

    def show_metrics(self, *, scenario: str, overloads: str, peak: str, discharge: str) -> None:
        self._text.set(scenario)
        self._overloads.set(overloads)
        self._peak.set(f"Pico actual · {peak}")
        self._discharge.set(f"Descarga · {discharge}")
        self.metrics.pack(fill="x", pady=(4, 0))
