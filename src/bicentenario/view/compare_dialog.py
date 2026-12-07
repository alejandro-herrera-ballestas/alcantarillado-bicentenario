"""Ventana para comparar dos escenarios de lluvia.
Muestra, tubería por tubería, la utilización máxima de cada escenario y la
diferencia en puntos porcentuales (positivo = el escenario B exige más a la tubería).
La ventana no simula nada: llama a ``on_compare(id_a, id_b)`` (que viene del
controlador) y dibuja el resultado.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from bicentenario.errors import BicentenarioError
from bicentenario.view import palette
from bicentenario.view.color_scale import classify
from bicentenario.view.theme import result_row_tags, style_result_rows


class CompareDialog(tk.Toplevel):
    def __init__(self, parent, scenarios: list[tuple[str, str]], params_text: str,
                 on_compare: Callable[[str, str], object], on_close: Callable[[], None] | None = None):
        super().__init__(parent)
        self._ids = [sid for sid, _ in scenarios]
        self._on_compare = on_compare
        self._on_close = on_close
        self.title("Comparar escenarios")
        self.configure(background=palette.WORKSPACE)
        self.geometry("820x610")
        self.minsize(640, 420)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(2, weight=1)

        texts = [text for _, text in scenarios]
        self.var_a = tk.StringVar()
        self.var_b = tk.StringVar()
        if texts:                                       # por defecto: el 2.º contra el último
            self.var_a.set(texts[1] if len(texts) > 1 else texts[0])
            self.var_b.set(texts[-1])

        # elección de escenarios
        top = ttk.Frame(self, padding=(16, 14, 16, 8))
        top.grid(row=0, column=0, sticky="ew")
        top.columnconfigure(1, weight=1)
        ttk.Label(top, text="Escenario A:").grid(row=0, column=0, sticky="w")
        self.box_a = ttk.Combobox(top, textvariable=self.var_a, values=texts, state="readonly", width=40)
        self.box_a.grid(row=0, column=1, sticky="ew", padx=6, pady=2)
        ttk.Label(top, text="Escenario B:").grid(row=1, column=0, sticky="w")
        self.box_b = ttk.Combobox(top, textvariable=self.var_b, values=texts, state="readonly", width=40)
        self.box_b.grid(row=1, column=1, sticky="ew", padx=6, pady=2)
        self.compare_btn = ttk.Button(top, text="Comparar", command=self._compare, style="Accent.TButton")
        self.compare_btn.grid(row=0, column=2, rowspan=2, padx=(6, 0), sticky="ns")
        ttk.Label(top, text=f"{params_text}  (tomados de la ventana principal al abrir esta ventana)",
                  style="Muted.TLabel").grid(
            row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # resumen
        self.summary_var = tk.StringVar(value="Elija dos escenarios distintos y pulse «Comparar».")
        summary = ttk.LabelFrame(self, text="Resultados de la comparación", padding=(12, 8))
        summary.grid(row=1, column=0, sticky="ew", padx=12, pady=8)
        summary.columnconfigure(0, weight=1)
        result_label = ttk.Label(summary, textvariable=self.summary_var, wraplength=720, justify="left")
        result_label.grid(row=0, column=0, sticky="ew")
        summary.bind("<Configure>", lambda event: result_label.configure(wraplength=max(280, event.width - 28)))

        # tabla
        middle = ttk.Frame(self, padding=(10, 0))
        middle.grid(row=2, column=0, sticky="nsew")
        middle.rowconfigure(0, weight=1)
        middle.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(middle, columns=("pipe", "a", "b", "delta"), show="headings", height=14)
        for column, heading, width in (("pipe", "Tubería", 90), ("a", "Escenario A (%)", 150),
                                       ("b", "Escenario B (%)", 150), ("delta", "Diferencia B − A (pp)", 170)):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width, anchor="e" if column != "pipe" else "w")
        style_result_rows(self.tree)
        scroll = ttk.Scrollbar(middle, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")

        bottom = ttk.Frame(self, padding=(10, 6, 10, 10))
        bottom.grid(row=3, column=0, sticky="ew")
        bottom.columnconfigure(0, weight=1)
        ttk.Label(bottom, text="Utilización máxima de cada tubería durante toda la simulación. "
                               "La tabla destaca las tuberías sobrecargadas en el escenario B.",
                  wraplength=560, style="Muted.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(bottom, text="Cerrar", command=self.close).grid(row=0, column=1, sticky="e")

    def _selected_ids(self) -> tuple[str | None, str | None]:
        index_a, index_b = self.box_a.current(), self.box_b.current()
        id_a = self._ids[index_a] if 0 <= index_a < len(self._ids) else None
        id_b = self._ids[index_b] if 0 <= index_b < len(self._ids) else None
        return id_a, id_b

    def _compare(self) -> None:
        id_a, id_b = self._selected_ids()
        if id_a is None or id_b is None:
            messagebox.showwarning("Comparar escenarios", "Elija el escenario A y el escenario B.",
                                   parent=self)
            return
        try:
            result = self._on_compare(id_a, id_b)
        except BicentenarioError as exc:
            messagebox.showwarning("No se pudo comparar", str(exc), parent=self)
            return
        self.show_result(result)

    def show_result(self, result) -> None:
        lines = [result.summary()]
        if result.volumes_a is not None and result.volumes_b is not None:
            a, b = result.volumes_a, result.volumes_b
            lines.extend((
                f"Descargado (m³, A → B): {a.discharged_m3:,.2f} → {b.discharged_m3:,.2f}",
                f"Retenido en pozos (m³): {a.stored_m3:,.2f} → {b.stored_m3:,.2f}",
                f"En tránsito al final (m³): {a.in_transit_m3:,.2f} → {b.in_transit_m3:,.2f}",
            ))
        self.summary_var.set("\n".join(lines))
        self.tree.delete(*self.tree.get_children())
        for index, (pipe_id, a_pct, b_pct, delta) in enumerate(result.to_rows()):
            self.tree.insert("", "end", iid=pipe_id,
                             values=(pipe_id, f"{a_pct:.1f}", f"{b_pct:.1f}", f"{delta:+.1f}"),
                             tags=result_row_tags(index, classify(b_pct).key))

    def close(self) -> None:
        if self._on_close is not None:
            self._on_close()
        self.destroy()