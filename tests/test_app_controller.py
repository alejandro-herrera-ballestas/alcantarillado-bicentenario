"""Pruebas del controlador principal: grafo de A, búsqueda por tabla hash,
simulación, comparación de escenarios y reporte TXT/CSV
"""

from __future__ import annotations

import csv
import sys
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bicentenario.controller import app_controller as controller_module  # noqa: E402
from bicentenario.controller.app_controller import AppController, _balance_steps  # noqa: E402
from bicentenario.errors import DataLoadError, InputValidationError, InvalidStateError  # noqa: E402
from bicentenario.io.loader import export_csv  # noqa: E402
from bicentenario.io.validators import validate_dataset, validate_simulation_params  # noqa: E402

DATA = ROOT / "data" / "DataSetBicentenario.xlsx"
pytestmark = pytest.mark.skipif(not DATA.exists(), reason="No está data/DataSetBicentenario.xlsx")


def params(duration="30", step="1"):
    return validate_simulation_params(duration, step)


@pytest.fixture
def app() -> AppController:
    controller = AppController()
    controller.load(DATA)
    return controller


# antes de cargar
def test_nothing_works_before_loading_data():
    app = AppController()
    assert not app.loaded and app.graph is None and app.last_run is None
    with pytest.raises(InvalidStateError, match="cargue los datos"):
        app.find_pipe("P1")
    with pytest.raises(InvalidStateError):
        app.scenario_choices()
    with pytest.raises(InvalidStateError):
        app.run_simulation("1", params())
    with pytest.raises(InvalidStateError):
        app.compare_scenarios("1", "2", params())
    with pytest.raises(InvalidStateError):
        app.export_report(Path("nada"))
    assert app.pipe("P1") is None


# carga y grafo
def test_load_builds_the_graph_of_part_a(app):
    assert app.loaded and not app.report.has_errors
    assert len(app.layout) == 46
    graph = app.graph
    assert len(graph) == 46 and graph.edge_count() == 59
    assert set(graph.sources()) == set(app.dataset.sources) and len(graph.sources()) == 8
    assert graph.sinks() == ["31"]


def test_rainfall_is_equal_at_all_sources_with_excel_and_csv(app, tmp_path):
    excel_first_step = app.run_simulation("2", params(duration="1")).get_at(1)
    source_ids = app.graph.sources()
    assert len(source_ids) == 8
    excel_inflows = [excel_first_step.nodes[node].inflow for node in source_ids]
    assert excel_inflows == pytest.approx([1.011225] * 8)
    assert sum(excel_inflows) == pytest.approx(8.0898)

    export_csv(DATA, tmp_path)
    csv_app = AppController()
    csv_app.load(tmp_path)
    assert csv_app.dataset.sources == app.dataset.sources
    assert csv_app.dataset.sinks == app.dataset.sinks
    assert csv_app.dataset.pipes == app.dataset.pipes
    assert csv_app.dataset.basins == app.dataset.basins
    assert csv_app.dataset.scenarios == app.dataset.scenarios
    csv_first_step = csv_app.run_simulation("2", params(duration="1")).get_at(1)
    assert csv_first_step == excel_first_step


def test_scenario_choices_text(app):
    choices = app.scenario_choices()
    assert [c[0] for c in choices] == ["1", "2", "3", "4", "5"]
    assert choices[0][1] == "1 — Dry weather (0 mm/h)"
    assert choices[4][1] == "5 — Extreme rain (100 mm/h)"


def test_loading_nonexistent_file_leaves_no_data(app, tmp_path):
    app.run_simulation("3", params())
    with pytest.raises(DataLoadError):
        app.load(tmp_path / "nada.xlsx")
    assert not app.loaded and app.report is None and app.graph is None
    assert app.layout == {} and app.last_run is None and app.last_comparison is None
    assert app.pipe("P1") is None


