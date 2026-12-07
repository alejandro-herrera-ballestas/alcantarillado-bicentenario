"""El área del grafo: barra de herramientas, plano con cuadrícula, barras y minimapa.
Junta tres cosas:

* ``GraphCanvas`` : dibuja la red y atiende el mouse.
* ``MiniMap`` : la red completa en chiquito, abajo a la derecha.
* Los controles de Tkinter: botones − / + / Ajustar, barras de desplazamiento
  (arriba-abajo e izquierda-derecha) y la casilla para ocultar el minimapa.
"""

from __future__ import annotations

import tkinter as tk
from time import monotonic
from tkinter import ttk

from bicentenario.view import palette
from bicentenario.view.graph_canvas import GraphCanvas
from bicentenario.view.minimap import MiniMap

class GraphView(ttk.Frame):
    MINIMAP_WIDTH, MINIMAP_HEIGHT = 164, 100
    FLOW_FRAME_MS = 50
    FLOW_CYCLE_SECONDS = 0.9

    def __init__(self, parent, on_pipe_selected=None):
        super().__init__(parent, padding=(9, 7, 9, 5))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        self._wet_pipes: tuple[str, ...] = ()
        self._flow_running = False
        self._flow_job: str | None = None
        self._flow_tick_time = 0.0

        # --- barra de herramientas
        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 6))
        self.animate_flow = tk.BooleanVar(value=False)
        self.flow_toggle = ttk.Checkbutton(
            bar, text="Animar flujo", variable=self.animate_flow, command=self._apply_flow,
        )
        self.flow_toggle.pack(side="right", padx=(8, 0))

        ttk.Label(bar, text="Grafo de la red", style="Section.TLabel").pack(side="left", padx=(0, 14))
        ttk.Button(bar, text="−", width=3, style="Tool.TButton",
                   command=lambda: self.graph.zoom_out()).pack(side="left")
        ttk.Button(bar, text="+", width=3, style="Tool.TButton",
                   command=lambda: self.graph.zoom_in()).pack(side="left", padx=(4, 0))
        ttk.Button(bar, text="Ajustar", style="Tool.TButton",
                   command=lambda: self.graph.fit()).pack(side="left", padx=(4, 8))
        self.zoom_var = tk.StringVar(value="Zoom 100 %")
        ttk.Label(bar, textvariable=self.zoom_var, style="Chip.TLabel", width=11).pack(side="left")
        self.minimap_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text="Minimapa", variable=self.minimap_var,
                        command=self._toggle_minimap).pack(side="left", padx=(8, 0))

        # --- plano y barras de desplazamiento
        self.canvas = tk.Canvas(self, bg=palette.SHEET, highlightthickness=1,
                                highlightbackground=palette.BORDER, highlightcolor=palette.SAPPHIRE)
        self.canvas.grid(row=1, column=0, sticky="nsew")
        self.vbar = ttk.Scrollbar(self, orient="vertical",
                                  command=lambda *args: self.graph.scroll("y", *args))
        self.vbar.grid(row=1, column=1, sticky="ns")
        self.hbar = ttk.Scrollbar(self, orient="horizontal",
                                  command=lambda *args: self.graph.scroll("x", *args))
        self.hbar.grid(row=2, column=0, sticky="ew")

        self.graph = GraphCanvas(self.canvas, on_pipe_selected=on_pipe_selected)

        # --- minimapa (flota sobre la esquina inferior derecha del plano)
        self.minimap_canvas = tk.Canvas(
            self, width=self.MINIMAP_WIDTH, height=self.MINIMAP_HEIGHT, bg=palette.SHEET,
            highlightthickness=1, highlightbackground=palette.BORDER, cursor="hand2")
        self.minimap = MiniMap(self.minimap_canvas, self.graph, self.MINIMAP_WIDTH, self.MINIMAP_HEIGHT)
        self._toggle_minimap()
        self.graph.add_listener(self._on_graph_event)

    def set_flow_frame(self, pipe_ids: tuple[str, ...]) -> None:
        self._wet_pipes = pipe_ids
        self._apply_flow()

    def set_flow_running(self, running: bool) -> None:
        self._flow_running = running
        self._schedule_flow()

    def _apply_flow(self) -> None:
        self.graph.set_flow_pipes(self._wet_pipes if self.animate_flow.get() else ())
        self._schedule_flow()

    def _schedule_flow(self) -> None:
        if not (self._flow_running and self._wet_pipes and self.animate_flow.get()):
            if self._flow_job is not None:
                self.after_cancel(self._flow_job)
                self._flow_job = None
        elif self._flow_job is None:
            self._flow_tick_time = monotonic()
            self._flow_job = self.after(self.FLOW_FRAME_MS, self._tick_flow)

    def _tick_flow(self) -> None:
        self._flow_job = None
        self.graph.advance_flow((monotonic() - self._flow_tick_time) / self.FLOW_CYCLE_SECONDS)
        self._schedule_flow()

    def destroy(self) -> None:
        self.set_flow_running(False)
        super().destroy()

    def _toggle_minimap(self) -> None:
        if self.minimap_var.get():
            self.minimap_canvas.place(in_=self.canvas, relx=1.0, rely=1.0, x=-14, y=-14, anchor="se")
            tk.Misc.tkraise(self.minimap_canvas)
        else:
            self.minimap_canvas.place_forget()

    def _on_graph_event(self, event: str) -> None:
        if event in ("view", "network"):
            view = self.graph.view
            self.hbar.set(*view.scroll_fractions("x"))
            self.vbar.set(*view.scroll_fractions("y"))
            self.zoom_var.set(f"Zoom {view.zoom_percent():.0f} %")