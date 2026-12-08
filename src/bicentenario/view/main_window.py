"""Ventana principal .
La ventana no contiene logica de simulación: pide datos a ``AppController`` y
reproduce el historial con ``PlaybackController``. Todo lo que pueede fallar por
una acción del usuario pasa por ``_safe``, que muestra el mensaje en un cuadro
de diálogo en vez de cerrar la aplicación con un traceback.
"""

from __future__ import annotations

import sys
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from bicentenario.controller.app_controller import AppController
from bicentenario.controller.simulation_controller import PlaybackController, PlaybackState
from bicentenario.errors import BicentenarioError, InputValidationError, InvalidStateError
from bicentenario.io.records import Severity
from bicentenario.io.validators import validate_simulation_params
from bicentenario.model.algorithms.critical_pipes import critical_pipes
from bicentenario.model.simulation.snapshot import Snapshot
from bicentenario.view import palette
from bicentenario.view.flow_chart import show_flow_chart
from bicentenario.view.color_scale import classify, utilization_color
from bicentenario.view.compare_dialog import CompareDialog
from bicentenario.view.graph_view import GraphView
from bicentenario.view.panels.controls import ControlsPanel
from bicentenario.view.panels.critical_table import CriticalTable
from bicentenario.view.panels.legend import LegendPanel
from bicentenario.view.panels.pipe_info import PipeInfoPanel
from bicentenario.view.panels.summary import SummaryPanel
from bicentenario.view.theme import apply_theme

DEMO_MODE = False       # True solo si se vuelve a usar un historial de demostración (ver AppController)
DEMO_NOTICE = "DEMOSTRACIÓN: los porcentajes son inventados para probar la interfaz, NO son resultados reales."
PLAYBACK_INTERVAL_MS = 250