def test_loading_invalid_data_discards_the_previous_dataset(app, tmp_path):
    import openpyxl
    workbook = openpyxl.load_workbook(DATA, data_only=True)
    workbook["Pipe(s)"]["B2"] = "ZZ"                   # P1 desemboca en un nodo sin salida
    bad = tmp_path / "malo.xlsx"
    workbook.save(bad)
    app.run_simulation("3", params())
    report = app.load(bad)
    assert report.has_errors and not app.loaded
    assert app.graph is None and app.layout == {} and app.last_run is None


# búsqueda (tabla hash)
def test_find_pipe_uses_the_hash_table_search(app):
    assert app.find_pipe("12") == "P12"
    assert app.find_pipe(" p59 ") == "P59"
    assert app.find_pipe("P1") == "P1"


def test_find_pipe_errors(app):
    with pytest.raises(InputValidationError, match="No existe"):
        app.find_pipe("P60")
    with pytest.raises(InputValidationError, match="Escriba"):
        app.find_pipe("   ")


def test_pipe_returns_data_from_the_graph(app):
    pipe = app.pipe("P1")
    assert pipe.from_node == "1" and pipe.to_node == "C"
    assert pipe.qmax > 0 and pipe.length_m == pytest.approx(1149.04)
    assert app.pipe("P999") is None


# simulación
def test_run_simulation_returns_the_history_the_window_needs(app):
    history = app.run_simulation("3", params("60", "1"))
    assert len(history) == 61
    frame = history.get_at(30)
    assert set(frame) == {p.id for p in app.dataset.pipes}
    assert all(pct >= 0 for pct in frame.values())
    rows = history.critical_rows(60)
    assert [pct for _, pct in rows] == sorted((pct for _, pct in rows), reverse=True)


def test_run_simulation_records_the_last_run(app):
    history = app.run_simulation("3", params("20", "2"))
    assert app.last_run.scenario.id == "3" and app.last_run.history is history
    assert app.last_run.params.duration_min == 20 and app.last_run.params.step_min == 2


def test_dry_weather_has_zero_utilization_and_rain_overloads_pipes(app):
    dry = app.run_simulation("1", params())
    assert all(pct == 0 for i in range(len(dry)) for pct in dry.get_at(i).values())
    storm = app.run_simulation("5", params())
    assert max(pct for i in range(len(storm)) for pct in storm.get_at(i).values()) > 100


def test_unknown_scenario_is_rejected_and_keeps_the_previous_run(app):
    app.run_simulation("3", params())
    with pytest.raises(InputValidationError, match="No existe el escenario"):
        app.run_simulation("99", params())
    assert app.last_run.scenario.id == "3"


def test_the_simulation_is_repeatable(app):
    a = app.run_simulation("4", params())
    b = app.run_simulation("4", params())
    assert all(dict(a.get_at(i)) == dict(b.get_at(i)) for i in range(len(a)))


# comparación (RF11)
def test_compare_dry_weather_against_extreme_rain(app):
    result = app.compare_scenarios("1", "5", params())
    assert result.name_a == "Escenario 1 (0 mm/h)" and result.name_b == "Escenario 5 (100 mm/h)"
    assert result.max_pct_a == 0 and result.max_pct_b > 100
    assert result.overloaded_a == 0 and result.overloaded_b > 0
    assert len(result.per_pipe) == 59
    assert app.last_comparison.result is result


def test_compare_rejects_the_same_scenario_twice(app):
    with pytest.raises(InputValidationError, match="distintos"):
        app.compare_scenarios("3", "3", params())
    with pytest.raises(InputValidationError, match="distintos"):
        app.compare_scenarios("3", " 3 ", params())


def test_compare_rejects_unknown_scenarios(app):
    with pytest.raises(InputValidationError, match="No existe el escenario"):
        app.compare_scenarios("1", "42", params())
    assert app.last_comparison is None


