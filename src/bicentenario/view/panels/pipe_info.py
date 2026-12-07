"""Información de la tubería seleccionada (RF08)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from bicentenario.model.domain.pipe import Pipe
from bicentenario.model.simulation.snapshot import PipeState
from bicentenario.view import palette
from bicentenario.view.color_scale import NO_DATA_COLOR, classify

_FIELDS = (
    ("id", "Tubería"), ("nodes", "Conexión"), ("length", "Longitud"), ("diameter", "Diámetro"),
    ("roughness", "Rugosidad n"), ("slope", "Pendiente S"), ("qmax", "Capacidad máx."),
    ("time", "Instante"), ("util", "Utilización"),
    ("requested", "Solicitado"), ("transported", "Transportado"),
    ("transit", "En tránsito"), ("retained", "Retenido"),
)


class PipeInfoPanel(ttk.Frame):
    # Dos columnas de datos para que el panel sea bajito y quepa en pantallas chicas.
    _LAYOUT = (
        ("id", "nodes"), ("length", "diameter"), ("roughness", "slope"),
        ("qmax", "time"), ("requested", "transported"), ("transit", "retained"),
    )

    def __init__(self, parent, *, on_connections, on_chart):
        super().__init__(parent, padding=(12, 6))
        labels = dict(_FIELDS)
        self._vars = {key: tk.StringVar(value="—") for key, _ in _FIELDS}
        for row, pair in enumerate(self._LAYOUT):
            for col, key in enumerate(pair):
                ttk.Label(self, text=labels[key], style="Muted.TLabel").grid(
                    row=row, column=2 * col, sticky="w", padx=(0 if col == 0 else 11, 5), pady=1)
                ttk.Label(self, textvariable=self._vars[key], style="Section.TLabel" if row == 0 else "TLabel").grid(
                    row=row, column=2 * col + 1, sticky="w")
        row = len(self._LAYOUT)
        ttk.Label(self, text=labels["util"], style="Muted.TLabel").grid(row=row, column=0, sticky="w", padx=(0, 4))
        ttk.Label(self, textvariable=self._vars["util"]).grid(row=row, column=1, columnspan=3, sticky="w")
        self._chip = tk.Frame(self, bg=NO_DATA_COLOR, width=12, height=12)
        self._chip.grid(row=row, column=4, sticky="e", padx=(6, 0))
        actions = ttk.Frame(self)
        actions.grid(row=row + 1, column=0, columnspan=5, sticky="ew", pady=(6, 0))
        self.show_connections = tk.BooleanVar(value=False)
        self.connections_btn = ttk.Checkbutton(actions, text="Resaltar conexiones",
                                               variable=self.show_connections, command=on_connections)
        self.connections_btn.pack(side="left")
        self.chart_btn = ttk.Button(actions, text="Ver gráfica", command=on_chart)
        self.chart_btn.pack(side="right")
        self._upstream = tk.StringVar()
        self._downstream = tk.StringVar()
        legend = ttk.Frame(self)
        legend.grid(row=row + 2, column=0, columnspan=5, sticky="ew", pady=(4, 0))
        ttk.Label(legend, textvariable=self._upstream, foreground=palette.UPSTREAM).pack(side="left")
        ttk.Label(legend, textvariable=self._downstream, foreground=palette.DOWNSTREAM).pack(side="right")
        self.clear()

    def set_connection_counts(self, upstream: int = 0, downstream: int = 0, *, visible=False) -> None:
        self._upstream.set(f"Aguas arriba: {upstream}" if visible else "")
        self._downstream.set(f"Aguas abajo: {downstream}" if visible else "")

    def show(self, pipe: Pipe, *, time_text: str | None = None, pct: float | None = None,
             state: PipeState | None = None) -> None:
        diameter = f"{pipe.diameter_m:g} m"
        if pipe.diameter_in is not None:
            diameter += f" ({pipe.diameter_in:g} in)"
        self._vars["id"].set(pipe.id)
        self._vars["nodes"].set(f"{pipe.from_node} → {pipe.to_node}")
        self._vars["length"].set(f"{pipe.length_m:,.2f} m")
        self._vars["diameter"].set(diameter)
        self._vars["roughness"].set(f"{pipe.roughness_n:g}")
        self._vars["slope"].set(f"{pipe.slope:g} m/m")
        self._vars["qmax"].set(f"{pipe.qmax:.4f} m³/s")
        self._vars["time"].set(time_text or "—")
        self.connections_btn.state(["!disabled"])
        self.chart_btn.state(["!disabled"] if state is not None else ["disabled"])
        self._vars["requested"].set(f"{state.requested_m3_s:.6f} m³/s" if state is not None else "—")
        self._vars["transported"].set(f"{state.transported_m3_s:.6f} m³/s" if state is not None else "—")
        self._vars["transit"].set(f"{state.in_transit_m3:.3f} m³" if state is not None else "—")
        self._vars["retained"].set(f"{state.excess:.3f} m³" if state is not None else "—")
        if pct is None:
            self._vars["util"].set("—")
            self._chip.configure(bg=NO_DATA_COLOR)
        else:
            level = classify(pct)
            self._vars["util"].set(f"{pct:.1f} %  ({level.description})")
            self._chip.configure(bg=level.color)

    def clear(self) -> None:
        self.connections_btn.state(["disabled"])
        self.chart_btn.state(["disabled"])
        self.set_connection_counts()
        for var in self._vars.values():
            var.set("—")
        self._chip.configure(bg=NO_DATA_COLOR)