"""Ventana de escritorio Qt del simulador de Ciudad Bicentenario."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMessageBox, QPushButton,
    QSlider, QSplitter, QStatusBar, QTabWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

import pyqtgraph as pg

from bicentenario.controller.app_controller import AppController
from bicentenario.controller.simulation_controller import PlaybackController, PlaybackState
from bicentenario.errors import BicentenarioError, InputValidationError
from bicentenario.io.records import Severity
from bicentenario.io.validators import validate_simulation_params
from bicentenario.model.algorithms.critical_pipes import critical_pipes
from bicentenario.qt_view.network import NetworkPanel
from bicentenario.qt_view.plots import ComparisonDialog, FlowPlot
from bicentenario.view import palette as p
from bicentenario.view.color_scale import LEVELS, NO_DATA_COLOR


_STYLE = f"""
QMainWindow, QWidget#workspace, QDialog {{ background: {p.WORKSPACE}; color: {p.INK}; }}
QWidget#header {{ background: {p.HEADER}; }}
QWidget#header QLabel {{ color: {p.HEADER_MUTED}; }}
QWidget#header QLabel[role="title"] {{ color: white; font-size: 24px; font-weight: 700; }}
QFrame[card="true"] {{ background: white; border: 1px solid {p.BORDER}; border-radius: 8px; }}
QLabel[role="section"] {{ color: {p.INK}; font-size: 14px; font-weight: 700; }}
QLabel[role="detail"] {{ color: {p.MUTED}; }}
QLabel[role="time"] {{ color: {p.PRIMARY}; font-size: 16px; font-weight: 700; }}
QPushButton {{ background: {p.SHEET}; border: 1px solid {p.BORDER}; border-radius: 5px;
               padding: 5px 10px; color: {p.INK}; }}
QPushButton:hover {{ background: {p.HOVER}; border-color: {p.SAPPHIRE}; }}
QPushButton[primary="true"] {{ color: white; background: {p.PRIMARY}; border-color: {p.PRIMARY}; }}
QPushButton[primary="true"]:hover {{ background: {p.HOVER_DARK}; }}
QPushButton:disabled {{ background: {p.DISABLED_BG}; color: {p.DISABLED_FG}; border-color: {p.BORDER}; }}
QLineEdit, QComboBox {{ background: white; border: 1px solid {p.BORDER}; border-radius: 5px; padding: 5px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {p.SAPPHIRE}; }}
QTableWidget {{ background: white; alternate-background-color: {p.ALTER_ROW};
                border: 1px solid {p.GRID_MAJOR}; selection-background-color: {p.SAPPHIRE}; }}