def test_compare_does_not_change_the_simulation_on_screen(app):
    app.run_simulation("3", params())
    before = app.last_run
    app.compare_scenarios("2", "5", params())
    assert app.last_run is before


# reporte (RF12)
def test_export_needs_a_simulation_first(app, tmp_path):
    with pytest.raises(InvalidStateError, match="ejecute una simulación"):
        app.export_report(tmp_path)


def test_export_report_writes_txt_and_csv_in_a_new_folder(app, tmp_path):
    app.run_simulation("3", params("30", "1"))
    out_dir, files = app.export_report(tmp_path)
    assert out_dir.parent == tmp_path and out_dir.name.startswith("reporte_escenario_3_")
    names = sorted(f.name for f in files)
    assert names == ["historial_utilizacion.csv", "reporte.txt", "resumen.csv", "tuberias_criticas.csv"]
    assert all(f.exists() and f.stat().st_size > 0 for f in files)

    text = (out_dir / "reporte.txt").read_text(encoding="utf-8")
    assert "Escenario: 3 — Moderate rain (30 mm/h)" in text
    assert "Duración: 30 min · Intervalo: 1 min" in text
    assert "TUBERÍAS CRÍTICAS" in text and "SOBRECARGA" in text
    assert "Balance de masa CORRECTO: 31 paso(s) revisado(s), 0 incidencia(s)" in text
    assert "COMPARACIÓN" not in text                       # no se comparó nada

    history_rows = (out_dir / "historial_utilizacion.csv").read_text(encoding="utf-8").splitlines()
    assert len(history_rows) == 1 + 31 * 59                # encabezado + 31 pasos x 59 tuberías


def test_export_includes_the_comparison_only_when_it_involves_the_exported_scenario(app, tmp_path):
    app.run_simulation("3", params())
    app.compare_scenarios("1", "2", params())              # no incluye el escenario 3
    _, files = app.export_report(tmp_path / "a")
    assert "comparacion_escenarios.csv" not in {f.name for f in files}

    app.compare_scenarios("3", "5", params())              # sí lo incluye
    out_dir, files = app.export_report(tmp_path / "b")
    assert "comparacion_escenarios.csv" in {f.name for f in files}
    assert "COMPARACIÓN DE ESCENARIOS" in (out_dir / "reporte.txt").read_text(encoding="utf-8")

    app.compare_scenarios("3", "5", params("20", "1"))     # otros parámetros: ya no corresponde
    _, files = app.export_report(tmp_path / "c")
    assert "comparacion_escenarios.csv" not in {f.name for f in files}


def test_exports_in_the_same_second_are_independent(app, monkeypatch, tmp_path):
    class FixedClock:
        @staticmethod
        def now():
            return datetime(2026, 12, 7, 9)

    monkeypatch.setattr(controller_module, "datetime", FixedClock)
    sim_params = params()
    app.run_simulation("2", sim_params)
    app.compare_scenarios("2", "5", sim_params)
    first, first_files = app.export_report(tmp_path)
    original = {file.name: file.read_bytes() for file in first_files}
    app.compare_scenarios("1", "3", sim_params)
    second, second_files = app.export_report(tmp_path)
    assert first != second
    assert {file.name for file in second.iterdir()} == {file.name for file in second_files}
    assert "comparacion_escenarios.csv" not in {file.name for file in second_files}
    assert "volumenes_escenarios.csv" not in {file.name for file in second_files}
    assert {file.name: file.read_bytes() for file in first.iterdir()} == original


def test_failed_export_does_not_publish_partial_files(app, monkeypatch, tmp_path):
    app.run_simulation("2", params())

    def fail_csv(*args, **kwargs):
        raise OSError("escritura interrumpida")

    monkeypatch.setattr(controller_module, "write_csv_report", fail_csv)
    with pytest.raises(InvalidStateError, match="escritura interrumpida"):
        app.export_report(tmp_path)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(("duration", "step"), [("1e300", "1e-300"), ("1e308", "1e308")])
