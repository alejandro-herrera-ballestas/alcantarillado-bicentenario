"""Leyenda de colores (sección 9 del enunciado): explica qué significa cada color del grafo."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from bicentenario.view.color_scale import NO_DATA_COLOR, legend_entries


class LegendPanel(ttk.Frame):
    def __init__(self, parent):
        super().__init__(parent, padding=(12, 10))
        ttk.Label(self, text="Utilización de la capacidad", style="Section.TLabel").grid(
            row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        rows = [(rng, f"{label}: {desc}", color) for rng, label, desc, color in legend_entries()]
        rows.append(("—", "Azul: sin datos (simulación no iniciada)", NO_DATA_COLOR))
        for i, (rng, text, color) in enumerate(rows, start=1):
            tk.Frame(self, bg=color, width=14, height=14).grid(row=i, column=0, padx=(0, 8), pady=3)
            ttk.Label(self, text=rng, width=9, anchor="w", style="Section.TLabel").grid(row=i, column=1, sticky="w")
            ttk.Label(self, text=text).grid(row=i, column=2, sticky="w")
        ttk.Label(self, text="Fuente: círculo con borde grueso · Sumidero (PTAR): cuadrado oscuro",
                  style="Muted.TLabel", wraplength=340).grid(row=len(rows) + 1, column=0, columnspan=3, sticky="w", pady=(4, 0))