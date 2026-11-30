"""Leyenda de colores (sección 9 del enunciado): explica qué significa cada color del grafo."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from bicentenario.view import palette
from bicentenario.view.color_scale import NO_DATA_COLOR, legend_entries


class LegendPanel(ttk.LabelFrame):
    def __init__(self, parent):
        super().__init__(parent, text="Leyenda de colores (% de utilización)", padding=6)
        rows = [(rng, f"{label}: {desc}", color) for rng, label, desc, color in legend_entries()]
        rows.append(("—", "Azul: sin datos (simulación no iniciada)", NO_DATA_COLOR))
        for i, (rng, text, color) in enumerate(rows):
            tk.Frame(self, bg=color, width=22, height=14, highlightthickness=1,
                     highlightbackground=palette.NAVY).grid(row=i, column=0, padx=(0, 6), pady=1)
            ttk.Label(self, text=rng, width=9, anchor="w").grid(row=i, column=1, sticky="w")
            ttk.Label(self, text=text).grid(row=i, column=2, sticky="w")
        ttk.Label(self, text="Fuente: círculo con borde grueso · Sumidero (PTAR): cuadrado oscuro",
                  style="Muted.TLabel").grid(row=len(rows), column=0, columnspan=3, sticky="w", pady=(4, 0))