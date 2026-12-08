"""Gráficas Qt que consultan directamente los estados del simulador."""

from __future__ import annotations

from bisect import bisect_right

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
import numpy as np
import pyqtgraph as pg

from bicentenario.errors import BicentenarioError
from bicentenario.qt_view import palette
from bicentenario.qt_view.chrome import Surface, action, heading, label_style
from bicentenario.view.color_scale import classify

_METRICS = (
    ("Descargado", "discharged_m3"), ("Retenido en pozos", "stored_m3"),
    ("En tránsito", "in_transit_m3"), ("Lluvia acumulada", "rainfall_m3"),
    ("Demanda máxima por tubería", "peak"),
)


def plot_widget(*, bottom="", left="", axis_items=None):
    widget = pg.PlotWidget(background=palette.SHEET, axisItems=axis_items or {})
    widget.showGrid(x=True, y=True, alpha=0.16)
    widget.getPlotItem().hideButtons()
    widget.setMenuEnabled(False)
    for name, text in (("bottom", bottom), ("left", left)):
        axis = widget.getAxis(name)
        axis.setTextPen(palette.INK)
        axis.setPen(palette.BORDER)
        axis.enableAutoSIPrefix(False)
        if text:
            widget.setLabel(name, text, color=palette.MUTED)
    return widget


class FlowPlot(Surface):
    time_requested = Signal(float)

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.title = heading("Caudal por tubería")
        bar.addWidget(self.title, 1)
        self.instant = label_style(QLabel(), color=palette.ACCENT_INK, bold=True)
        bar.addWidget(self.instant)
        self.demand = QCheckBox("Demanda")
        self.demand.setChecked(True)
        self.demand.setToolTip("Mostrar la curva de caudal solicitado")
        bar.addWidget(self.demand)
        box.addLayout(bar)
        self.plot = plot_widget(bottom="Tiempo (min)", left="m³/s")
        self.plot.addLegend(offset=(8, 8), labelTextColor=palette.INK)
        self.requested = self.plot.plot(pen=pg.mkPen(palette.ELECTRIC_BLUE, width=2), name="Solicitado")
        self.transported = self.plot.plot(pen=pg.mkPen(palette.PLOT_TRANSPORT, width=2), name="Transportado")
        self.capacity = pg.InfiniteLine(
            angle=0, pen=pg.mkPen(palette.PLOT_CAPACITY, width=1.8, style=Qt.PenStyle.DashLine),
        )
        self.plot.addItem(self.capacity)
        self.plot.plot(pen=self.capacity.pen, name="Capacidad")
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(palette.MUTED, style=Qt.PenStyle.DotLine))
        self.plot.addItem(self.cursor, ignoreBounds=True)
        self.requested_point = self._marker(palette.ELECTRIC_BLUE)
        self.transported_point = self._marker(palette.PLOT_TRANSPORT)
        self.plot.scene().sigMouseClicked.connect(self._choose_time)
        self.plot.setToolTip("Haz clic en un instante para consultarlo en toda la simulación.")
        self.demand.toggled.connect(self._show_demand)
        box.addWidget(self.plot, 1)
        readings = QHBoxLayout()
        self.readings = {}
        self.percentages = {}
        for field, caption, color in (
            ("requested", "Solicitado", palette.ACCENT_INK),
            ("transported", "Transportado", palette.PLOT_TRANSPORT),
            ("capacity", "Capacidad", palette.PLOT_CAPACITY),
        ):
            measure = QVBoxLayout()
            measure.setSpacing(0)
            measure.addWidget(label_style(QLabel(caption), color=color, size=9))
            value = heading("—", 10)
            self.readings[field] = value
            measure.addWidget(value)
            if field != "capacity":
                percent = label_style(QLabel("—"), color=color, size=9)
                percent.setToolTip(f"{caption} como porcentaje de la capacidad de la tubería")
                self.percentages[field] = percent
                measure.addWidget(percent)
            measure.addStretch()
            readings.addLayout(measure, 1)
        box.addLayout(readings)
        self.clear()

    def _marker(self, color):
        point = pg.ScatterPlotItem(size=9, pen=pg.mkPen(palette.SHEET, width=1.5), brush=color)
        point.setZValue(10)
        self.plot.addItem(point, ignoreBounds=True)
        return point

    def clear(self):
        self._pipe = None
        self._times = self._requested = self._transported = ()
        self._drawn_points = 0
        self.title.setText("Caudal por tubería")
        self.requested.setData([], [])
        self.transported.setData([], [])
        self.capacity.hide()
        self.set_frame(None)

    def set_series(self, history, pipe):
        if history is None or pipe is None:
            self.clear()
            return
        self._pipe = pipe
        self.title.setText(f"Caudal en {pipe.id}")
        times, requested, transported = [], [], []
        for frame in history:
            state = frame.pipes[pipe.id]
            times.append(frame.time_min)
            requested.append(state.requested_m3_s)
            transported.append(state.transported_m3_s)
        self._times, self._requested, self._transported = map(np.asarray, (times, requested, transported))
        self._drawn_points = 0
        self.plot.setXRange(times[0], times[-1], padding=0.04)
        self.capacity.setValue(pipe.qmax)
        self.capacity.show()
        self._show_demand(self.demand.isChecked())

    def set_frame(self, frame):
        if frame is None or self._pipe is None:
            self.instant.clear()
            self.cursor.hide()
            self.requested_point.setData([], [])
            self.transported_point.setData([], [])
            for label in self.readings.values():
                label.setText("—")
            for label in self.percentages.values():
                label.setText("—")
            return
        time_min = frame.time_min
        state = frame.pipes[self._pipe.id]
        end = bisect_right(self._times, time_min)
        if end != self._drawn_points:
            self.requested.setData(self._times[:end], self._requested[:end])
            self.transported.setData(self._times[:end], self._transported[:end])
            self._drawn_points = end
        self.instant.setText(f"{time_min:g} min")
        self.cursor.setValue(time_min)
        self.cursor.show()
        self.requested_point.setData([time_min], [state.requested_m3_s])
        self.transported_point.setData([time_min], [state.transported_m3_s])
        for field, value in (
            ("requested", state.requested_m3_s),
            ("transported", state.transported_m3_s),
            ("capacity", self._pipe.qmax),
        ):
            self.readings[field].setText(f"{value:.6f} m³/s")
        self.percentages["requested"].setText(f"{state.demand_pct:.2f} %")
        self.percentages["transported"].setText(f"{state.transported_utilization_pct(self._pipe.qmax):.2f} %")

    def _show_demand(self, enabled):
        self.requested.setVisible(enabled)
        self.requested_point.setVisible(enabled)
        self.plot.enableAutoRange(x=False, y=True)

    def _choose_time(self, event):
        if self.cursor.isVisible() and event.button() == Qt.MouseButton.LeftButton:
            if self.plot.getViewBox().sceneBoundingRect().contains(event.scenePos()):
                self.time_requested.emit(self.plot.getViewBox().mapSceneToView(event.scenePos()).x())


