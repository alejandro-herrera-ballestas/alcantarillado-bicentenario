"""Flujos de trabajo de la interfaz Qt con el dataset docente."""

import csv
import gc
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DATA = ROOT / "data" / "DataSetBicentenario.xlsx"


@pytest.fixture(scope="module")
def qt_app():
    # Los ciclos de Tk de las pruebas anteriores se liberan en el hilo principal.
    gc.collect()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from bicentenario.qt_view.window import configure_application

    application = widgets.QApplication.instance() or widgets.QApplication([])
    configure_application(application)
    return application


@pytest.fixture
def window(qt_app):
    from PySide6.QtCore import QEvent
    from bicentenario.qt_view.window import SewerWindow

    view = SewerWindow(DATA)
    view.show()
    qt_app.processEvents()
    yield view
    view.close()
    if view._job is None:
        view.deleteLater()
        qt_app.sendPostedEvents(view, QEvent.Type.DeferredDelete)
    qt_app.processEvents()


def test_3d_session_uses_loaded_network_and_current_snapshot(window, monkeypatch, tmp_path):
    from PySide6.QtCore import QProcess

    executable = tmp_path / "Bicentenario.exe"
    executable.touch()
    monkeypatch.setenv("BICENTENARIO_VIEWER", str(executable))
    launches = []
    monkeypatch.setattr(window._viewer_process, "start", lambda *args: launches.append(args))
    window.viewer_button.click()
    session_file = Path(window._viewer_session_dir.filePath("sesion.json"))
    data = json.loads(session_file.read_text(encoding="utf-8"))
    assert data["run"] is None
    assert len(data["network"]["pipes"]) == 59
    assert launches[0][0] == str(executable)

    window.start.click()
    window._seek(12)
    window._select("P12")
    state = window.frame.pipes["P12"]
    with monkeypatch.context() as running:
        running.setattr(window._viewer_process, "state", lambda: QProcess.ProcessState.Running)
        window.viewer_button.click()
    assert len(launches) == 1
    data = json.loads(session_file.read_text(encoding="utf-8"))
    frame = data["run"]["frames"][data["step"]]
    pipe = next(pipe for pipe in frame["pipes"] if pipe["id"] == "P12")
    assert data["selected"] == "P12"
    assert frame["time_min"] == window.frame.time_min
    assert data["color_mode"] == "transported"
    assert pipe["utilization"] == state.demand_pct
    assert pipe["transported_m3_s"] == state.transported_m3_s


def test_3d_missing_executable_leaves_qt_network_ready(window, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setenv("BICENTENARIO_VIEWER", str(tmp_path / "missing.exe"))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))
    window.viewer_button.click()
    assert "Compilar visor Windows" in warnings[0]
    assert window.app.loaded and window.start.isEnabled()


def test_peak_synchronizes_graph_chart_and_inspector(window):
    window.duration.setText("120")
    window.start.click()
    window.search.setText("P25")
    window._search()
    window.peak_button.click()

    assert window.playback.step == window.slider.value() == 51
    assert window.series.cursor.value() == 51
    assert window.series.instant.text() == window.inspect_values["time"].text() == "51 min"
    assert window.clock.text().startswith("51 min")
    assert window.network.canvas._frame is window.frame
    assert window.inspect_values["pipe"].text() == "P25"
    state = window.frame.pipes["P25"]
    assert state.utilization_pct == pytest.approx(227.70, abs=0.005)
    assert window.inspect_values["demand"].text() == window.series.percentages["requested"].text() == "227.70 %"
    assert window.inspect_values["use"].text() == window.series.percentages["transported"].text() == "100.00 %"
    assert window.series.readings["requested"].text() == "0.199079 m³/s"
    assert window.series.readings["transported"].text() == "0.087431 m³/s"
    assert window.series.requested.getData()[1][51] == pytest.approx(state.requested_m3_s)
    assert tuple(window.series.requested_point.points()[0].pos()) == pytest.approx((51, state.requested_m3_s))
    assert tuple(window.series.transported_point.points()[0].pos()) == pytest.approx((51, state.transported_m3_s))
    assert window.inspect_values["transported"].text() == f"{state.transported_m3_s:.6f} m³/s"
    window.series.demand.setChecked(False)
    assert not window.series.requested_point.isVisible()
    assert window.series.transported_point.isVisible()
    window.series.demand.setChecked(True)
    assert window.series.requested_point.isVisible()
    window.network.connections.setChecked(True)
    assert window.network.canvas._pipes["P25"].halo.isVisible()
    assert "Aguas arriba:" in window.route_note.text()

    window.network.flow.setChecked(True)
    assert window.network.canvas._pipes["P25"].pulse.isVisible()
    assert not window.network.canvas.timer.isActive()
    window.resume.click()
    assert window.network.canvas.timer.isActive()
    window.pause.click()
    assert not window.network.canvas.timer.isActive()

    window.only_overloaded.setChecked(True)
    window.search.setText("P34")
    window._search()
    assert window._table_row("P34") is None and window.peak_button.isEnabled()
    window.peak_button.click()
    assert window.playback.step == 9
    assert window.series.instant.text() == "9 min"
    assert window.series.readings["requested"].text() == window.inspect_values["requested"].text()


