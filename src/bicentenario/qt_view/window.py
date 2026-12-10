"""Ventana de escritorio Qt del simulador de Ciudad Bicentenario."""

from __future__ import annotations

import json
import os
import sys
from copy import copy
from pathlib import Path

from PySide6.QtCore import QIODevice, QProcess, QProcessEnvironment, QSaveFile, QSignalBlocker, QTemporaryDir, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QIcon, QKeySequence, QPalette, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressDialog, QPushButton,
    QSlider, QSplitter, QStackedWidget, QStatusBar, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

import pyqtgraph as pg

from bicentenario.controller.app_controller import AppController
from bicentenario.controller.simulation_controller import PlaybackController, PlaybackState
from bicentenario.errors import BicentenarioError, InputValidationError
from bicentenario.io.records import Severity
from bicentenario.io.validators import validate_simulation_params
from bicentenario.qt_view import palette as p
from bicentenario.qt_view.chrome import DesktopStyle, NavigationButton, Surface, action as _button, heading, label_style
from bicentenario.qt_view.network import NetworkPanel
from bicentenario.qt_view.peak_timeline import PeakTimeline
from bicentenario.qt_view.pdf_report import save_pdf
from bicentenario.qt_view.plots import ComparisonPanel, FlowPlot
from bicentenario.qt_view.simulation_job import SimulationJob
from bicentenario.view.color_scale import LEVELS

BACKGROUND_RECORDS = 40_000
MAX_JOB_RECORDS = 500_000


def _card():
    card = Surface()
    layout = QVBoxLayout(card)
    layout.setContentsMargins(12, 10, 12, 10)
    return card, layout


class QtScheduler:
    """Adapta el bucle Qt al controlador de reproducción compartido."""

    def __init__(self, parent):
        self.parent = parent

    def after(self, milliseconds, callback):
        timer = QTimer(self.parent, singleShot=True, interval=milliseconds)

        def run():
            timer.deleteLater()
            callback()

        timer.timeout.connect(run)
        timer.start()
        return timer

    def after_cancel(self, timer):
        timer.stop()
        timer.deleteLater()


