"""Gráficas Qt que consultan directamente los estados del simulador."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QHBoxLayout, QHeaderView, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout,
)
import pyqtgraph as pg

from bicentenario.errors import BicentenarioError
from bicentenario.qt_view.chrome import Surface, action, heading, label_style
from bicentenario.view import palette
from bicentenario.view.color_scale import classify

_METRICS = (
    ("Descargado", "discharged_m3"), ("Retenido en pozos", "stored_m3"),
    ("En tránsito", "in_transit_m3"), ("Lluvia acumulada", "rainfall_m3"),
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
        self.demand = QCheckBox("Demanda")
        self.demand.setChecked(True)
        bar.addWidget(self.demand)
        box.addLayout(bar)
        self.plot = plot_widget(bottom="Tiempo (min)", left="m³/s")
        self.plot.addLegend(offset=(8, 8), labelTextColor=palette.INK)
        self.requested = self.plot.plot(pen=pg.mkPen(palette.UPSTREAM, width=2), name="Solicitado")
        self.transported = self.plot.plot(pen=pg.mkPen(palette.PLOT_TRANSPORT, width=2), name="Transportado")
        self.capacity = pg.InfiniteLine(
            angle=0, pen=pg.mkPen(palette.PLOT_CAPACITY, width=1.8, style=Qt.PenStyle.DashLine),
        )
        self.plot.addItem(self.capacity)
        self.plot.plot(pen=self.capacity.pen, name="Capacidad")
        self.cursor = pg.InfiniteLine(angle=90, pen=pg.mkPen(palette.MUTED, style=Qt.PenStyle.DotLine))
        self.plot.addItem(self.cursor, ignoreBounds=True)
        self.plot.scene().sigMouseClicked.connect(self._choose_time)
        self.demand.toggled.connect(self._show_demand)
        box.addWidget(self.plot, 1)
        self.clear()

    def clear(self):
        self.title.setText("Caudal por tubería")
        self.requested.setData([], [])
        self.transported.setData([], [])
        self.capacity.hide()
        self.cursor.hide()

    def set_series(self, history, pipe):
        if history is None or pipe is None:
            self.clear()
            return
        self.title.setText(f"Caudal en {pipe.id} · {pipe.from_node} → {pipe.to_node}")
        times, requested, transported = [], [], []
        for frame in history:
            state = frame.pipes[pipe.id]
            times.append(frame.time_min)
            requested.append(state.requested_m3_s)
            transported.append(state.transported_m3_s)
        self.requested.setData(times, requested)
        self.transported.setData(times, transported)
        self.capacity.setValue(pipe.qmax)
        self.capacity.show()
        self.cursor.show()
        self._show_demand(self.demand.isChecked())

    def set_time(self, time_min: float):
        self.cursor.setValue(time_min)

    def _show_demand(self, enabled):
        self.requested.setVisible(enabled)
        self.plot.enableAutoRange()

    def _choose_time(self, event):
        if self.cursor.isVisible() and event.button() == Qt.MouseButton.LeftButton:
            if self.plot.getViewBox().sceneBoundingRect().contains(event.scenePos()):
                self.time_requested.emit(self.plot.getViewBox().mapSceneToView(event.scenePos()).x())


class ComparisonPanel(Surface):
    def __init__(self, compare, read_params):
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
        self.execute = action("Comparar", self.compare, primary=True)
        row.addWidget(self.execute)
        layout.addLayout(row)
        self.summary = label_style(QLabel(), color=palette.MUTED)
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.volume_selector = QComboBox()
        for name, field in _METRICS:
            self.volume_selector.addItem(name, field)
        self.volume_selector.setEnabled(False)
        self.volume_selector.currentIndexChanged.connect(self._render_bars)
        layout.addWidget(self.volume_selector)
        axis = pg.AxisItem(orientation="bottom")
        axis.setTicks([[(1, "Escenario A"), (2, "Escenario B")]])
        self.plot = plot_widget(left="m³", axis_items={"bottom": axis})
        self.plot.getAxis("left").setWidth(78)
        self.plot.setMouseEnabled(x=False, y=False)
        self.plot.setXRange(0.4, 2.6)
        layout.addWidget(self.plot, 2)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Tubería", "Máximo A (%)", "Máximo B (%)", "Cambio (pp)"])
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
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
        self.metric_reset()

    def metric_reset(self):
        self.table.setRowCount(0)
        self.volume_selector.setEnabled(False)
        self._render_bars()

    def compare(self):
        try:
            params = self._read_params()
            result = self._compare(self.scenario_a.currentData(), self.scenario_b.currentData(), params)
        except BicentenarioError as exc:
            self.last_error = str(exc)
            self._result = None
            self.summary.setText(self.last_error)
            self.metric_reset()
            return
        self.last_error = None
        self._result = result
        self.summary.setText(
            f"{params.duration_min:g} min de simulación · intervalo de {params.step_min:g} min\n{result.summary()}"
        )
        self.volume_selector.setEnabled(result.volumes_a is not None and result.volumes_b is not None)
        self.table.setRowCount(len(result.per_pipe))
        for row, (pipe_id, a, b, delta) in enumerate(result.to_rows()):
            for col, value in enumerate((pipe_id, f"{a:.2f}", f"{b:.2f}", f"{delta:+.2f}")):
                cell = QTableWidgetItem(value)
                if col:
                    cell.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                if col == 2:
                    tint = QColor(classify(b).color)
                    tint.setAlpha(54)
                    cell.setBackground(tint)
                self.table.setItem(row, col, cell)
        self._render_bars()

    def _render_bars(self):
        self.plot.clear()
        result = self._result
        if result is None or result.volumes_a is None or result.volumes_b is None:
            return
        field = self.volume_selector.currentData()
        values = (getattr(result.volumes_a, field), getattr(result.volumes_b, field))
        for x, value, color in zip((1, 2), values, (palette.UPSTREAM, palette.DOWNSTREAM)):
            self.plot.addItem(pg.BarGraphItem(x=[x], height=[value], width=0.46, brush=color, pen=None))
            annotation = pg.TextItem(f"{value:,.2f} m³", color=palette.INK, anchor=(0.5, 1.1))
            annotation.setPos(x, value)
            self.plot.addItem(annotation, ignoreBounds=True)
        self.plot.setYRange(0, max(1, max(values) * 1.3), padding=0)