def test_table_and_chart_reveal_results_up_to_the_current_minute(window):
    from PySide6.QtCore import Qt
    from bicentenario.model.algorithms.critical_pipes import critical_pipes

    window.duration.setText("120")
    window.start.click()
    window.pause.click()
    window.search.setText("P25")
    window.search.returnPressed.emit()
    index = window._table_row("P25")
    assert window.table.item(index, 1).text() == "0.00"
    assert list(window.series.requested.getData()[0]) == [0.0]
    first_cell = window.table.item(0, 0)

    for step in (50, 51, 20, 120, 0):
        window.slider.setValue(step)
        expected = critical_pipes(list(window.history)[:step + 1])
        assert window._ranking_rows == expected
        assert window.series.requested.getData()[0][-1] == step
        assert window.series.transported.getData()[0][-1] == step
        assert window.table.item(0, 0) is first_cell
        for index, row in enumerate(expected):
            color = window.network.canvas.pipe_color(row.pipe_id)
            assert window.table.item(index, 4).data(Qt.ItemDataRole.UserRole) == color

    window.slider.setValue(51)
    index = window._table_row("P25")
    old_color = window.table.item(index, 4).data(Qt.ItemDataRole.UserRole)
    mode = window.network.view_mode
    mode.setCurrentIndex(mode.findData("demand"))
    new_color = window.table.item(index, 4).data(Qt.ItemDataRole.UserRole)
    assert old_color != new_color == window.network.canvas.pipe_color("P25")
    window.only_overloaded.setChecked(True)
    assert window._table_row("P25") is not None
    window.reset.click()
    assert window.table.rowCount() == 0
    assert list(window.series.requested.getData()[0]) == [0.0]


def test_new_wet_pipes_do_not_shift_pulses_already_in_motion(window):
    canvas = window.network.canvas
    pulse = canvas._pipes["P25"].pulse
    canvas._wet = ("P25",)
    canvas._move_pulses()
    position = pulse.pos()

    canvas._wet = ("P1", "P25")
    canvas._move_pulses()
    assert pulse.pos() == position


