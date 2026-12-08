"""Flujos de trabajo de la interfaz Qt con el dataset docente."""

import csv
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DATA = ROOT / "data" / "DataSetBicentenario.xlsx"


@pytest.fixture(scope="module")
def qt_app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    widgets = pytest.importorskip("PySide6.QtWidgets")
    from bicentenario.qt_view.window import configure_application

    application = widgets.QApplication.instance() or widgets.QApplication([])
    configure_application(application)
    return application


@pytest.fixture
def window(qt_app):
    from bicentenario.qt_view.window import SewerWindow

    view = SewerWindow(DATA)
    view.show()
    qt_app.processEvents()
    yield view
    view.close()
    qt_app.processEvents()


def test_peak_synchronizes_graph_chart_and_inspector(window):
    window.duration.setText("120")
    window.start.click()
    window.search.setText("P25")
    window._search()
    window.peak_button.click()

    assert window.playback.step == window.slider.value() == 51
    assert window.series.cursor.value() == 51
    assert window.inspect_values["pipe"].text() == "P25"
    state = window.frame.pipes["P25"]
    assert window.series.requested.getData()[1][51] == pytest.approx(state.requested_m3_s)
    assert window.inspect_values["transported"].text() == f"{state.transported_m3_s:.6f} m³/s"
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
    qt_app.processEvents()
    assert canvas.transform().m11() > canvas.fit_scale
    assert canvas.viewport().rect().contains(canvas.mapFromScene(drawing.center))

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


def test_qt_pages_keep_the_same_simulation_and_export(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    window.nav_buttons["reports"].click()
    assert window.pages.currentWidget() is window.reports_page
    assert not window.report_button.isEnabled()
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
    panel.compare()
    assert panel.last_error is None
    assert panel.table.rowCount() == 59
    panel.volume_selector.setCurrentIndex(1)
    assert "Retenido" in panel.volume_selector.currentText()
    assert window.app.last_comparison.result.volumes_a.stored_m3 == pytest.approx(55715.080227)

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
    assert float(row["caudal_transportado_m3_s"]) == pytest.approx(
        window.history.get_at(51).pipes["P25"].transported_m3_s)
    assert (folder / "volumenes_escenarios.csv").is_file()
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