class MainWindow:
    def __init__(self, root: tk.Tk, default_data: str | Path | None = None):
        self.root = root
        root.title("Red de alcantarillado – Ciudad Bicentenario" + ("  [DEMO]" if DEMO_MODE else ""))
        win_width = min(1360, max(1100, root.winfo_screenwidth() - 32))
        win_height = min(850, max(620, root.winfo_screenheight() - 90))
        root.geometry(f"{win_width}x{win_height}")
        root.minsize(1100, 620)
        root.report_callback_exception = self._on_unexpected_error
        apply_theme(root)

        self.app = AppController()
        self.playback = PlaybackController(root, self._on_frame, self._on_state,
                                           interval_ms=PLAYBACK_INTERVAL_MS)
        self._history = None
        self._frame: Snapshot | None = None
        self._step_min = 1.0
        self._scenario_label = ""
        self._compare_dialog: CompareDialog | None = None

        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._on_state(PlaybackState.EMPTY)
        if default_data is not None and Path(default_data).exists():
            root.after(100, lambda: self._load(default_data))     # tras mostrarse la ventana
        else:
            self._status("Abra el archivo de datos del docente para comenzar.")

    def _build(self) -> None:
        root = self.root
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        header = ttk.Frame(root, style="Header.TFrame", padding=(18, 9))
        header.grid(row=0, column=0, sticky="ew")
        mark = tk.Canvas(header, width=36, height=36, background=palette.HEADER, highlightthickness=0)
        mark.pack(side="left", padx=(0, 12))
        mark.create_oval(1, 1, 35, 35, fill=palette.PRIMARY, outline="")
        mark.create_line(12, 12, 24, 18, 12, 24, fill=palette.WHITE, width=1.5)
        for x, y in ((11, 12), (11, 24), (25, 18)):
            mark.create_oval(x - 2, y - 2, x + 2, y + 2, fill=palette.WHITE, outline="")
        heading = ttk.Frame(header, style="Header.TFrame")
        heading.pack(side="left")
        ttk.Label(heading, text="Ciudad Bicentenario", style="Title.TLabel").pack(anchor="w")
        ttk.Label(heading, text="Red de alcantarillado · Cartagena", style="HeaderMeta.TLabel").pack(anchor="w")
        self.network_var = tk.StringVar(value="Sin datos cargados")
        ttk.Label(header, textvariable=self.network_var, style="HeaderMeta.TLabel").pack(side="right")

        top = ttk.Frame(root, style="Toolbar.TFrame", padding=(14, 7))
        top.grid(row=1, column=0, sticky="ew")
        ttk.Button(top, text="Abrir Excel…", command=lambda: self._safe(self._open_excel)).pack(side="left")
        ttk.Button(top, text="Abrir carpeta CSV…", command=lambda: self._safe(self._open_csv_folder)).pack(
            side="left", padx=(6, 0))
        self.report_btn = ttk.Button(top, text="Avisos de datos",
                                     command=lambda: self._safe(self._show_report_dialog))
        self.report_btn.pack(side="left", padx=(6, 0))
        self.export_btn = ttk.Button(top, text="Exportar reporte…",
                                     command=lambda: self._safe(self._export_report))
        self.export_btn.pack(side="left", padx=(6, 0))
        self.compare_btn = ttk.Button(top, text="Comparar escenarios…",
                                      command=lambda: self._safe(self._open_compare))
        self.compare_btn.pack(side="left", padx=(6, 0))
        self.max_flow_btn = ttk.Button(top, text="Flujo máximo…",
                                      command=lambda: self._safe(self._show_max_flow))
        self.max_flow_btn.state(["disabled"])
        self.max_flow_btn.pack(side="left", padx=(6, 0))
        self.search_var = tk.StringVar()
        ttk.Button(top, text="Buscar", style="Accent.TButton",
                   command=lambda: self._safe(self._search_pipe)).pack(side="right")
        search_entry = ttk.Entry(top, textvariable=self.search_var, width=10)
        search_entry.pack(side="right", padx=4)
        search_entry.bind("<Return>", lambda _e: self._safe(self._search_pipe))
        ttk.Label(top, text="ID de tubería").pack(side="right")

        # --- cuerpo: a la izquierda el grafo con la tabla debajo; a la derecha, de arriba a abajo,
        #     todos los paneles (simulación, leyenda y tubería seleccionada) con toda la altura
        body = ttk.Frame(root, style="Workspace.TFrame")
        body.grid(row=2, column=0, sticky="nsew")
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=1)

        left = ttk.Frame(body, style="Workspace.TFrame")
        left.grid(row=0, column=0, sticky="nsew", padx=(14, 6), pady=(10, 0))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(0, weight=1)

        self.graph_view = GraphView(left, on_pipe_selected=self._pipe_clicked)
        self.graph_view.grid(row=0, column=0, sticky="nsew")
        self.graph = self.graph_view.graph

        bottom = ttk.Frame(left, style="Workspace.TFrame")
        bottom.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        bottom.columnconfigure(0, weight=1)
        self.critical = CriticalTable(bottom, on_select=self._critical_chosen,
                                      on_peak=lambda row: self._safe(self._go_to_peak, row))
        self.critical.grid(row=0, column=0, sticky="ew")
        self.summary = SummaryPanel(bottom)
        self.summary.grid(row=0, column=1, sticky="ns", padx=(10, 0))

        sidebar = ttk.Frame(body, style="Workspace.TFrame")
        sidebar.grid(row=0, column=1, sticky="nsew", padx=(6, 14), pady=(10, 0))
        sidebar.columnconfigure(0, weight=1)
        sidebar.rowconfigure(0, weight=1)
        self.side_canvas = tk.Canvas(sidebar, width=1, height=1, bg=palette.WORKSPACE, highlightthickness=0)
        self.side_canvas.grid(row=0, column=0, sticky="nsew")
        scroll = ttk.Scrollbar(sidebar, orient="vertical", command=self.side_canvas.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.side_canvas.configure(yscrollcommand=scroll.set)
        side = ttk.Frame(self.side_canvas, style="Workspace.TFrame")
        side_item = self.side_canvas.create_window(0, 0, window=side, anchor="nw")

        def resize_sidebar(_event=None):
            width, height = side.winfo_reqwidth(), side.winfo_reqheight()
            self.side_canvas.configure(width=width, scrollregion=(0, 0, width, height))
            if height > self.side_canvas.winfo_height():
                scroll.grid()
            else:
                scroll.grid_remove()
                self.side_canvas.yview_moveto(0)

        def resize_sidebar_view(event):
            self.side_canvas.itemconfigure(side_item, width=event.width)
            resize_sidebar()

        side.bind("<Configure>", resize_sidebar)
        self.side_canvas.bind("<Configure>", resize_sidebar_view)
        self.controls = ControlsPanel(
            side,
            on_start=lambda: self._safe(self._start),
            on_pause=lambda: self._safe(self.playback.pause),
            on_resume=lambda: self._safe(self.playback.resume),
            on_reset=lambda: self._safe(self.playback.reset),
            on_seek=lambda step: self._safe(self.playback.seek, step))
        self.controls.pack(fill="x")
        self.details = ttk.Notebook(side)
        self.details.pack(fill="x", pady=(10, 0))
        self.pipe_info = PipeInfoPanel(
            self.details, on_connections=self._refresh_connections, on_chart=self._show_chart,
        )
        self.details.add(self.pipe_info, text="Tubería")
        self.details.add(LegendPanel(self.details), text="Leyenda")
        root.after_idle(resize_sidebar)

        # --- barra de estado
        self.status_var = tk.StringVar()
        ttk.Label(root, textvariable=self.status_var, anchor="w", style="Status.TLabel").grid(
            row=3, column=0, sticky="ew", pady=(3, 0))

    def _open_excel(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="Abrir DataSetBicentenario.xlsx",
            filetypes=[("Libro de Excel", "*.xlsx *.xlsm"), ("Todos los archivos", "*.*")])
        if path:
            self._load(path)

    def _open_csv_folder(self) -> None:
        path = filedialog.askdirectory(parent=self.root, title="Carpeta con los CSV")
        if path:
            self._load(path)

    def _load(self, path) -> None:
        self.network_var.set("Sin datos cargados")
        self.summary.set_text("Seleccione un escenario después de cargar los datos.")
        self._close_compare()
        self.playback.clear()
        self.graph_view.set_flow_frame(())
        self._history, self._frame = None, None
        self.graph.select_pipe(None)
        self.pipe_info.clear()
        self.critical.select_pipe(None)
        self.critical.set_rows([])
        try:
            report = self.app.load(path)
        except BicentenarioError as exc:
            messagebox.showerror("No se pudo cargar el archivo", str(exc), parent=self.root)
            self.graph.set_network({}, [], [], [])
            self._status("No se cargaron datos.")
            self._on_state(PlaybackState.EMPTY)
            return

        if not self.app.loaded:
            self.graph.set_network({}, [], [], [])
            self._on_state(PlaybackState.EMPTY)
            self._status(f"Datos con errores: {report.summary()}")
            self._show_report_dialog()
            return

        dataset = self.app.dataset
        self.network_var.set(f"{len(dataset.node_ids())} nodos  ·  {len(dataset.pipes)} tuberías")
        self.graph.set_network(self.app.layout, dataset.pipes, dataset.sources, dataset.sinks,
                               paths=self.app.paths)
        self.controls.set_scenarios(self.app.scenario_choices())
        self.summary.set_text("Seleccione un escenario y pulse «Iniciar».")
        self._on_state(PlaybackState.EMPTY)
        warn = f" · {len(report.warnings)} aviso(s): pulse «Avisos de datos»" if report.warnings else ""
        self._status(f"Datos cargados: {len(dataset.pipes)} tuberías, {len(dataset.node_ids())} nodos, "
                     f"{len(dataset.sources)} fuentes, {len(dataset.sinks)} sumidero(s){warn}")

    def _show_report_dialog(self) -> None:
        report = self.app.report
        if report is None:
            raise InvalidStateError("Todavía no se ha cargado ningún archivo.")
        text = report.format(Severity.INFO) or "Sin observaciones."
        lines = text.splitlines()
        if len(lines) > 25:
            text = "\n".join(lines[:25]) + f"\n… y {len(lines) - 25} más."
        show = messagebox.showerror if report.has_errors else messagebox.showinfo
        show("Revisión de los datos", f"{report.summary()}\n\n{text}", parent=self.root)

    def _show_max_flow(self) -> None:
        result = self.app.calculate_max_flow()
        rows = []
        for pipe_id in result.min_cut_pipe_ids:
            pipe = self.app.pipe(pipe_id)
            rows.append(f"{pipe.id} · {pipe.from_node} → {pipe.to_node} · {pipe.qmax:.5f} m³/s")
        cut = "\n".join(rows) or "Sin tuberías en el corte."
        dialog = tk.Toplevel(self.root)
        dialog.title("Flujo máximo de la red")
        dialog.transient(self.root)
        body = ttk.Frame(dialog, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text=f"Caudal máximo teórico  {result.total_m3_s:.5f} m³/s").pack(anchor="w")
        peak = self.app.last_discharge_peak()
        observed = "Ejecute un escenario para consultar la descarga simulada."
        if peak is not None:
            observed = (f"Escenario {peak.scenario_id} · pico de descarga {peak.flow_m3_s:.5f} m³/s"
                        f" · minuto {peak.time_min:g}")
        ttk.Label(body, text=observed).pack(anchor="w", pady=(4, 12))
        ttk.Label(body, text=f"Tuberías del corte mínimo\n{cut}").pack(anchor="w")

        controls = ttk.Frame(body)
        controls.pack(fill="x", pady=(12, 4))
        ttk.Label(controls, text="Tubería").pack(side="left")
        pipe_ids = self.app.graph.pipe_ids()
        selected = tk.StringVar(value=next(iter(result.min_cut_pipe_ids), pipe_ids[0] if pipe_ids else ""))
        ttk.Combobox(controls, values=pipe_ids, textvariable=selected, state="readonly",
                     width=8).pack(side="left", padx=5)
        ttk.Label(controls, text="Capacidad de prueba (m³/s)").pack(side="left")
        capacity = ttk.Entry(controls, width=12)
        capacity.pack(side="left", padx=5)
        outcome = ttk.Label(body, wraplength=490, justify="left")

        def compare_capacity() -> None:
            trial = self.app.max_flow_with_capacity(selected.get(), capacity.get())
            difference = trial.total_m3_s - result.total_m3_s
            trial_cut = ", ".join(trial.min_cut_pipe_ids) or "Sin tuberías en el corte"
            outcome.configure(text=f"Nuevo máximo  {trial.total_m3_s:.5f} m³/s"
                                   f" · cambio {difference:+.5f} m³/s\nCorte mínimo  {trial_cut}")

        ttk.Button(controls, text="Probar", command=lambda: self._safe(compare_capacity)).pack(side="left")
        outcome.pack(anchor="w", pady=5)
        ttk.Button(body, text="Cerrar", command=dialog.destroy).pack(anchor="e")
        dialog.wait_visibility()
        dialog.grab_set()

    def _start(self) -> None:
        if not self.app.loaded:
            raise InvalidStateError("Primero cargue los datos (botón «Abrir Excel…»).")
        scenario_id = self.controls.get_scenario_id()
        if scenario_id is None:
            raise InputValidationError("Seleccione un escenario de lluvia.")
        params = validate_simulation_params(*self.controls.get_params_text())

        history = self.app.run_simulation(scenario_id, params)

        self._history = history
        self._step_min = params.step_min
        self._scenario_label = self.controls.scenario_var.get()
        self.critical.set_rows(critical_pipes(history), step_min=params.step_min)
        self.playback.load(history)
        self.controls.set_range(self.playback.last_step)
        self.playback.start()
        self._refresh_actions()

    def _on_frame(self, step: int, frame) -> None:
        """Se llama en cada instante mostrado (avance, salto o reinicio)."""
        self._frame = frame
        self.graph.set_colors({pid: utilization_color(pct) for pid, pct in frame.items()})
        self.graph_view.set_flow_frame(tuple(
            pipe_id for pipe_id, state in frame.pipes.items() if state.in_transit_m3 > 1e-9
        ))
        last = self.playback.last_step
        self.controls.set_time(f"t = {step * self._step_min:g} min   (paso {step} de {last})")
        self.controls.set_position(step)
        self._refresh_pipe_info()
        self._refresh_summary(frame)

    def _on_state(self, state: PlaybackState) -> None:
        self.controls.apply_state(self.app.loaded, state)
        self.graph_view.set_flow_running(state is PlaybackState.RUNNING)
        self._refresh_actions()
        messages = {
            PlaybackState.RUNNING: "Simulación en curso…",
            PlaybackState.PAUSED: "Simulación en pausa. Puede consultar instantes anteriores.",
            PlaybackState.FINISHED: "Simulación terminada. Puede revisar cualquier instante.",
        }
        if state in messages:
            self._status(messages[state] + (f"  [{DEMO_NOTICE}]" if DEMO_MODE else ""))

    def _refresh_summary(self, frame: Snapshot) -> None:
        over = sum(1 for pct in frame.values() if classify(pct).key == "exceeded")
        worst_id, worst_pct = max(frame.items(), key=lambda item: (item[1], item[0]))
        self.summary.show_metrics(
            scenario=self._scenario_label,
            overloads=f"{over} de {len(frame)}",
            peak=f"{worst_id} · {worst_pct:.1f} %",
            discharge=f"{frame.discharged_m3:.3f} m³" if frame.rainfall_m3 is not None else "—",
        )

    def _refresh_actions(self) -> None:
        """Habilita «Exportar» solo con una simulación hecha y «Comparar» solo con datos cargados."""
        self.export_btn.state(["!disabled"] if self.app.last_run is not None else ["disabled"])
        self.compare_btn.state(["!disabled"] if self.app.loaded else ["disabled"])
        self.max_flow_btn.state(["!disabled"] if self.app.loaded else ["disabled"])

    def _export_report(self) -> None:
        if self.app.last_run is None:
            raise InvalidStateError("Primero ejecute una simulación (botón «Iniciar») para exportar el reporte.")
        folder = filedialog.askdirectory(parent=self.root, title="Carpeta donde guardar el reporte")
        if not folder:
            return
        out_dir, files = self.app.export_report(folder)
        names = "\n".join(f"  • {path.name}" for path in files)
        messagebox.showinfo("Reporte generado", f"Se guardó en:\n{out_dir}\n\nArchivos:\n{names}",
                            parent=self.root)
        self._status(f"Reporte guardado en {out_dir}")

    def _open_compare(self) -> None:
        if not self.app.loaded:
            raise InvalidStateError("Primero cargue los datos (botón «Abrir Excel…»).")
        if self._compare_dialog is not None:          # ya está abierta: solo traerla al frente
            self._compare_dialog.lift()
            return
        params = validate_simulation_params(*self.controls.get_params_text())
        params_text = f"Duración: {params.duration_min:g} min · Intervalo: {params.step_min:g} min"
        self._compare_dialog = CompareDialog(
            self.root, self.app.scenario_choices(), params_text,
            on_compare=lambda a, b: self.app.compare_scenarios(a, b, params),
            on_close=self._compare_closed)

    def _compare_closed(self) -> None:
        self._compare_dialog = None

    def _close_compare(self) -> None:
        if self._compare_dialog is not None:
            self._compare_dialog.close()

    def _pipe_clicked(self, pipe_id: str | None) -> None:
        self.critical.select_pipe(pipe_id)
        if pipe_id is not None:
            self.details.select(self.pipe_info)
        self._refresh_connections()
        self._refresh_pipe_info()

    def _critical_chosen(self, pipe_id: str) -> None:
        self.graph.select_pipe(pipe_id)
        self.graph.reveal_pipe(pipe_id)
        self._pipe_clicked(pipe_id)

    def _go_to_peak(self, row) -> None:
        if self.playback.state is PlaybackState.RUNNING:
            self.playback.pause()
        self._critical_chosen(row.pipe_id)
        self.playback.seek(row.peak_step)

    def _search_pipe(self) -> None:
        self._critical_chosen(self.app.find_pipe(self.search_var.get()))

    def _refresh_connections(self) -> None:
        pipe_id = self.graph.selected
        visible = pipe_id is not None and self.pipe_info.show_connections.get()
        upstream, downstream = self.app.pipe_connections(pipe_id) if visible else (set(), set())
        self.graph.set_route_highlights(upstream, downstream)
        self.pipe_info.set_connection_counts(len(upstream), len(downstream), visible=visible)

    def _show_chart(self) -> None:
        pipe_id = self.graph.selected
        if pipe_id is not None and self._history is not None:
            show_flow_chart(
                self.root, self.app.pipe(pipe_id), self._history,
                self.playback.step, self._scenario_label,
            )

    def _refresh_pipe_info(self) -> None:
        pipe_id = self.graph.selected
        pipe = self.app.pipe(pipe_id) if pipe_id else None
        if pipe is None:
            self.pipe_info.clear()
            return
        frame = self._frame
        time_text = f"t = {frame.time_min:g} min" if frame is not None else None
        state = frame.pipes.get(pipe.id) if frame is not None else None
        self.pipe_info.show(
            pipe, time_text=time_text, pct=state.utilization_pct if state is not None else None,
            state=state,
        )

    def _status(self, text: str) -> None:
        self.status_var.set(text)

    def _safe(self, func, *args) -> None:
        """Ejecuta una acción del usuario,los errores controlados salen en un dialogo."""
        try:
            func(*args)
        except BicentenarioError as exc:
            messagebox.showwarning("No se pudo completar la acción", str(exc), parent=self.root)

    def _on_unexpected_error(self, exc_type, exc, tb) -> None:
        traceback.print_exception(exc_type, exc, tb, file=sys.stderr)
        messagebox.showerror(
            "Error inesperado",
            f"{exc_type.__name__}: {exc}\n\nLa aplicación sigue abierta. "
            "Los detalles están en la consola.", parent=self.root)

    def _on_close(self) -> None:
        self.playback.dispose()
        self.root.destroy()