def test_qt_excel_load_plot_seek_pause_and_resume(window, qt_app, monkeypatch):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog
    from bicentenario.controller.simulation_controller import PlaybackState
    from bicentenario.qt_view.window import SewerWindow

    empty = SewerWindow()
    try:
        assert not empty.start.isEnabled()
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(DATA), "Excel (*.xlsx *.xlsm)"))
        next(button for button in empty.findChildren(type(empty.start)) if button.text() == "Abrir Excel…").click()
        assert empty.start.isEnabled() and len(empty.network.canvas._pipes) == 59
        assert empty.scenario.currentData() == "2"
    finally:
        empty.close()

    window.duration.setText("60")
    window.interval.setText("2")
    window.start.click()
    window.search.setText("P25")
    window.search.returnPressed.emit()
    qt_app.processEvents()

    plot = window.series.plot
    box = plot.getViewBox()
    y_min, y_max = box.viewRange()[1]
    point = plot.mapFromScene(box.mapViewToScene(QPointF(32.4, (y_min + y_max) / 2)))
    QTest.mouseClick(plot.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert window.playback.state is PlaybackState.PAUSED
    assert window.playback.step == window.slider.value() == 16
    assert window.series.cursor.value() == 32
    assert window.series.instant.text() == window.inspect_values["time"].text() == "32 min"

    window.playback.set_interval(20)
    QTest.qWait(80)
    assert window.playback.step == 16
    window.resume.click()
    assert window.playback.state is PlaybackState.RUNNING
    QTest.qWait(100)
    window.pause.click()
    assert window.playback.state is PlaybackState.PAUSED
    assert window.playback.step > 16
    assert window.slider.value() == window.playback.step
    assert window.series.cursor.value() == 2 * window.playback.step

    window.load_data(DATA)
    assert window.playback.state is PlaybackState.EMPTY
    assert not window.series.cursor.isVisible()
    assert window.series.instant.text() == ""
    assert window.series.readings["requested"].text() == "—"


def test_qt_graph_selection_zoom_and_minimap(window, qt_app):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest

    canvas = window.network.canvas
    drawing = canvas._pipes["P25"]
    point = canvas.mapFromScene(drawing.center) + QPoint(0, 4)
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert window.selected == "P25"
    assert window.network.center_button.isEnabled()

    window.network.connections.setChecked(True)
    above, below = window.app.pipe_connections("P25")
    assert above and below
    assert all(canvas._pipes[pipe_id].halo.pen().style() == Qt.PenStyle.DashLine for pipe_id in above)
    assert all(canvas._pipes[pipe_id].halo.pen().style() == Qt.PenStyle.DotLine for pipe_id in below)

    window.network.center_button.click()
    assert canvas.camera.state() == canvas.camera.State.Running
    canvas.camera.setCurrentTime(canvas.camera.duration() // 2)
    assert canvas.fit_scale < canvas.transform().m11() < canvas.fit_scale * 1.65
    canvas.camera.setCurrentTime(canvas.camera.duration())
    assert canvas.camera.state() == canvas.camera.State.Stopped
    assert canvas.transform().m11() == pytest.approx(canvas.fit_scale * 1.65)
    assert canvas.viewport().rect().contains(canvas.mapFromScene(drawing.center))

    canvas.fit_animated()
    canvas.camera.setCurrentTime(canvas.camera.duration())
    assert canvas.transform().m11() == canvas.fit_scale
    window.network.center_button.click()
    canvas.change_zoom(1.25)
    assert canvas.camera.state() == canvas.camera.State.Stopped

    canvas.change_zoom(2.3)
    anchor = canvas.viewport().rect().center() + QPoint(20, 15)
    before = canvas.mapToScene(anchor)
    canvas.change_zoom(1.16, anchor)
    assert (canvas.mapToScene(anchor) - before).manhattanLength() < 6

    minimap = window.network.minimap
    position = minimap.mapFromScene(canvas._pipes["P1"].center)
    old_center = canvas.mapToScene(canvas.viewport().rect().center())
    QTest.mouseClick(minimap.viewport(), Qt.MouseButton.LeftButton, pos=position)
    assert canvas.mapToScene(canvas.viewport().rect().center()) != old_center
    assert window.selected == "P25"

    canvas.fit_network()
    center = canvas.mapToScene(canvas.viewport().rect().center())
    canvas.change_zoom(0.2)
    assert canvas.transform().m11() == canvas.fit_scale
    assert canvas.mapToScene(canvas.viewport().rect().center()) == center


def test_crossings_leave_the_top_pipe_and_junctions_continuous(qt_app):
    from PySide6.QtCore import QPointF, QRectF
    from PySide6.QtGui import QPainterPath
    from bicentenario.qt_view.crossings import path_segments, separate_crossings

    def line(x1, y1, x2, y2):
        path = QPainterPath(QPointF(x1, y1))
        path.lineTo(x2, y2)
        return path

    routes = {
        "horizontal": line(0, 50, 100, 50),
        "vertical": line(50, 0, 50, 100),
        "at_node": line(100, 50, 100, 100),
    }
    clipped = separate_crossings(routes)
    assert set(clipped) == {"vertical"}
    upper, lower = path_segments(clipped["vertical"])
    assert upper.p1() == QPointF(50, 0)
    assert upper.p2().y() == pytest.approx(44)
    assert lower.p1().y() == pytest.approx(56)
    assert lower.p2() == QPointF(50, 100)
    assert clipped["vertical"].boundingRect() == QRectF(50, 0, 0, 100)


def test_qt_can_search_and_click_nodes_and_read_the_current_state(window, qt_app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from bicentenario.model.structures.hash_table import HashTable

    assert isinstance(window.app.graph._nodes, HashTable)
    window.start.click()
    window.slider.setValue(20)
    window.search.setText("nodo 31")
    window.search.returnPressed.emit()
    assert window.selected_node == "31"
    assert window.side.currentWidget() is window.node_inspector
    assert window.node_values["kind"].text() == "Sumidero"
    assert window.node_values["incoming"].text() == "2"
    assert window.node_values["time"].text() == "20 min"
    assert window.node_values["flow"].text() == f"{window.frame.nodes['31'].inflow:.6f} m³/s"
    assert window.node_values["stored"].text() == "0.000 m³"
    window.slider.setValue(21)
    assert window.node_values["time"].text() == "21 min"

    canvas = window.network.canvas
    canvas.fit_network()
    qt_app.processEvents()
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(canvas._nodes["1"]))
    assert window.selected_node == "1"
    assert window.node_values["kind"].text() == "Fuente"
    window.search.setText("25")
    window.search.returnPressed.emit()
    assert window.selected == "P25" and window.selected_node is None


def test_qt_steps_through_bfs_and_dfs_and_keeps_pipe_connections(window):
    from PySide6.QtCore import Qt

    from bicentenario.model.algorithms.bfs import bfs
    from bicentenario.model.algorithms.dfs import dfs

    panel = window.network
    assert not panel.traversal_start.isEnabled()
    window.search.setText("nodo 1")
    window.search.returnPressed.emit()
    assert panel.traversal_start.isEnabled()

    for algorithm in (bfs, dfs):
        panel.traversal_algorithm.setCurrentText(algorithm.__name__.upper())
        assert not panel.traversal_clear.isEnabled()
        panel.traversal_start.click()
        expected = algorithm(window.app.graph, "1")
        rings = panel.canvas._traversal_rings
        assert not panel.traversal_previous.isEnabled()
        for step, node in enumerate(expected, start=1):
            assert panel.traversal_status.text() == f"Origen 1 · Paso {step} de {len(expected)}"
            assert panel.traversal_sequence.text() == " → ".join(expected[:step])
            assert {identifier for identifier, ring in rings.items() if ring.isVisible()} == set(expected[:step])
            assert rings[node].pen().style() == Qt.PenStyle.SolidLine
            if step > 1:
                assert rings[expected[step - 2]].pen().style() == Qt.PenStyle.DashLine
            panel.traversal_next.click()
        assert not panel.traversal_next.isEnabled()
        panel.traversal_previous.click()
        assert not rings[expected[-1]].isVisible()

    panel.connections.setChecked(True)
    window.search.setText("P25")
    window.search.returnPressed.emit()
    assert panel.highlight_source.isVisible()
    assert rings["1"].isVisible()
    panel.traversal_clear.click()
    assert panel.highlight_source.isVisible()
    assert all(not ring.isVisible() for ring in rings.values())

    window.search.setText("nodo 31")
    window.search.returnPressed.emit()
    panel.traversal_start.click()
    assert panel.traversal_sequence.text() == "31"
    assert not panel.traversal_next.isEnabled()
    window.load_data(DATA)
    assert not panel.traversal_start.isEnabled()
    assert not panel.traversal_sequence.text()
    assert all(not ring.isVisible() for ring in panel.canvas._traversal_rings.values())


def test_qt_draws_parallel_pipes_as_separately_selectable_routes(window, qt_app):
    from dataclasses import replace

    canvas = window.network.canvas
    dataset = window.app.dataset
    original = next(pipe for pipe in dataset.pipes if pipe.id == "P25")
    parallel = replace(original, id="P60")
    canvas.set_network(window.app.layout, [*dataset.pipes, parallel], dataset.sources, dataset.sinks, window.app.paths)
    qt_app.processEvents()
    for pipe_id in ("P25", "P60"):
        drawing = canvas._pipes[pipe_id]
        assert canvas._pipe_at(canvas.mapFromScene(drawing.center)) == pipe_id


def test_qt_long_jobs_are_responsive_and_cancellable(window):
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtWidgets import QPushButton
    from bicentenario.errors import InputValidationError

    def wait_until_finished():
        job = window._job
        loop = QEventLoop()
        timeout = QTimer(singleShot=True)
        timeout.timeout.connect(loop.quit)
        job.finished.connect(loop.quit)
        timeout.start(30000)
        loop.exec()
        assert window._job is None, f"El cálculo llegó a {job._percent} % antes del plazo de la prueba."

    gc.collect()
    seen = []
    window.duration.setText("420")
    window.start.click()
    assert window._job is not None and window._progress.isVisible()
    QTimer.singleShot(0, lambda: seen.append(window._job is not None))
    wait_until_finished()
    assert seen == [True]
    previous = window.app.last_run
    assert len(previous.history) == 421
    window.reset.click()

    window.duration.setText("1800")
    window.start.click()
    cancel = next(button for button in window._progress.findChildren(QPushButton) if button.text() == "Cancelar")
    cancel.click()
    wait_until_finished()
    assert window.app.last_run is previous
    assert "cancelado" in window.statusBar().currentMessage()

    window.duration.setText("240")
    window.nav_buttons["comparison"].click()
    window.comparison.execute.click()
    assert window._job is not None
    wait_until_finished()
    assert window.app.last_run is previous
    assert window.comparison.table.rowCount() == 59
    window.duration.setText("100000")
    with pytest.raises(InputValidationError, match="estados"):
        window._start()


def test_peak_map_seeks_to_a_pipe_peak_and_keeps_the_report_at_the_current_minute(window, qt_app):
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QImage, QPainter
    from PySide6.QtTest import QTest
    from bicentenario.qt_view import palette
    from bicentenario.view.color_scale import utilization_color

    network = window.network
    canvas = network.canvas
    assert not network.view_mode.isEnabled()
    assert any(drawing.line.path() != drawing.route for drawing in canvas._pipes.values())
    window.duration.setText("120")
    window.start.click()
    network.flow.setChecked(True)
    network.view_mode.setCurrentIndex(network.view_mode.findData("peaks"))
    qt_app.processEvents()
    assert canvas.showing_peaks
    assert "15" in network.view_note.text()
    assert not network.flow.isEnabled() and not canvas.timer.isActive()
    assert canvas._colors["P25"] == utilization_color(window._peak_index["P25"].max_utilization_pct)
    assert canvas._colors["P34"] == palette.PEAK_CONTEXT_PIPE

    point = canvas.mapFromScene(canvas._pipes["P25"].center)
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert window.selected == "P25"
    assert window.playback.step == window.slider.value() == window.series.cursor.value() == 51
    assert window.inspect_values["time"].text() == "51 min"
    assert canvas.showing_peaks
    network.view_mode.setCurrentIndex(network.view_mode.findData("demand"))
    assert canvas._colors["P25"] == utilization_color(227.70)
    network.view_mode.setCurrentIndex(network.view_mode.findData("transported"))
    assert canvas._colors["P25"] == utilization_color(100.0)
    network.view_mode.setCurrentIndex(network.view_mode.findData("peaks"))
    window.slider.setValue(0)
    assert canvas._colors["P25"] != utilization_color(canvas._frame.pipes["P25"].utilization_pct)

    def report_map():
        image = QImage(560, 245, QImage.Format.Format_RGB32)
        image.fill(QColor(palette.SHEET))
        painter = QPainter(image)
        try:
            canvas.render_map(painter, QRectF(image.rect()))
        finally:
            painter.end()
        return image

    from_peak_view = report_map()
    assert canvas.showing_peaks and canvas._colors["P34"] == palette.PEAK_CONTEXT_PIPE
    network.view_mode.setCurrentIndex(network.view_mode.findData("transported"))
    assert network.flow.isEnabled()
    state = canvas._frame.pipes["P25"]
    assert canvas._colors["P25"] == utilization_color(state.transported_utilization_pct(window.app.pipe("P25").qmax))
    assert report_map() == from_peak_view
    window.load_data(DATA)
    assert not canvas.showing_peaks and not network.view_mode.isEnabled()


def test_qt_pages_keep_the_same_simulation_and_export(window, tmp_path, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QFileDialog
    from pyqtgraph import BarGraphItem

    window.nav_buttons["reports"].click()
    assert window.pages.currentWidget() is window.reports_page
    assert not window.report_button.isEnabled()
    assert not window.pdf_button.isEnabled()
    window.nav_buttons["simulation"].click()
    window.duration.setText("120")
    window.start.click()
    window.search.setText("P25")
    window._search()
    window.peak_button.click()
    window.nav_buttons["comparison"].click()
    panel = window.comparison
    assert window.pages.currentWidget() is panel
    assert window.slider.isVisible() and window.slider.value() == 51
    panel.execute.click()
    assert panel.last_error is None
    assert panel.table.rowCount() == 59
    result = window.app.last_comparison.result
    for field in ("discharged_m3", "stored_m3"):
        panel.metric_selector.setCurrentIndex(panel.metric_selector.findData(field))
        bars = [item.opts["height"][0] for item in panel.plot.items() if isinstance(item, BarGraphItem)]
        assert sorted(bars) == pytest.approx(sorted(getattr(v, field) for v in (result.volumes_a, result.volumes_b)))
        assert "m³" in panel.metric_detail.text()
    assert result.volumes_a.stored_m3 == pytest.approx(55715.080227)

    panel.metric_selector.setCurrentIndex(panel.metric_selector.findData("peak"))
    index = next(i for i, pipe in enumerate(result.per_pipe) if pipe.pipe_id == "P31")
    pipe = result.per_pipe[index]
    item = panel.table.item(index, 0)
    panel.table.scrollToItem(item)
    QTest.mouseClick(panel.table.viewport(), Qt.MouseButton.LeftButton, pos=panel.table.visualItemRect(item).center())
    assert pipe.delta_pct > 0
    assert panel.metric_detail.text() == f"P31 · B − A {pipe.delta_pct:+,.2f} pp"
    assert panel.plot.getAxis("left").labelText == "% de capacidad"
    bars = [item.opts["height"][0] for item in panel.plot.items() if isinstance(item, BarGraphItem)]
    assert sorted(bars) == pytest.approx(sorted((pipe.a_pct, pipe.b_pct)))

    window.nav_buttons["reports"].click()
    assert window.report_button.isEnabled()
    assert "Escenario 2" in window.report_summary.text()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_: str(tmp_path))
    window.report_button.click()
    folder, = tmp_path.iterdir()
    assert str(folder) in window.report_destination.text()
    with (folder / "historial_utilizacion.csv").open(encoding="utf-8", newline="") as handle:
        row = next(record for record in csv.DictReader(handle)
                   if record["pipe_id"] == "P25" and record["paso"] == "51")
    assert float(row["tiempo_min"]) == window.series.cursor.value() == 51
    assert f'{float(row["demanda_pct"]):.2f} %' == window.series.percentages["requested"].text()
    assert f'{float(row["utilizacion_transportada_pct"]):.2f} %' == window.series.percentages["transported"].text()
    for label, csv_field in (
        ("requested", "caudal_solicitado_m3_s"),
        ("transported", "caudal_transportado_m3_s"),
        ("capacity", "capacidad_m3_s"),
    ):
        exported = f'{float(row[csv_field]):.6f} m³/s'
        assert window.series.readings[label].text() == window.inspect_values[label].text() == exported
    with (folder / "volumenes_escenarios.csv").open(encoding="utf-8", newline="") as handle:
        _, *values = csv.reader(handle)
    volumes = {indicator: (float(a), float(b)) for indicator, _, a, b, _ in values}
    assert volumes["descargado_m3"] == pytest.approx((result.volumes_a.discharged_m3, result.volumes_b.discharged_m3))
    assert volumes["retenido_en_pozos_m3"] == pytest.approx((result.volumes_a.stored_m3, result.volumes_b.stored_m3))

    previous_files = {file.name: file.read_bytes() for file in folder.iterdir()}
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(tmp_path / "informe"), "PDF (*.pdf)"))
    assert window.pdf_button.isEnabled()
    window.pdf_button.click()
    pdf = tmp_path / "informe.pdf"
    assert pdf.read_bytes().startswith(b"%PDF-")
    assert str(pdf) in window.report_destination.text()
    assert {file.name: file.read_bytes() for file in folder.iterdir()} == previous_files

    window.nav_buttons["simulation"].click()
    assert window.pages.currentWidget() is window.simulation_page
    assert window.selected == "P25" and window.series.cursor.value() == 51


def test_qt_loads_csv_equivalent(window, tmp_path):
    from bicentenario.io.loader import export_csv

    export_csv(DATA, tmp_path)
    window.load_data(tmp_path)
    assert len(window.app.graph) == 46
    assert len(window.network.canvas._pipes) == 59
    assert window.scenario.currentData() == "2"
    assert not window.report_button.isEnabled()