def test_time_validation_rejects_nonrepresentable_values(duration, step):
    with pytest.raises(InputValidationError):
        params(duration, step)


@pytest.mark.parametrize("interval", ["1e-308", "1e305"])
def test_simulation_reports_unrepresentable_transit_or_rainfall(app, interval):
    with pytest.raises(InputValidationError, match="rango"):
        app.run_simulation("5", params(interval, interval))


def test_sparse_pipe_ids_report_only_the_first_missing_numbers(app):
    pipes = [replace(pipe, id="P90001") if pipe.id == "P59" else pipe for pipe in app.dataset.pipes]
    report = validate_dataset(replace(app.dataset, pipes=pipes))
    assert not report.has_errors
    warning = next(issue.message for issue in report.warnings if "huecos" in issue.message)
    assert warning.endswith("P59, P60, P61, P62, P63, P64, P65, P66, P67, P68…")


def test_export_flows_and_volumes_match_the_same_snapshot(app, tmp_path):
    sim_params = params("120", "1")
    history = app.run_simulation("2", sim_params)
    comparison = app.compare_scenarios("2", "5", sim_params)
    folder, _ = app.export_report(tmp_path)

    def rows(name):
        with (folder / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    peak = next(row for row in rows("tuberias_criticas.csv") if row["pipe_id"] == "P31")
    step = int(peak["peak_step"])
    frame = history.get_at(step)
    row = next(row for row in rows("historial_utilizacion.csv")
               if row["pipe_id"] == "P31" and int(row["paso"]) == step)
    state = frame.pipes["P31"]
    assert float(peak["minuto_pico"]) == float(row["tiempo_min"]) == frame.time_min == 1.0
    assert float(row["utilizacion_pct"]) == pytest.approx(state.utilization_pct)
    assert float(row["demanda_pct"]) == pytest.approx(state.demand_pct)
    assert float(row["utilizacion_transportada_pct"]) == 100.0
    assert float(peak["demanda_max_pct"]) == pytest.approx(state.demand_pct)
    assert float(peak["utilizacion_transportada_en_pico_demanda_pct"]) == 100.0
    assert float(row["caudal_solicitado_m3_s"]) == pytest.approx(state.requested_m3_s)
    assert float(row["caudal_transportado_m3_s"]) == pytest.approx(state.transported_m3_s)
    assert float(row["capacidad_m3_s"]) == pytest.approx(app.pipe("P31").qmax)
    assert float(row["volumen_en_transito_m3"]) == pytest.approx(state.in_transit_m3)
    assert float(row["volumen_retenido_atribuido_m3"]) == pytest.approx(state.excess)

    summary = {row["indicador"]: row["valor"] for row in rows("resumen.csv")}
    assert int(summary["tuberias_maximo_100_pct"]) == 3
    assert float(summary["descargado_m3"]) == pytest.approx(1432.955755, abs=1e-6)
    assert float(summary["retenido_en_pozos_m3"]) == pytest.approx(comparison.volumes_a.stored_m3)
    retention = next(row for row in rows("volumenes_escenarios.csv")
                     if row["indicador"] == "retenido_en_pozos_m3")
    assert float(retention[comparison.name_a]) == pytest.approx(comparison.volumes_a.stored_m3)
    assert float(retention[comparison.name_b]) == pytest.approx(comparison.volumes_b.stored_m3)
    assert float(retention["diferencia_b_menos_a"]) == pytest.approx(
        comparison.volumes_b.stored_m3 - comparison.volumes_a.stored_m3
    )


def test_search_enables_peak_even_when_the_pipe_is_filtered_out():
    tk = pytest.importorskip("tkinter")
    from bicentenario.view.main_window import MainWindow

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk no tiene pantalla disponible: {exc}")
    root.withdraw()
    try:
        window = MainWindow(root)
        window._load(DATA)
        window.controls.scenario_box.current(1)
        window.controls.duration_var.set("120")
        window._start()
        window.controls.set_position(12)
        assert window.controls.slider.get() == 12
        window.playback.pause()
        window.playback.seek(120)
        assert window.critical.peak_btn.instate(["disabled"])

        window.critical.only_overloads.set(True)
        window.critical._render_rows()
        window.search_var.set("p34")
        window._search_pipe()
        root.update_idletasks()
        assert window.graph.selected == "P34"
        assert not window.critical.tree.exists("P34")
        assert window.critical.peak_btn.instate(["!disabled"])
        window.critical.peak_btn.invoke()
        assert window.playback.step == 9
        assert window.pipe_info._vars["time"].get() == "t = 9 min"
    finally:
        root.destroy()


def test_flow_animation_tracks_reproduction_and_empty_pipes():
    tk = pytest.importorskip("tkinter")
    from bicentenario.view.main_window import MainWindow

    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk no tiene pantalla disponible: {exc}")
    root.withdraw()
    try:
        window = MainWindow(root)
        window._load(DATA)
        view = window.graph_view
        view.flow_toggle.invoke()
        window.controls.scenario_box.current(0)
        window._start()
        window.playback.pause()
        window.playback.seek(1)
        assert not view.canvas.find_withtag("flow")
        window.playback.reset()

        window.controls.scenario_box.current(1)
        window._start()
        window.playback.pause()
        window.playback.seek(2)
        frame = window._history.get_at(2)
        assert view._wet_pipes == tuple(
            pipe.pipe_id
            for pipe in frame.pipes.values()
            if pipe.in_transit_m3 > 1e-9
        )
        assert view.canvas.find_withtag("flow")
        assert view._flow_job is None
        window.playback.resume()
        assert view._flow_job is not None
        root.after(90, root.quit)
        root.mainloop()
        assert view.graph._flow_phase > 0
        window.playback.pause()
        assert view._flow_job is None
        view.flow_toggle.invoke()
        assert not view.canvas.find_withtag("flow")
    finally:
        root.destroy()


def test_pipe_connections_follow_edge_direction():
    from bicentenario.model.domain.pipe import Pipe
    from bicentenario.model.graph.directed_graph import DirectedGraph
    from bicentenario.model.graph.topology import connected_pipes

    graph = DirectedGraph()
    for pipe_id, start, end in (
        ("P1", "A", "B"), ("P2", "B", "C"), ("P3", "C", "D"),
        ("P4", "A", "X"), ("P5", "Y", "C"),
    ):
        graph.add_pipe(Pipe(pipe_id, start, end, 0.3, 0.015, 0.01, 1.0, 10.0))

    assert connected_pipes(graph, "P2") == ({"P1"}, {"P3"})


def test_export_to_an_impossible_folder_gives_a_clear_error(app, tmp_path):
    app.run_simulation("3", params())
    blocker = tmp_path / "es_un_archivo"
    blocker.write_text("x", encoding="utf-8")
    with pytest.raises(InvalidStateError, match="No se pudo guardar el reporte"):
        app.export_report(blocker)


def test_export_of_a_long_simulation_checks_a_sample_of_steps(app, tmp_path):
    app.run_simulation("5", params("600", "1"))            # 601 instantes
    out_dir, _ = app.export_report(tmp_path)
    text = (out_dir / "reporte.txt").read_text(encoding="utf-8")
    assert "Balance de masa CORRECTO: 300 paso(s) revisado(s)" in text


def test_balance_steps_sampling():
    assert _balance_steps(61) is None
    assert _balance_steps(controller_module.BALANCE_MAX_STEPS) is None
    sample = _balance_steps(1441)
    assert len(sample) == controller_module.BALANCE_MAX_STEPS
    assert sample[0] == 0 and sample[-1] == 1440 and sample == sorted(set(sample))