class SewerWindow(QMainWindow):
    def __init__(self, default_data: Path | None = None):
        super().__init__()
        self.setWindowTitle("Ciudad Bicentenario · Simulación de alcantarillado")
        self.setMinimumSize(1080, 650)
        self.resize(1380, 800)
        self.app = AppController()
        self.playback = PlaybackController(QtScheduler(self), self._show_frame, self._update_controls)
        self.history = self.frame = self.selected = self.selected_node = None
        self._peaks = []
        self._peak_index = {}
        self._peak_timeline = None
        self._ranking_rows = []
        self._swatches = {}
        self._job = self._progress = None
        self._close_after_job = False
        self._viewer_process = QProcess(self)
        self._viewer_process.errorOccurred.connect(self._viewer_error)
        self._viewer_process.finished.connect(self._viewer_finished)
        self._viewer_session_dir = None
        self._build()
        self._update_controls(PlaybackState.EMPTY)
        if default_data and default_data.is_file():
            self.load_data(default_data)

    def _build(self):
        workspace = QWidget()
        self.setCentralWidget(workspace)
        shell = QHBoxLayout(workspace)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        rail = Surface(background=p.CHARCOAL, border=None, radius=0)
        rail.setFixedWidth(166)
        navigation = QVBoxLayout(rail)
        navigation.setContentsMargins(12, 19, 12, 15)
        navigation.setSpacing(8)
        navigation.addWidget(heading("Ciudad\nBicentenario", 16, p.SAND))
        navigation.addSpacing(13)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons = {}
        for name, title, icon in (
            ("simulation", "Simulación", "access-point-network"),
            ("comparison", "Comparación", "chart-bar"),
            ("reports", "Reportes", "file-document-outline"),
        ):
            button = NavigationButton(title, icon)
            button.clicked.connect(lambda _checked=False, page=name: self._show_page(page))
            self.nav_group.addButton(button)
            self.nav_buttons[name] = button
            navigation.addWidget(button)
        navigation.addStretch()
        self.network_stats = label_style(QLabel("Sin datos cargados"), color=p.SAND)
        self.network_stats.setWordWrap(True)
        navigation.addWidget(self.network_stats)
        shell.addWidget(rail)

        content = QWidget()
        content.setAutoFillBackground(True)
        shell.addWidget(content, 1)
        work = QVBoxLayout(content)
        work.setContentsMargins(12, 10, 12, 8)
        work.setSpacing(9)
        toolbar = QHBoxLayout()
        self.page_title = heading("Red de alcantarillado", 17)
        toolbar.addWidget(self.page_title)
        toolbar.addStretch()
        toolbar.addWidget(_button("Abrir Excel…", self._open_excel, icon="file-excel-outline"))
        toolbar.addWidget(_button("Abrir CSV…", self._open_csv, icon="folder-open-outline"))
        self.warnings = _button("Avisos", self._show_warnings, icon="alert-circle-outline")
        toolbar.addWidget(self.warnings)
        self.search_box = QWidget()
        search_layout = QHBoxLayout(self.search_box)
        search_layout.setContentsMargins(7, 0, 0, 0)
        self.search = QLineEdit(placeholderText="P25 o nodo 31")
        self.search.setMaximumWidth(145)
        self.search.setToolTip("Escribe P25 para una tubería o nodo 31 para consultar un nodo.")
        self.search.returnPressed.connect(lambda: self._safe(self._search))
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.search_shortcut.activated.connect(self._focus_search)
        search_layout.addWidget(self.search)
        search_layout.addWidget(_button("Buscar", lambda: self._safe(self._search), primary=True, icon="magnify"))
        toolbar.addWidget(self.search_box)
        work.addLayout(toolbar)

        self.pages = QStackedWidget()
        self.simulation_page = self._build_simulation_page()
        self.comparison = ComparisonPanel(self._compare, self._params, lambda: self._safe(self._show_max_flow))
        self.reports_page = self._build_reports_page()
        for page in (self.simulation_page, self.comparison, self.reports_page):
            self.pages.addWidget(page)
        work.addWidget(self.pages, 1)
        work.addWidget(self._playback_bar())
        self.setStatusBar(QStatusBar())
        self._show_page("simulation")

    def _build_simulation_page(self):
        body = QSplitter(Qt.Orientation.Horizontal)
        study = QSplitter(Qt.Orientation.Vertical)
        self.network = NetworkPanel()
        self.network.canvas.pipe_selected.connect(self._select_on_map)
        self.network.canvas.node_selected.connect(self._select_node)
        self.network.connections.toggled.connect(self._show_routes)
        self.network.flow.toggled.connect(self._update_animation)
        self.network.traversal_requested.connect(self._start_traversal)
        network_area = QWidget()
        network_layout = QVBoxLayout(network_area)
        network_layout.setContentsMargins(0, 0, 0, 0)
        viewer_controls = QHBoxLayout()
        viewer_controls.addStretch()
        self.viewer_button = _button("Ver en 3D", lambda: self._safe(self._open_viewer))
        self.viewer_button.setToolTip("Abre la red y el instante actual en una ventana de Unity.")
        viewer_controls.addWidget(self.viewer_button)
        network_layout.addLayout(viewer_controls)
        network_layout.addWidget(self.network, 1)
        study.addWidget(network_area)

        results = QSplitter(Qt.Orientation.Horizontal)
        self.series = FlowPlot()
        self.series.time_requested.connect(self._seek_time)
        results.addWidget(self.series)
        ranking, rank_layout = _card()
        rank_head = QHBoxLayout()
        rank_head.addWidget(heading("Demanda hasta ahora"), 1)
        self.only_overloaded = QCheckBox("Solo sobrecargas")
        self.only_overloaded.toggled.connect(self._fill_ranking)
        rank_head.addWidget(self.only_overloaded)
        self.peak_button = _button("Ir al pico", self._go_to_peak, icon="chart-line")
        self.peak_button.setToolTip("Saltar al pico de demanda de la tubería en todo el escenario.")
        rank_head.addWidget(self.peak_button)
        rank_layout.addLayout(rank_head)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Tubería", "Máx. (%)", "Min. pico", "Estado", "Mapa"])
        self.table.horizontalHeaderItem(1).setToolTip("Mayor demanda observada hasta el instante consultado.")
        self.table.horizontalHeaderItem(4).setToolTip("Color actual de la tubería en la vista elegida del grafo.")
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        for column, sample in ((0, "Tubería"), (1, "Máx. (%)"), (2, "Min. pico"), (4, "Mapa")):
            self.table.setColumnWidth(column, header.fontMetrics().horizontalAdvance(sample) + 14)
        self.table.itemSelectionChanged.connect(self._table_selected)
        self.table.cellDoubleClicked.connect(self._go_to_peak)
        self.network.view_mode.currentIndexChanged.connect(self._update_ranking_colors)
        rank_layout.addWidget(self.table)
        results.addWidget(ranking)
        results.setSizes([480, 450])
        study.addWidget(results)
        study.setSizes([380, 255])
        body.addWidget(study)

        side = QTabWidget()
        controls, controls_layout = _card()
        controls_layout.addWidget(self._simulation())
        stats, stats_layout = _card()
        self.summary = QLabel("Ejecuta un escenario para ver los resultados.")
        self.summary.setWordWrap(True)
        stats_layout.addWidget(self.summary)
        controls_layout.addWidget(stats)
        controls_layout.addWidget(self._legend())
        controls_layout.addStretch()
        side.addTab(controls, "Simulación")
        self.inspector, inspector_layout = _card()
        details = QFormLayout()
        self.inspect_values = {}
        for field, label in (
            ("pipe", "Tubería"), ("connection", "Conexión"), ("length", "Longitud"),
            ("diameter", "Diámetro"), ("roughness", "Rugosidad n"), ("slope", "Pendiente S"),
            ("capacity", "Capacidad máxima"), ("time", "Instante"), ("requested", "Solicitado"),
            ("transported", "Transportado"), ("transit", "En tránsito"), ("stored", "Retenido"),
            ("use", "Utilización transportada"), ("demand", "Demanda / capacidad"),
        ):
            value = QLabel("—")
            self.inspect_values[field] = value
            details.addRow(label, value)
        inspector_layout.addLayout(details)
        self.route_note = label_style(QLabel(), color=p.UPSTREAM)
        self.downstream_note = label_style(QLabel(), color=p.DOWNSTREAM)
        inspector_layout.addWidget(self.route_note)
        inspector_layout.addWidget(self.downstream_note)
        inspector_layout.addStretch()
        side.addTab(self.inspector, "Tubería")
        self.node_inspector, node_layout = _card()
        fields = QFormLayout()
        self.node_values = {}
        for field, label in (
            ("id", "Nodo"), ("kind", "Tipo"), ("incoming", "Tuberías entrantes"),
            ("outgoing", "Tuberías salientes"), ("time", "Instante"),
            ("flow", "Caudal recibido"), ("stored", "Volumen retenido"),
        ):
            value = QLabel("—")
            self.node_values[field] = value
            fields.addRow(label, value)
        node_layout.addLayout(fields)
        node_layout.addStretch()
        side.addTab(self.node_inspector, "Nodo")
        side.setMinimumWidth(285)
        self.side = side
        body.addWidget(side)
        body.setStretchFactor(0, 5)
        body.setStretchFactor(1, 1)
        body.setSizes([990, 320])
        return body

    def _build_reports_page(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        card, card_layout = _card()
        card_layout.addWidget(heading("Última simulación"))
        self.report_summary = label_style(QLabel(), color=p.MUTED)
        self.report_summary.setWordWrap(True)
        card_layout.addWidget(self.report_summary)
        actions = QHBoxLayout()
        self.report_button = _button(
            "Exportar TXT y CSV…", lambda: self._safe(self._export), primary=True, icon="download",
        )
        self.pdf_button = _button("Exportar PDF…", lambda: self._safe(self._export_pdf), icon="file-pdf-box")
        actions.addWidget(self.report_button)
        actions.addWidget(self.pdf_button)
        actions.addStretch()
        card_layout.addLayout(actions)
        self.report_destination = label_style(QLabel(), color=p.MUTED)
        self.report_destination.setWordWrap(True)
        self.report_destination.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        card_layout.addWidget(self.report_destination)
        layout.addWidget(card)

        contents, list_layout = _card()
        list_layout.addWidget(heading("Archivos que se generan"))
        for description in (
            "Reporte en texto con los picos de utilización y el balance de agua.",
            "Resumen, tuberías críticas e historial de caudales en CSV.",
            "Comparación de utilización y volúmenes cuando corresponde al escenario exportado.",
            "PDF opcional con el mapa del instante seleccionado, los mayores picos y el balance de masa.",
        ):
            detail = QLabel(description)
            detail.setWordWrap(True)
            list_layout.addWidget(detail)
        layout.addWidget(contents)
        layout.addStretch()
        return page

    def _show_page(self, page):
        title, widget = {
            "simulation": ("Red de alcantarillado", self.simulation_page),
            "comparison": ("Comparación de escenarios", self.comparison),
            "reports": ("Reportes de simulación", self.reports_page),
        }[page]
        self.nav_buttons[page].setChecked(True)
        self.pages.setCurrentWidget(widget)
        self.page_title.setText(title)
        self.search_box.setVisible(page == "simulation")
        self._update_animation()

    def _focus_search(self):
        self._show_page("simulation")
        self.search.setFocus()

    def _simulation(self):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        self.scenario = QComboBox()
        self.duration = QLineEdit("60")
        self.interval = QLineEdit("1")
        form = QFormLayout()
        form.addRow("Escenario", self.scenario)
        form.addRow("Duración (min)", self.duration)
        form.addRow("Intervalo (min)", self.interval)
        layout.addLayout(form)
        self.start = _button("Iniciar", lambda: self._safe(self._start), primary=True, icon="play")
        layout.addWidget(self.start)
        return box

    def _playback_bar(self):
        timeline = Surface()
        row = QHBoxLayout(timeline)
        row.setContentsMargins(9, 5, 9, 5)
        self.pause = _button("Pausar", self.playback.pause, icon="pause")
        self.resume = _button("Reanudar", self.playback.resume, icon="play")
        self.reset = _button("Reiniciar", self.playback.reset, icon="restart")
        for button in (self.pause, self.resume, self.reset):
            row.addWidget(button)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setToolTip("Seleccionar un instante de la simulación")
        self.slider.valueChanged.connect(self._seek)
        row.addWidget(self.slider, 1)
        self.clock = heading("0 min", 12, p.ACCENT_INK)
        self.clock.setMinimumWidth(186)
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.clock)
        return timeline

    def _legend(self):
        legend = QWidget()
        grid = QGridLayout(legend)
        grid.setContentsMargins(2, 4, 2, 0)
        scale = QLabel("Capacidad usada (%)")
        self.network.view_mode.currentIndexChanged.connect(
            lambda: scale.setText(
                "Capacidad usada (%)" if self.network.view_mode.currentData() == "transported"
                else "Demanda / capacidad (%)"
            )
        )
        grid.addWidget(scale, 0, 0, 1, 3)
        levels = [(level.color, level.range_text, level.description) for level in LEVELS]
        levels.append((p.IDLE_PIPE, "—", "Sin simulación"))
        for index, (color, bounds, label) in enumerate(levels, start=1):
            chip = Surface(background=color, border=None, radius=3)
            chip.setFixedSize(12, 12)
            grid.addWidget(chip, index, 0)
            grid.addWidget(QLabel(bounds), index, 1)
            description = QLabel(label)
            description.setWordWrap(True)
            grid.addWidget(description, index, 2)
        grid.setColumnStretch(2, 1)
        return legend

    def _safe(self, action):
        try:
            action()
        except BicentenarioError as exc:
            QMessageBox.warning(self, "Ciudad Bicentenario", str(exc))

    def _open_viewer(self):
        from visualizacion_3d.puente import viewer_session

        root = Path(__file__).resolve().parents[3]
        packaged = getattr(sys, "frozen", False)
        default_viewer = (Path(sys.executable).parent / "visor3d/Bicentenario.exe"
                          if packaged else root / "visualizacion_3d/unity/Build/Bicentenario.exe")
        executable = Path(os.environ.get("BICENTENARIO_VIEWER", default_viewer)).resolve()
        running = self._viewer_process.state() != QProcess.ProcessState.NotRunning
        if not running and not executable.is_file():
            hint = ("Vuelve a extraer la distribución completa." if packaged else
                    "En Unity, usa Bicentenario → Compilar visor Windows.")
            raise InputValidationError(f"El ejecutable 3D no está disponible. {hint}")
        if self._viewer_session_dir is None:
            self._viewer_session_dir = QTemporaryDir()
        directory = self._viewer_session_dir
        if not directory.isValid():
            raise InputValidationError("No se pudo preparar la carpeta temporal del visor 3D.")
        session = Path(directory.filePath("sesion.json"))
        payload = viewer_session(self.app, self.frame.step if self.frame is not None else 0,
                                 self.selected, self.network.canvas.color_mode)
        contents = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode("utf-8")
        output = QSaveFile(str(session))
        if not output.open(QIODevice.OpenModeFlag.WriteOnly):
            raise InputValidationError(f"No se pudo preparar la sesión 3D. {output.errorString()}")
        if output.write(contents) != len(contents) or not output.commit():
            raise InputValidationError(f"No se pudo guardar la sesión 3D. {output.errorString()}")
        if running:
            self.statusBar().showMessage("Sesión 3D actualizada.", 4000)
            return
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("BICENTENARIO_ROOT", str(root))
        environment.insert("BICENTENARIO_PYTHON", sys.executable)
        environment.insert("BICENTENARIO_SESSION", str(session))
        if packaged:
            environment.insert("BICENTENARIO_BRIDGE", sys.executable)
            environment.insert("PYINSTALLER_RESET_ENVIRONMENT", "1")
        self._viewer_process.setProcessEnvironment(environment)
        self._viewer_process.setWorkingDirectory(str(root))
        self.viewer_button.setText("Actualizar vista 3D")
        arguments = ["-screen-fullscreen", "0"]
        if packaged and sys.platform == "win32":
            # Unity debe cargar sus propias DLL, fuera del directorio del intérprete congelado.
            from ctypes import windll

            windll.kernel32.SetDllDirectoryW(None)
            try:
                self._viewer_process.start(str(executable), arguments)
                self._viewer_process.waitForStarted(1000)
            finally:
                windll.kernel32.SetDllDirectoryW(str(sys._MEIPASS))
        else:
            self._viewer_process.start(str(executable), arguments)

    def _viewer_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.viewer_button.setText("Ver en 3D")
            QMessageBox.warning(self, "Visor 3D", self._viewer_process.errorString())

    def _viewer_finished(self, exit_code, _exit_status):
        self.viewer_button.setText("Ver en 3D")
        if exit_code != 0:
            self.statusBar().showMessage(f"El visor 3D se cerró con código {exit_code}.", 6000)

    def _open_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir Excel", "", "Excel (*.xlsx *.xlsm)")
        if path:
            self._safe(lambda: self.load_data(path))

    def _open_csv(self):
        folder = QFileDialog.getExistingDirectory(self, "Carpeta de CSV")
        if folder:
            self._safe(lambda: self.load_data(folder))

    def load_data(self, path):
        if self._job is not None:
            self._job.cancel()
        self.comparison.set_scenarios([])
        self.report_destination.clear()
        self.playback.clear()
        self.history = self.frame = self.selected = self.selected_node = None
        self._peaks.clear()
        self._peak_index.clear()
        self._peak_timeline = None
        self.scenario.clear()
        self.network.set_traversal_origin(None)
        self.network.canvas.set_network({}, [], (), ())
        self.network.set_peaks((), None)
        self.network_stats.setText("Sin datos cargados")
        self.summary.setText("Ejecuta un escenario para ver los resultados.")
        self.clock.setText("0 min")
        self.slider.setRange(0, 0)
        self._fill_ranking()
        self._refresh_selection()
        self._show_node_inspector()
        try:
            report = self.app.load(path)
        finally:
            self._update_controls(PlaybackState.EMPTY)
        if report.has_errors:
            self._show_warnings()
            return
        dataset = self.app.dataset
        self.network.canvas.set_network(self.app.layout, dataset.pipes, dataset.sources, dataset.sinks, self.app.paths)
        self.network_stats.setText(f"{len(dataset.node_ids())} nodos · {len(dataset.pipes)} tuberías")
        choices = self.app.scenario_choices()
        self.comparison.set_scenarios(choices)
        for scenario_id, label in choices:
            self.scenario.addItem(label, scenario_id)
        light_rain = self.scenario.findData("2")
        self.scenario.setCurrentIndex(max(light_rain, 0))
        self.statusBar().showMessage(f"Datos cargados · {len(report.warnings)} aviso(s)")

    def _show_warnings(self):
        report = self.app.report
        if report is not None:
            info = QMessageBox.warning if report.has_errors else QMessageBox.information
            info(self, "Avisos de datos", report.format(Severity.INFO) or "Sin observaciones.")

    def _params(self):
        return validate_simulation_params(self.duration.text(), self.interval.text())

    def _start(self):
        scenario = self.scenario.currentData()
        if scenario is None:
            raise InputValidationError("Selecciona un escenario de lluvia.")
        params = self._params()

        def operation(model, on_step):
            history = model.run_simulation(scenario, params, on_step=on_step)
            return model.last_run, PeakTimeline(history)

        self._run_job(params, 1, "Calculando la simulación…", operation, self._accept_run)

    def _accept_run(self, result):
        run, self._peak_timeline = result
        self.app.last_run = run
        self.history = run.history
        self._peaks = self._peak_timeline.at(len(self.history) - 1)
        self.report_destination.clear()
        self._peak_index = {row.pipe_id: row for row in self._peaks}
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, len(self.history) - 1)
        self.series.set_series(self.history, self.app.pipe(self.selected))
        self.playback.load(self.history)
        self.network.set_peaks(self._peaks, self.history)
        self._update_ranking_colors()
        self.playback.start()

    def _show_max_flow(self):
        result = self.app.calculate_max_flow()
        dialog = QDialog(self)
        dialog.setWindowTitle("Flujo máximo de la red")
        dialog.setMinimumWidth(460)
        layout = QVBoxLayout(dialog)
        layout.addWidget(heading(f"Máximo teórico  {result.total_m3_s:.5f} m³/s", 16))
        cut = ", ".join(result.min_cut_pipe_ids) or "Sin tuberías en el corte"
        layout.addWidget(QLabel(f"Corte mínimo  {cut}"))
        peak = self.app.last_discharge_peak()
        observed = "Ejecuta un escenario para consultar el pico de descarga."
        if peak is not None:
            observed = (f"Escenario {peak.scenario_id} · pico de descarga {peak.flow_m3_s:.5f} m³/s"
                        f" · minuto {peak.time_min:g}")
        peak_label = QLabel(observed)
        peak_label.setWordWrap(True)
        layout.addWidget(peak_label)

        layout.addSpacing(8)
        layout.addWidget(heading("Probar capacidad de una tubería"))
        form = QFormLayout()
        pipes = QComboBox()
        pipes.addItems(self.app.graph.pipe_ids())
        if result.min_cut_pipe_ids:
            pipes.setCurrentText(result.min_cut_pipe_ids[0])
        capacity = QLineEdit()
        form.addRow("Tubería", pipes)
        form.addRow("Capacidad de prueba (m³/s)", capacity)
        layout.addLayout(form)
        outcome = QLabel()
        outcome.setWordWrap(True)

        def show_current_capacity():
            pipe = self.app.pipe(pipes.currentText())
            capacity.setPlaceholderText(f"Actual {pipe.qmax:.5f}" if pipe else "")
            outcome.clear()

        def compare_capacity():
            try:
                trial = self.app.max_flow_with_capacity(pipes.currentText(), capacity.text())
            except BicentenarioError as error:
                outcome.setText(str(error))
                return
            difference = trial.total_m3_s - result.total_m3_s
            trial_cut = ", ".join(trial.min_cut_pipe_ids) or "Sin tuberías en el corte"
            outcome.setText(f"Nuevo máximo  {trial.total_m3_s:.5f} m³/s"
                            f" · cambio {difference:+.5f} m³/s\nCorte mínimo  {trial_cut}")

        pipes.currentTextChanged.connect(show_current_capacity)
        show_current_capacity()
        test_capacity = _button("Probar intervención", compare_capacity, primary=True)
        test_capacity.setEnabled(pipes.count() > 0)
        layout.addWidget(test_capacity)
        layout.addWidget(outcome)
        layout.addWidget(_button("Cerrar", dialog.accept))
        dialog.exec()

    def _compare(self, scenario_a, scenario_b, params, show_result, show_error):
        def operation(model, on_step):
            model.compare_scenarios(scenario_a, scenario_b, params, on_step=on_step)
            return model.last_comparison

        def accept(comparison):
            self.app.last_comparison = comparison
            show_result(comparison.result)

        self._run_job(params, 2, "Comparando escenarios…", operation, accept, show_error)

    def _run_job(self, params, runs, title, operation, accept, on_error=None):
        if self._job is not None:
            return
        graph = self.app.graph
        if graph is None:
            raise InputValidationError("Cargue la red de alcantarillado antes de iniciar el cálculo.")
        records = (params.n_steps + 1) * runs * (len(graph) + graph.edge_count())
        if records > MAX_JOB_RECORDS:
            raise InputValidationError(
                f"Este cálculo guardaría {records:,} estados de nodos y tuberías. "
                f"El máximo es {MAX_JOB_RECORDS:,}. Reduzca la duración o aumente el intervalo."
            )

        model = copy(self.app)
        if records < BACKGROUND_RECORDS:
            accept(operation(model, None))
            return

        self._job = SimulationJob(self, lambda on_step: operation(model, on_step),
                                  runs * params.n_steps, accept, on_error)
        self._progress = QProgressDialog(title, "Cancelar", 0, 100, self)
        self._progress.setWindowTitle("Ciudad Bicentenario")
        self._progress.setAutoClose(False)
        self._progress.setAutoReset(False)
        self._progress.setValue(0)
        self._progress.canceled.connect(self._job.cancel)
        self._job.progress.connect(self._progress.setValue)
        self._job.finished.connect(self._finish_job)
        self._update_controls(self.playback.state)
        self._progress.show()
        self._job.start()

    def _finish_job(self):
        job, progress = self._job, self._progress
        self._job = self._progress = None
        progress.hide()
        progress.deleteLater()
        job.deleteLater()
        if self._close_after_job:
            self.close()
            return
        self._update_controls(self.playback.state)
        if job.cancelled:
            self.statusBar().showMessage("Cálculo cancelado.")
        elif job.error is not None:
            if job.on_error is not None:
                job.on_error(job.error)
            else:
                QMessageBox.warning(self, "Error de simulación", job.error)
        else:
            job.accept(job.result)

    def _show_frame(self, step, frame):
        self.frame = frame
        with QSignalBlocker(self.slider):
            self.slider.setValue(step)
        self.clock.setText(f"{frame.time_min:g} min  ·  paso {step} de {self.playback.last_step}")
        self.network.canvas.show_frame(frame)
        self.series.set_frame(frame)
        self._fill_ranking()
        overloads = sum(state.demand_pct > 100 + 1e-9 for state in frame.pipes.values())
        self.summary.setText(
            f"{overloads} de {len(frame.pipes)} tuberías con demanda >100 %\n"
            f"{frame.discharged_m3:.3f} m³ descargados en el intervalo"
        )
        self._show_inspector()
        self._show_node_inspector()

    def _update_controls(self, state):
        loaded = self.app.loaded
        self.viewer_button.setEnabled(loaded)
        idle = self._job is None and state in (PlaybackState.EMPTY, PlaybackState.READY, PlaybackState.FINISHED)
        self.start.setEnabled(loaded and idle)
        self.pause.setEnabled(state is PlaybackState.RUNNING)
        self.resume.setEnabled(state is PlaybackState.PAUSED)
        self.reset.setEnabled(state not in (PlaybackState.EMPTY, PlaybackState.READY))
        self.slider.setEnabled(self.history is not None)
        for control in (self.duration, self.interval, self.scenario):
            control.setEnabled(loaded and idle)
        self.comparison.execute.setEnabled(self._job is None and self.comparison.scenario_a.count() > 1)
        self.comparison.max_flow.setEnabled(loaded)
        self.warnings.setEnabled(self.app.report is not None)
        self._refresh_report()
        self._update_animation()
        messages = {PlaybackState.RUNNING: "Simulación en curso", PlaybackState.PAUSED: "Simulación en pausa",
                    PlaybackState.FINISHED: "Simulación terminada", PlaybackState.READY: "Listo para reproducir"}
        self.statusBar().showMessage(messages.get(state, "Abre el Excel o los CSV del docente"))

    def _refresh_report(self):
        run = self.app.last_run
        self.report_button.setEnabled(run is not None)
        self.pdf_button.setEnabled(run is not None)
        if run is None:
            self.report_summary.setText("Ejecuta un escenario desde Simulación para habilitar la exportación.")
        else:
            self.report_summary.setText(
                f"Escenario {run.scenario.id} · {run.scenario.intensity_mm_h:g} mm/h · "
                f"{run.params.duration_min:g} min · intervalo de {run.params.step_min:g} min"
            )

    def _update_animation(self):
        visible = self.pages.currentWidget() is self.simulation_page
        playing = self.playback.state is PlaybackState.RUNNING
        self.network.canvas.set_flow(self.network.flow.isChecked(), visible and playing)

    def _refresh_selection(self):
        self.series.set_series(self.history, self.app.pipe(self.selected))
        self.series.set_frame(self.frame)
        self._show_routes()
        self._show_inspector()
        self.peak_button.setEnabled(self.selected in self._peak_index)

    def _select(self, pipe_id):
        if self.selected_node is not None:
            self.selected_node = None
            self.network.canvas.select_node(None)
            self._show_node_inspector()
        if pipe_id == self.selected:
            return
        self.selected = pipe_id
        with QSignalBlocker(self.table):
            self.table.clearSelection()
            row = self._table_row(pipe_id)
            if row is not None:
                self.table.selectRow(row)
                self.table.scrollToItem(self.table.item(row, 0))
        self._refresh_selection()
        if pipe_id is not None:
            self.side.setCurrentWidget(self.inspector)

    def _search(self):
        text = self.search.text().strip()
        parts = text.split(maxsplit=1)
        if parts and parts[0].casefold() == "nodo":
            node_id = self.app.find_node(parts[1] if len(parts) > 1 else "")
            self._select_node(node_id, reveal=True)
            return
        pipe_id = self.app.find_pipe(text)
        self._select(pipe_id)
        self.network.canvas.center_selection()

    def _select_node(self, node_id, *, reveal=False):
        self._select(None)
        self.selected_node = node_id
        self.network.set_traversal_origin(node_id)
        self.network.canvas.select_node(node_id, reveal=reveal)
        self._show_node_inspector()
        self.side.setCurrentWidget(self.node_inspector)

    def _start_traversal(self, algorithm: str, origin: str) -> None:
        self._safe(lambda: self.network.show_traversal(self.app.traversal_order(algorithm, origin)))

    def _show_node_inspector(self):
        graph = self.app.graph
        node = graph.get_node(self.selected_node) if graph is not None else None
        values = {}
        if node is not None:
            incoming, outgoing = graph.degree(node.node_id)
            kind = "Sumidero" if node.is_sink else "Fuente" if node.is_source else "Pozo de inspección"
            values = {"id": node.node_id, "kind": kind, "incoming": str(incoming), "outgoing": str(outgoing)}
            state = self.frame.nodes.get(node.node_id) if self.frame is not None else None
            if state is not None:
                values.update(time=f"{self.frame.time_min:g} min", flow=f"{state.inflow:.6f} m³/s",
                              stored=f"{state.stored:.3f} m³")
        for field, widget in self.node_values.items():
            widget.setText(values.get(field, "—"))

    def _select_on_map(self, pipe_id):
        self._select(pipe_id)
        if pipe_id is not None and self.network.canvas.showing_peaks:
            row = self._peak_index.get(pipe_id)
            if row is not None:
                self._seek(row.peak_step)

    def _show_routes(self, _checked=None, *, reveal=False):
        upstream, downstream = set(), set()
        if self.selected is not None and self.network.connections.isChecked():
            upstream, downstream = self.app.pipe_connections(self.selected)
            self.route_note.setText(f"Aguas arriba: {len(upstream)}")
            self.downstream_note.setText(f"Aguas abajo: {len(downstream)}")
        else:
            self.route_note.clear()
            self.downstream_note.clear()
        self.network.select_pipe(self.selected, upstream, downstream, reveal=reveal)

    def _show_inspector(self):
        pipe = self.app.pipe(self.selected)
        if pipe is None:
            for value in self.inspect_values.values():
                value.setText("—")
            return
        state = self.frame.pipes.get(pipe.id) if self.frame is not None else None
        values = {
            "pipe": pipe.id, "connection": f"{pipe.from_node} → {pipe.to_node}",
            "length": f"{pipe.length_m:g} m", "diameter": f"{pipe.diameter_m:g} m",
            "roughness": f"{pipe.roughness_n:g}", "slope": f"{pipe.slope:g} m/m",
            "capacity": f"{pipe.qmax:.6f} m³/s",
        }
        if state is not None:
            values.update(
                time=f"{self.frame.time_min:g} min", requested=f"{state.requested_m3_s:.6f} m³/s",
                transported=f"{state.transported_m3_s:.6f} m³/s", transit=f"{state.in_transit_m3:.3f} m³",
                stored=f"{state.excess:.3f} m³",
                use=f"{state.transported_utilization_pct(pipe.qmax):.2f} %",
                demand=f"{state.demand_pct:.2f} %",
            )
        for field, widget in self.inspect_values.items():
            widget.setText(values.get(field, "—"))

    def _fill_ranking(self):
        rows = []
        if self._peak_timeline is not None and self.frame is not None:
            rows = self._peak_timeline.at(self.frame.step)
        if self.only_overloaded.isChecked():
            rows = [row for row in rows if row.overloaded]
        if rows == self._ranking_rows:
            self._update_ranking_colors()
            return
        previous_rows, self._ranking_rows = self._ranking_rows, rows
        scroll = self.table.verticalScrollBar()
        previous_scroll = scroll.value()
        previous_row = self._table_row(self.selected)
        follow_selection = previous_row is not None and self.table.viewport().rect().intersects(
            self.table.visualItemRect(self.table.item(previous_row, 0))
        )
        warning = QBrush(QColor(p.WARNING))
        with QSignalBlocker(self.table):
            if self.table.rowCount() != len(rows):
                self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                if index < len(previous_rows) and row == previous_rows[index]:
                    continue
                time = self.history.get_at(row.peak_step).time_min
                for col, label in enumerate((row.pipe_id, f"{row.max_utilization_pct:.2f}", f"{time:g}", row.label)):
                    item = self.table.item(index, col)
                    if item is None:
                        item = QTableWidgetItem()
                        if col in (1, 2):
                            item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                        self.table.setItem(index, col, item)
                    if item.text() != label:
                        item.setText(label)
                    item.setForeground(warning if row.overloaded else QBrush())
                if self.table.item(index, 4) is None:
                    self.table.setItem(index, 4, QTableWidgetItem())
            visible_row = self._table_row(self.selected)
            if visible_row is not None:
                self.table.selectRow(visible_row)
            else:
                self.table.clearSelection()
            scroll.setValue(previous_scroll)
            if follow_selection and visible_row is not None:
                self.table.scrollToItem(self.table.item(visible_row, 0))
        self._update_ranking_colors()
        self.peak_button.setEnabled(self.selected in self._peak_index)

    def _update_ranking_colors(self):
        for index, row in enumerate(self._ranking_rows):
            item = self.table.item(index, 4)
            color = self.network.canvas.pipe_color(row.pipe_id)
            if item.data(Qt.ItemDataRole.UserRole) == color:
                continue
            if color not in self._swatches:
                swatch = QPixmap(13, 13)
                swatch.fill(QColor(color))
                icon = QIcon(swatch)
                icon.addPixmap(swatch, QIcon.Mode.Selected)
                self._swatches[color] = icon
            name = next((level.label for level in LEVELS if level.color == color), "Sin sobrecarga en el escenario")
            item.setIcon(self._swatches[color])
            item.setData(Qt.ItemDataRole.UserRole, color)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, name)
            item.setToolTip(f"{name} en el grafo")

    def _table_row(self, pipe_id):
        return next((row for row in range(self.table.rowCount()) if self.table.item(row, 0).text() == pipe_id), None)

    def _table_selected(self):
        index = self.table.selectedIndexes()
        if index:
            self._select(self.table.item(index[0].row(), 0).text())
            self._show_routes(reveal=True)

    def _go_to_peak(self):
        row = self._peak_index.get(self.selected)
        if row is not None:
            self._seek(row.peak_step)
            index = self._table_row(self.selected)
            if index is not None:
                self.table.scrollToItem(self.table.item(index, 0))
            self.network.canvas.center_selection()

    def _seek_time(self, time):
        if self.app.last_run is not None:
            self._seek(round(time / self.app.last_run.params.step_min))

    def _seek(self, step):
        if self.history is not None:
            if self.playback.state is PlaybackState.RUNNING:
                self.playback.pause()
            self.playback.seek(min(max(step, 0), self.playback.last_step))

    def _export(self):
        folder = QFileDialog.getExistingDirectory(self, "Guardar reporte")
        if folder:
            destination, files = self.app.export_report(folder)
            message = f"{len(files)} archivos guardados en {destination}"
            self.report_destination.setText(message)
            self.statusBar().showMessage(message)

    def _export_pdf(self):
        run = self.app.last_run
        if run is None or self.frame is None:
            return
        filename, _ = QFileDialog.getSaveFileName(
            self, "Guardar informe PDF", "informe_bicentenario.pdf", "PDF (*.pdf)",
        )
        if not filename:
            return
        path = Path(filename)
        if path.suffix.lower() != ".pdf":
            path = path.with_name(f"{path.name}.pdf")
            if path.exists() and QMessageBox.question(
                self, "Confirmar reemplazo", f"Ya existe «{path.name}». ¿Quieres reemplazarlo?",
            ) != QMessageBox.StandardButton.Yes:
                return
        save_pdf(path, run=run, graph=self.app.graph, peaks=self._peaks, canvas=self.network.canvas,
                 frame=self.frame, selected_pipe=self.selected)
        message = f"PDF guardado en {path}"
        self.report_destination.setText(message)
        self.statusBar().showMessage(message)

    def closeEvent(self, event):
        if self._job is not None:
            self._close_after_job = True
            self._job.cancel()
            event.ignore()
            return
        self.playback.dispose()
        if self._viewer_process.state() != QProcess.ProcessState.NotRunning:
            self._viewer_process.terminate()
            if not self._viewer_process.waitForFinished(350):
                self._viewer_process.kill()
                self._viewer_process.waitForFinished(350)
        self.network.canvas.camera.stop()
        self.network.canvas.timer.stop()
        super().closeEvent(event)


