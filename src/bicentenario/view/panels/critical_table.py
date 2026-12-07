"""Tabla de picos de utilización del escenario (RF10)."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from bicentenario.model.algorithms.critical_pipes import CriticalPipe
from bicentenario.view.color_scale import LEVELS


class CriticalTable(ttk.LabelFrame):
    def __init__(self, parent, on_select, on_peak):
        super().__init__(parent, text="Picos de utilización del escenario", padding=6)
        self._on_select = on_select
        self._on_peak = on_peak
        self._rows: dict[str, CriticalPipe] = {}
        self._step_min = 1.0
        self._active_pipe: str | None = None
        self.rowconfigure(1, weight=1)
        self.columnconfigure(0, weight=1)

        actions = ttk.Frame(self)
        actions.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
        self.only_overloads = tk.BooleanVar()
        ttk.Checkbutton(actions, text="Solo sobrecargas", variable=self.only_overloads,
                        command=self._render_rows).pack(side="left")
        self.peak_btn = ttk.Button(actions, text="Ir al pico", command=self._jump)
        self.peak_btn.state(["disabled"])
        self.peak_btn.pack(side="right")

        self.tree = ttk.Treeview(self, columns=("pipe", "pct", "minute", "state"),
                                 show="headings", height=5, selectmode="browse")
        for column, heading, width in (
            ("pipe", "Tubería", 56), ("pct", "Máx. (%)", 85),
            ("minute", "Min. pico", 72), ("state", "Estado", 158),
        ):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width, anchor="w")
        for level in LEVELS:
            self.tree.tag_configure(level.key, background=level.color,
                                    foreground="white" if level.key in ("near", "exceeded") else "black")
        scroll = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        scroll.grid(row=1, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._selected)
        self.tree.bind("<Double-1>", self._double_click)
        self.tree.bind("<Return>", lambda _event: self._jump())

    def set_rows(self, rows: list[CriticalPipe], *, step_min: float = 1.0) -> None:
        self._rows = {row.pipe_id: row for row in rows}
        self._step_min = step_min
        self._render_rows()

    def _render_rows(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for row in self._rows.values():
            if not self.only_overloads.get() or row.overloaded:
                self.tree.insert(
                    "", "end", iid=row.pipe_id,
                    values=(row.pipe_id, f"{row.max_utilization_pct:.2f}",
                            f"{row.peak_step * self._step_min:g}", row.label),
                    tags=(row.level,),
                )
        self.select_pipe(self._active_pipe)

    def select_pipe(self, pipe_id: str | None) -> None:
        """Sincroniza el acceso al pico con la tubería activa, incluso si está filtrada."""
        self._active_pipe = pipe_id
        chosen = self.tree.selection()
        if pipe_id is not None and self.tree.exists(pipe_id):
            if chosen != (pipe_id,):
                self.tree.selection_set(pipe_id)
            self.tree.see(pipe_id)
        elif chosen:
            self.tree.selection_remove(*chosen)

        has_peak = pipe_id in self._rows
        self.peak_btn.configure(text=f"Ir al pico de {pipe_id}" if has_peak else "Ir al pico")
        self.peak_btn.state(["!disabled"] if has_peak else ["disabled"])

    def _selected(self, _event) -> None:
        chosen = self.tree.selection()
        if chosen and chosen[0] != self._active_pipe:
            self.select_pipe(chosen[0])
            self._on_select(chosen[0])

    def _jump(self) -> None:
        row = self._rows.get(self._active_pipe)
        if row is not None:
            self._on_peak(row)

    def _double_click(self, event) -> None:
        pipe_id = self.tree.identify_row(event.y)
        if self.tree.identify_region(event.x, event.y) == "cell" and pipe_id:
            self.select_pipe(pipe_id)
            self._jump()