class ComparisonPanel(Surface):
    def __init__(self, compare, read_params, show_max_flow):
        super().__init__()
        self._compare = compare
        self._read_params = read_params
        self._result = None
        self.last_error = None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        self.scenario_a = QComboBox()
        self.scenario_b = QComboBox()
        row.addWidget(QLabel("Escenario A"))
        row.addWidget(self.scenario_a, 1)
        row.addWidget(QLabel("Escenario B"))
        row.addWidget(self.scenario_b, 1)
        self.execute = action("Comparar", self.compare, primary=True, icon="chart-bar")
        row.addWidget(self.execute)
        self.max_flow = action("Flujo máximo…", show_max_flow)
        self.max_flow.setEnabled(False)
        row.addWidget(self.max_flow)
        layout.addLayout(row)
        self.summary = label_style(QLabel(), color=palette.MUTED)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        metrics = QHBoxLayout()
        self.metric_selector = QComboBox()
        for name, field in _METRICS:
            self.metric_selector.addItem(name, field)
        self.metric_selector.setEnabled(False)
        self.metric_selector.currentIndexChanged.connect(self._render_bars)
        metrics.addWidget(self.metric_selector)
        self.metric_detail = heading("", 11, palette.ACCENT_INK)
        metrics.addWidget(self.metric_detail, 1)
        layout.addLayout(metrics)
        axis = pg.AxisItem(orientation="bottom")
        axis.setTicks([[(1, "Escenario A"), (2, "Escenario B")]])
        self.plot = plot_widget(left="m³", axis_items={"bottom": axis})
        self.plot.getAxis("left").setWidth(78)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setXRange(0.4, 2.6)
        layout.addWidget(self.plot, 2)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Tubería", "Demanda máx. A (%)", "Demanda máx. B (%)", "Cambio (pp)"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.itemSelectionChanged.connect(self._update_selected_metric)
        layout.addWidget(self.table, 3)
        self.set_scenarios([])

    def set_scenarios(self, choices):
        for selector in (self.scenario_a, self.scenario_b):
            selector.clear()
            for scenario_id, text in choices:
                selector.addItem(text, scenario_id)
        self.scenario_a.setCurrentIndex(min(1, len(choices) - 1))
        self.scenario_b.setCurrentIndex(len(choices) - 1)
        self.execute.setEnabled(len(choices) > 1)
        self.summary.setText(
            "Selecciona dos escenarios y pulsa Comparar." if len(choices) > 1
            else "Carga un archivo con al menos dos escenarios para comparar."
        )
        self.last_error = self._result = None
        self._reset_metrics()

    def _reset_metrics(self):
        with QSignalBlocker(self.table):
            self.table.setRowCount(0)
        self.metric_selector.setEnabled(False)
        self._render_bars()

    def compare(self):
        try:
            params = self._read_params()
            self._compare(self.scenario_a.currentData(), self.scenario_b.currentData(), params,
                          lambda result: self.show_result(params, result), self.show_error)
        except BicentenarioError as exc:
            self.show_error(str(exc))

    def show_error(self, message):
        self.last_error = message
        self._result = None
        self.summary.setText(message)
        self._reset_metrics()

    def show_result(self, params, result):
        self.last_error = None
        self._result = result
        self.summary.setText(
            f"{params.duration_min:g} min de simulación · intervalo de {params.step_min:g} min\n{result.summary()}"
        )
        self.metric_selector.setEnabled(True)
        previous = self.table.item(self.table.currentRow(), 0)
        previous_pipe_id = previous.text() if previous is not None else None
        selected_row = 0
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(result.per_pipe))
            for row, (pipe_id, a, b, delta) in enumerate(result.to_rows()):
                if pipe_id == previous_pipe_id:
                    selected_row = row
                for col, value in enumerate((pipe_id, f"{a:.2f}", f"{b:.2f}", f"{delta:+.2f}")):
                    cell = QTableWidgetItem(value)
                    if col:
                        cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                    if col == 2:
                        tint = QColor(classify(b).color)
                        tint.setAlpha(54)
                        cell.setBackground(tint)
                    self.table.setItem(row, col, cell)
            if result.per_pipe:
                self.table.selectRow(selected_row)
        self._render_bars()

    def _update_selected_metric(self):
        if self.metric_selector.currentData() == "peak":
            self._render_bars()

    def _render_bars(self):
        self.plot.clear()
        self.metric_detail.clear()
        field = self.metric_selector.currentData()
        peak = field == "peak"
        unit = "%" if peak else "m³"
        self.plot.setLabel("left", "% de capacidad" if peak else unit, color=palette.MUTED)
        result = self._result
        if result is None:
            return
        if peak:
            selected = self.table.selectedIndexes()
            if not selected:
                self.metric_detail.setText("Selecciona una tubería en la tabla")
                return
            row = result.per_pipe[selected[0].row()]
            values = (row.a_pct, row.b_pct)
            self.metric_detail.setText(f"{row.pipe_id} · B − A {row.delta_pct:+,.2f} pp")
        else:
            if result.volumes_a is None or result.volumes_b is None:
                self.metric_detail.setText("Volumen no disponible para esta comparación")
                return
            values = (getattr(result.volumes_a, field), getattr(result.volumes_b, field))
            self.metric_detail.setText(f"B − A {values[1] - values[0]:+,.2f} m³")
        for x, value, color in zip((1, 2), values, (palette.ELECTRIC_BLUE, palette.CHARCOAL)):
            self.plot.addItem(pg.BarGraphItem(x=[x], height=[value], width=0.46, brush=color, pen=None))
            annotation = pg.TextItem(f"{value:,.2f} {unit}", color=palette.INK, anchor=(0.5, 1.1))
            annotation.setPos(x, value)
            self.plot.addItem(annotation, ignoreBounds=True)
        self.plot.setYRange(0, max(1, max(values) * 1.3), padding=0)