def configure_application(application: QApplication) -> None:
    application.setStyle(DesktopStyle())
    application.setFont(QFont(p.FONT_FAMILY, 10))
    theme = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, p.SAND), (QPalette.ColorRole.WindowText, p.INK),
        (QPalette.ColorRole.Text, p.INK), (QPalette.ColorRole.Base, p.PANEL),
        (QPalette.ColorRole.AlternateBase, p.ALTERNATE_ROW), (QPalette.ColorRole.Button, p.SHEET),
        (QPalette.ColorRole.ButtonText, p.INK), (QPalette.ColorRole.PlaceholderText, p.MUTED),
        (QPalette.ColorRole.Accent, p.ELECTRIC_BLUE),
        (QPalette.ColorRole.Highlight, p.ACCENT_INK), (QPalette.ColorRole.HighlightedText, p.WHITE),
        (QPalette.ColorRole.ToolTipBase, p.SHEET), (QPalette.ColorRole.ToolTipText, p.INK),
        (QPalette.ColorRole.Link, p.UPSTREAM),
    ):
        theme.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
        theme.setColor(QPalette.ColorGroup.Disabled, role, QColor(p.DISABLED_FG))
    application.setPalette(theme)
    pg.setConfigOptions(antialias=True)


def run(default_data: Path) -> int:
    application = QApplication(sys.argv[:1])
    configure_application(application)
    window = SewerWindow(default_data)
    window.show()
    return application.exec()
