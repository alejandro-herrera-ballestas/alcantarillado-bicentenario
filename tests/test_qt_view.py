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
    if view._comparison is not None:
        view._comparison.close()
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


def test_qt_compares_and_exports_shared_results(window, tmp_path):
    window.duration.setText("120")
    window.start.click()
    window.pause.click()
    window._open_compare()
    dialog = window._comparison
    dialog.compare()
    assert dialog.last_error is None
    assert dialog.table.rowCount() == 59
    dialog.volume_selector.setCurrentIndex(1)
    assert "Retenido" in dialog.volume_selector.currentText()
    assert window.app.last_comparison.result.volumes_a.stored_m3 == pytest.approx(55715.080227)

    folder, _ = window.app.export_report(tmp_path)
    with (folder / "historial_utilizacion.csv").open(encoding="utf-8", newline="") as handle:
        row = next(record for record in csv.DictReader(handle)
                   if record["pipe_id"] == "P25" and record["paso"] == "51")
    assert float(row["caudal_transportado_m3_s"]) == pytest.approx(
        window.history.get_at(51).pipes["P25"].transported_m3_s)
    assert (folder / "volumenes_escenarios.csv").is_file()


def test_qt_loads_csv_equivalent(window, tmp_path):
    from bicentenario.io.loader import export_csv

    export_csv(DATA, tmp_path)
    window.load_data(tmp_path)
    assert len(window.app.graph) == 46
    assert len(window.network.canvas._pipes) == 59
    assert window.scenario.currentData() == "2"
    assert not window.report_button.isEnabled()
