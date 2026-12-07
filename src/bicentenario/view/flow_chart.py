"""Serie temporal del caudal de la tubería seleccionada."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from bicentenario.view import palette


def show_flow_chart(parent, pipe, history, selected_step: int, scenario: str) -> tk.Toplevel:
    """Abre una gráfica con los datos ya calculados para el escenario."""
    points = [(frame.time_min, frame.pipes[pipe.id]) for frame in history]
    window = tk.Toplevel(parent)
    window.title(f"Caudal en {pipe.id}")
    window.geometry("820x500")
    window.minsize(520, 340)
    window.transient(parent)
    window.configure(background=palette.WORKSPACE)

    header = ttk.Frame(window, padding=(16, 12, 16, 6))
    header.pack(fill="x")
    ttk.Label(header, text=f"{pipe.id} · {pipe.from_node} → {pipe.to_node} · {scenario}", style="Section.TLabel").pack(side="left")
    include_demand = tk.BooleanVar(window, value=True)
    ttk.Checkbutton(header, text="Mostrar demanda", variable=include_demand,
                    command=lambda: draw()).pack(side="right")

    legend = ttk.Frame(window, padding=(16, 0, 16, 8))
    legend.pack(fill="x")
    for name, color in (("Solicitado", palette.UPSTREAM), ("Transportado", palette.PLOT_TRANSPORT),
                        ("Capacidad", palette.PLOT_CAPACITY)):
        ttk.Label(legend, text=name, foreground=color).pack(side="left", padx=(0, 14))
    current_time = points[selected_step][0]
    ttk.Label(legend, text=f"Instante seleccionado: {current_time:g} min").pack(side="right")

    canvas = tk.Canvas(window, background=palette.SHEET, highlightthickness=0)
    canvas.pack(fill="both", expand=True, padx=12, pady=(9, 12))

    def draw(_event=None):
        canvas.delete("all")
        left, top = 78, 28
        right, bottom = canvas.winfo_width() - 22, canvas.winfo_height() - 50
        if right <= left or bottom <= top:
            return
        end_time = points[-1][0] or 1.0
        series = [([state.transported_m3_s for _, state in points], palette.PLOT_TRANSPORT)]
        if include_demand.get():
            series.append(([state.requested_m3_s for _, state in points], palette.UPSTREAM))
        maximum = 1.08 * max(pipe.qmax, *(max(values) for values, _ in series))

        def x_pos(time):
            return left + time / end_time * (right - left)

        def y_pos(rate):
            return bottom - rate / maximum * (bottom - top)

        canvas.create_text(left, 13, text="Caudal (m³/s)", anchor="w", fill=palette.INK)
        canvas.create_text((left + right) / 2, bottom + 34, text="Tiempo simulado (min)", fill=palette.INK)
        for tick in range(6):
            time, rate = end_time * tick / 5, maximum * tick / 5
            x, y = x_pos(time), y_pos(rate)
            canvas.create_line(left, y, right, y, fill=palette.GRID_MAJOR)
            canvas.create_line(x, top, x, bottom, fill=palette.GRID_MINOR)
            canvas.create_text(left - 8, y, text=f"{rate:.4g}", anchor="e", fill=palette.INK)
            canvas.create_text(x, bottom + 14, text=f"{time:.4g}", fill=palette.INK)
        canvas.create_line(left, top, left, bottom, right, bottom, fill=palette.INK)
        canvas.create_line(x_pos(current_time), top, x_pos(current_time), bottom,
                           fill=palette.MUTED, dash=(4, 4))
        for values, color in reversed(series):
            line = [coordinate for (time, _), rate in zip(points, values)
                    for coordinate in (x_pos(time), y_pos(rate))]
            if len(line) >= 4:
                canvas.create_line(*line, fill=color, width=2)
        canvas.create_line(left, y_pos(pipe.qmax), right, y_pos(pipe.qmax),
                           fill=palette.PLOT_CAPACITY, width=2, dash=(5, 3))

    canvas.bind("<Configure>", draw)
    return window