QHeaderView::section {{ background: {p.SHEET}; border: 0; padding: 7px; font-weight: 600; }}
QTabWidget::pane {{ background: white; border: 1px solid {p.BORDER}; border-radius: 5px; }}
QTabBar::tab {{ padding: 7px 13px; color: {p.MUTED}; background: {p.WORKSPACE}; }}
QTabBar::tab:selected {{ color: {p.PRIMARY}; background: white; font-weight: 700; }}
QStatusBar {{ color: {p.MUTED}; }}
"""


def _button(label, action, *, primary=False):
    button = QPushButton(label)
    button.setProperty("primary", primary)
    button.clicked.connect(action)
    return button


def _card():
    card = QFrame()
    card.setProperty("card", True)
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
        self.setMinimumSize(980, 620)
        self.resize(1340, 800)
        self.setStyleSheet(_STYLE)
        self.app = AppController()
        self.playback = PlaybackController(QtScheduler(self), self._show_frame, self._update_controls)
        self.history = self.frame = self.selected = None
        self._peaks = []
        self._peak_index = {}
        self._comparison = None
        self._build()
        self._update_controls(PlaybackState.EMPTY)
        if default_data and default_data.is_file():
            self.load_data(default_data)

    def _build(self):
        workspace = QWidget(objectName="workspace")
        self.setCentralWidget(workspace)
        outer = QVBoxLayout(workspace)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        header = QWidget(objectName="header")
        heading = QHBoxLayout(header)
        heading.setContentsMargins(18, 10, 18, 10)
        words = QVBoxLayout()
        words.setSpacing(1)
        title = QLabel("Ciudad Bicentenario")
        title.setProperty("role", "title")
        words.addWidget(title)
        words.addWidget(QLabel("Red de alcantarillado · Cartagena"))
        heading.addLayout(words)
        heading.addStretch()
        self.network_stats = QLabel("Sin datos cargados")
        heading.addWidget(self.network_stats)
        outer.addWidget(header)

        work = QVBoxLayout()
        work.setContentsMargins(10, 8, 10, 8)
        toolbar = QHBoxLayout()
        toolbar.addWidget(_button("Abrir Excel…", self._open_excel))
        toolbar.addWidget(_button("Abrir CSV…", self._open_csv))
        self.warnings = _button("Avisos de datos", self._show_warnings)
        self.compare_button = _button("Comparar escenarios…", lambda: self._safe(self._open_compare))
        self.report_button = _button("Exportar reporte…", lambda: self._safe(self._export))
        for button in (self.warnings, self.compare_button, self.report_button):
            toolbar.addWidget(button)
        toolbar.addStretch()
        self.search = QLineEdit(placeholderText="Tubería, ej. P25")
        self.search.setMaximumWidth(168)
        self.search.returnPressed.connect(lambda: self._safe(self._search))
        self.search_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.search_shortcut.activated.connect(self.search.setFocus)
        toolbar.addWidget(self.search)
        toolbar.addWidget(_button("Buscar", lambda: self._safe(self._search), primary=True))
        work.addLayout(toolbar)

        body = QSplitter(Qt.Orientation.Horizontal)
        study = QSplitter(Qt.Orientation.Vertical)
        self.network = NetworkPanel()
        self.network.canvas.pipe_selected.connect(self._select)
        self.network.connections.toggled.connect(self._show_routes)
        self.network.flow.toggled.connect(self._update_animation)
        network_area = QWidget()
        network_layout = QVBoxLayout(network_area)
        network_layout.setContentsMargins(0, 0, 0, 0)
        network_layout.addWidget(self.network, 1)
        network_layout.addWidget(self._playback_bar())
        study.addWidget(network_area)

        results = QSplitter(Qt.Orientation.Horizontal)
        self.series = FlowPlot()
        self.series.time_requested.connect(self._seek_time)
        results.addWidget(self.series)
        ranking, rank_layout = _card()
        rank_head = QHBoxLayout()
        rank_title = QLabel("Picos de utilización")
        rank_title.setProperty("role", "section")
        rank_head.addWidget(rank_title, 1)
        self.only_overloaded = QCheckBox("Solo sobrecargas")
        self.only_overloaded.toggled.connect(self._fill_ranking)
        rank_head.addWidget(self.only_overloaded)
        self.peak_button = _button("Ir al pico", self._go_to_peak)
        rank_head.addWidget(self.peak_button)
        rank_layout.addLayout(rank_head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Tubería", "Máx. (%)", "Min. pico", "Estado"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._table_selected)
        self.table.cellDoubleClicked.connect(self._go_to_peak)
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
            ("use", "Utilización"),
        ):
            value = QLabel("—")
            self.inspect_values[field] = value
            details.addRow(label, value)
        inspector_layout.addLayout(details)
        self.route_note = QLabel()
        self.route_note.setWordWrap(True)
        inspector_layout.addWidget(self.route_note)
        inspector_layout.addStretch()
        side.addTab(self.inspector, "Tubería")
        side.setMinimumWidth(285)
        self.side = side
        body.addWidget(side)
        body.setStretchFactor(0, 5)
        body.setStretchFactor(1, 1)
        body.setSizes([990, 320])
        work.addWidget(body)
        outer.addLayout(work, 1)
        self.setStatusBar(QStatusBar())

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
        self.start = _button("Iniciar", lambda: self._safe(self._start), primary=True)
        layout.addWidget(self.start)
        return box

    def _playback_bar(self):
        timeline = QFrame()
        timeline.setProperty("card", True)
        row = QHBoxLayout(timeline)
        row.setContentsMargins(9, 5, 9, 5)
        self.pause = _button("Pausar", self.playback.pause)
        self.resume = _button("Reanudar", self.playback.resume)
        self.reset = _button("Reiniciar", self.playback.reset)
        for button in (self.pause, self.resume, self.reset):
            row.addWidget(button)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.setToolTip("Seleccionar un instante de la simulación")
        self.slider.valueChanged.connect(self._seek)
        row.addWidget(self.slider, 1)
        self.clock = QLabel("0 min")
        self.clock.setProperty("role", "time")
        self.clock.setMinimumWidth(186)
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        row.addWidget(self.clock)
        return timeline

    def _legend(self):
        legend = QWidget()
        grid = QGridLayout(legend)
        grid.setContentsMargins(2, 4, 2, 0)
        grid.addWidget(QLabel("Demanda vs. capacidad"), 0, 0, 1, 3)
        levels = [(level.color, level.range_text, level.description) for level in LEVELS]
        levels.append((NO_DATA_COLOR, "—", "Sin simulación"))
        for index, (color, bounds, label) in enumerate(levels, start=1):
            chip = QFrame()
            chip.setFixedSize(12, 12)
            chip.setStyleSheet(f"background: {color}; border-radius: 3px")
            grid.addWidget(chip, index, 0)
            grid.addWidget(QLabel(bounds), index, 1)
            grid.addWidget(QLabel(label), index, 2)
        grid.setColumnStretch(2, 1)
        return legend

    def _safe(self, action):
        try:
            action()
        except BicentenarioError as exc:
            QMessageBox.warning(self, "Ciudad Bicentenario", str(exc))

    def _open_excel(self):
        path, _ = QFileDialog.getOpenFileName(self, "Abrir Excel", "", "Excel (*.xlsx *.xlsm)")
        if path:
            self._safe(lambda: self.load_data(path))

    def _open_csv(self):
        folder = QFileDialog.getExistingDirectory(self, "Carpeta de CSV")
        if folder:
            self._safe(lambda: self.load_data(folder))

    def load_data(self, path):
        if self._comparison is not None:
            self._comparison.close()
        self.playback.clear()
        self.history = self.frame = self.selected = None
        self._peaks.clear()
        self._peak_index.clear()
        self.scenario.clear()
        self.network.canvas.set_network({}, [], (), ())
        self.network_stats.setText("Sin datos cargados")
        self.summary.setText("Ejecuta un escenario para ver los resultados.")
        self.clock.setText("0 min")
        self.slider.setRange(0, 0)
        self._fill_ranking()
        self._refresh_selection()
        try:
            report = self.app.load(path)
        finally:
            self._update_controls(PlaybackState.EMPTY)
        if report.has_errors:
            self._show_warnings()
            return
        dataset = self.app.dataset
        self.network.canvas.set_network(self.app.layout, dataset.pipes, dataset.sources, dataset.sinks, self.app.paths)
        self.network_stats.setText(f"{len(dataset.node_ids())} nodos   ·   {len(dataset.pipes)} tuberías")
        for scenario_id, label in self.app.scenario_choices():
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
        self.history = self.app.run_simulation(scenario, params)
        self._peaks = critical_pipes(self.history)
        self._peak_index = {row.pipe_id: row for row in self._peaks}
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, len(self.history) - 1)
        self.series.set_series(self.history, self.app.pipe(self.selected))
        self._fill_ranking()
        self.playback.load(self.history)
        self.playback.start()

    def _show_frame(self, step, frame):
        self.frame = frame
        with QSignalBlocker(self.slider):
            self.slider.setValue(step)
        self.clock.setText(f"{frame.time_min:g} min  ·  paso {step} de {self.playback.last_step}")
        self.network.canvas.show_frame(frame)
        self.series.set_time(frame.time_min)
        overloads = sum(state.utilization_pct > 100 + 1e-9 for state in frame.pipes.values())
        self.summary.setText(
            f"{overloads} de {len(frame.pipes)} tuberías sobre el 100 %\n"
            f"{frame.discharged_m3:.3f} m³ descargados en el intervalo"
        )
        self._show_inspector()

    def _update_controls(self, state):
        loaded = self.app.loaded
        idle = state in (PlaybackState.EMPTY, PlaybackState.READY, PlaybackState.FINISHED)
        self.start.setEnabled(loaded and idle)
        self.pause.setEnabled(state is PlaybackState.RUNNING)
        self.resume.setEnabled(state is PlaybackState.PAUSED)
        self.reset.setEnabled(state not in (PlaybackState.EMPTY, PlaybackState.READY))
        self.slider.setEnabled(self.history is not None)
        for control in (self.duration, self.interval, self.scenario):
            control.setEnabled(loaded and idle)
        self.compare_button.setEnabled(loaded)
        self.warnings.setEnabled(self.app.report is not None)
        self.report_button.setEnabled(self.app.last_run is not None)
        self._update_animation()
        messages = {PlaybackState.RUNNING: "Simulación en curso", PlaybackState.PAUSED: "Simulación en pausa",
                    PlaybackState.FINISHED: "Simulación terminada", PlaybackState.READY: "Listo para reproducir"}
        self.statusBar().showMessage(messages.get(state, "Abre el Excel o los CSV del docente"))

    def _update_animation(self):
        self.network.canvas.set_flow(self.network.flow.isChecked(), self.playback.state is PlaybackState.RUNNING)

    def _refresh_selection(self):
        self.series.set_series(self.history, self.app.pipe(self.selected))
        if self.frame is not None:
            self.series.set_time(self.frame.time_min)
        self._show_routes()
        self._show_inspector()
        self.peak_button.setEnabled(self.selected in self._peak_index)

    def _select(self, pipe_id):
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
        pipe_id = self.app.find_pipe(self.search.text())
        self._select(pipe_id)
        self._show_routes(reveal=True)

    def _show_routes(self, _checked=None, *, reveal=False):
        upstream, downstream = set(), set()
        if self.selected is not None and self.network.connections.isChecked():
            upstream, downstream = self.app.pipe_connections(self.selected)
            self.route_note.setText(
                f'<span style="color:{p.UPSTREAM}">Aguas arriba: {len(upstream)}</span>'
                f' · <span style="color:{p.DOWNSTREAM}">Aguas abajo: {len(downstream)}</span>'
            )
        else:
            self.route_note.clear()
        self.network.canvas.select_pipe(self.selected, upstream, downstream, reveal=reveal)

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
                stored=f"{state.excess:.3f} m³", use=f"{state.utilization_pct:.2f} %",
            )
        for field, widget in self.inspect_values.items():
            widget.setText(values.get(field, "—"))

    def _fill_ranking(self):
        rows = [row for row in self._peaks if row.overloaded or not self.only_overloaded.isChecked()]
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(rows))
            for index, row in enumerate(rows):
                time = self.history.get_at(row.peak_step).time_min
                for col, label in enumerate((row.pipe_id, f"{row.max_utilization_pct:.2f}", f"{time:g}", row.label)):
                    item = QTableWidgetItem(label)
                    if col in (1, 2):
                        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    if row.overloaded:
                        item.setForeground(QColor(p.WARNING))
                    self.table.setItem(index, col, item)
            self.table.clearSelection()
            visible_row = self._table_row(self.selected)
            if visible_row is not None:
                self.table.selectRow(visible_row)
        self.peak_button.setEnabled(self.selected in self._peak_index)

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
            self._show_routes(reveal=True)
            self._seek(row.peak_step)

    def _seek_time(self, time):
        if self.app.last_run is not None:
            self._seek(round(time / self.app.last_run.params.step_min))

    def _seek(self, step):
        if self.history is not None:
            if self.playback.state is PlaybackState.RUNNING:
                self.playback.pause()
            self.playback.seek(min(max(step, 0), self.playback.last_step))

    def _open_compare(self):
        if self._comparison is not None and self._comparison.isVisible():
            self._comparison.raise_()
            return
        self._comparison = ComparisonDialog(self, self.app.scenario_choices(), self._params(), self.app.compare_scenarios)
        self._comparison.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._comparison.finished.connect(self._comparison_closed)
        self._comparison.show()

    def _comparison_closed(self):
        self._comparison = None

    def _export(self):
        folder = QFileDialog.getExistingDirectory(self, "Guardar reporte")
        if folder:
            destination, files = self.app.export_report(folder)
            self.statusBar().showMessage(f"{len(files)} archivos guardados en {destination}")

    def closeEvent(self, event):
        self.playback.dispose()
        self.network.canvas.timer.stop()
        super().closeEvent(event)


def configure_application(application: QApplication) -> None:
    application.setStyle("Fusion")
    application.setFont(QFont(p.FONT_FAMILY, 10))
    theme = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, p.WORKSPACE), (QPalette.ColorRole.WindowText, p.INK),
        (QPalette.ColorRole.Text, p.INK), (QPalette.ColorRole.Base, p.WHITE),
        (QPalette.ColorRole.AlternateBase, p.ALTER_ROW), (QPalette.ColorRole.Button, p.SHEET),
        (QPalette.ColorRole.ButtonText, p.INK), (QPalette.ColorRole.PlaceholderText, p.MUTED),
        (QPalette.ColorRole.Highlight, p.SAPPHIRE), (QPalette.ColorRole.HighlightedText, p.WHITE),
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
