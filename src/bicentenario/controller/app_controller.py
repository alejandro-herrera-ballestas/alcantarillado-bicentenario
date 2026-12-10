"""Controlador principal: une la carga de datos, el grafo, la simulación y los reportes.
La ventana solo habla con esta clase y no conoce los detalles de las otras partes.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from bicentenario.errors import InputValidationError, InvalidStateError
from bicentenario.io.loader import load_and_validate
from bicentenario.io.records import RawDataset, ScenarioRecord, ValidationReport
from bicentenario.io.report_writer import write_csv_report, write_report
from bicentenario.io.validators import SimulationParams, parse_positive_number
from bicentenario.model.algorithms.bfs import bfs
from bicentenario.model.algorithms.critical_pipes import critical_pipes
from bicentenario.model.algorithms.dfs import dfs
from bicentenario.model.algorithms.mass_balance import mass_balance
from bicentenario.model.algorithms.max_flow import MaxFlowResult, max_flow
from bicentenario.model.algorithms.scenario_comparison import (
    ScenarioComparison,
    compare_scenarios as compare_histories,
)
from bicentenario.model.algorithms.search import find_pipe as find_pipe_in_graph
from bicentenario.model.algorithms.search import find_node as find_node_in_graph
from bicentenario.model.graph.directed_graph import DirectedGraph
from bicentenario.model.graph.topology import connected_pipes
from bicentenario.model.simulation.simulator import Simulator
from bicentenario.view.graph_layout import layered_layout

# El balance de masa revisa cada paso de la simulación y tarda unos 4 ms por paso.
# En simulaciones largas se revisan solo este número de pasos, repartidos de forma
# pareja (siempre incluyen el primero y el último); el reporte dice cuántos se revisaron.
BALANCE_MAX_STEPS = 300


def _balance_steps(total_steps: int) -> list[int] | None:
    """Pasos a revisar en el balance de masa; ``None`` = todos."""
    if total_steps <= BALANCE_MAX_STEPS:
        return None
    stride = (total_steps - 1) / (BALANCE_MAX_STEPS - 1)
    return sorted({round(i * stride) for i in range(BALANCE_MAX_STEPS)})


@dataclass(frozen=True)
class SimulationRun:
    """La última simulación ejecutada (la que se exporta en el reporte)."""

    scenario: ScenarioRecord
    params: SimulationParams
    history: object


@dataclass(frozen=True)
class DischargePeak:
    scenario_id: str
    time_min: float
    flow_m3_s: float


@dataclass(frozen=True)
class ComparisonRun:
    """La última comparación entre dos escenarios."""

    scenario_a: ScenarioRecord
    scenario_b: ScenarioRecord
    params: SimulationParams
    result: ScenarioComparison


class AppController:
    def __init__(self):
        self.dataset: RawDataset | None = None
        self.report: ValidationReport | None = None
        self.graph: DirectedGraph | None = None
        self.layout: dict[str, tuple[float, float]] = {}
        self.paths: dict[tuple[str, str], list[tuple[float, float]]] = {}   # puntos de tuberías largas
        self.last_run: SimulationRun | None = None
        self.last_comparison: ComparisonRun | None = None

    @property
    def loaded(self) -> bool:
        return self.dataset is not None

    def load(self, path: str | Path) -> ValidationReport:
        """Carga y valida el archivo (o carpeta de CSV) y construye el grafo.

        Si el informe trae errores, los datos cargados antes se descartan para
        no simular con datos a medias (``loaded`` pasa a ser False). Lanza
        ``DataLoadError`` si el archivo no se puede leer; en ese caso tampoco se
        conservan los datos anteriores (la ventana también vacía el grafo).
        Cargar datos nuevos borra también la última simulación y comparación.
        """
        self.dataset, self.report, self.graph = None, None, None
        self.layout, self.paths = {}, {}
        self.last_run, self.last_comparison = None, None
        dataset, report = load_and_validate(path)
        self.report = report
        if report.has_errors:
            return report
        self.dataset = dataset
        self.graph = DirectedGraph.build_from_dataset(dataset)
        self.layout, self.paths = layered_layout(
            dataset.node_ids(), [(p.from_node, p.to_node) for p in dataset.pipes])
        return report

    def calculate_max_flow(self) -> MaxFlowResult:
        if self.graph is None:
            raise InvalidStateError("Primero cargue una red para calcular su flujo máximo.")
        return max_flow(self.graph)

    def max_flow_with_capacity(self, pipe_id: str, capacity: str) -> MaxFlowResult:
        if self.graph is None:
            raise InvalidStateError("Primero cargue una red para probar una intervención.")
        pipe = find_pipe_in_graph(self.graph, pipe_id)
        new_capacity = parse_positive_number(capacity, "La capacidad de prueba")
        return max_flow(self.graph, capacities={pipe.id: new_capacity})

    def last_discharge_peak(self) -> DischargePeak | None:
        run = self.last_run
        if run is None:
            return None
        # Los snapshots guardan el volumen total descargado durante cada paso.
        peak = max(run.history, key=lambda frame: frame.discharged_m3)
        return DischargePeak(run.scenario.id, peak.time_min,
                             peak.discharged_m3 / (run.params.step_min * 60))

    def _require_loaded(self) -> RawDataset:
        if self.dataset is None:
            raise InvalidStateError("Primero cargue los datos (botón «Abrir Excel…»).")
        return self.dataset

    def pipe(self, pipe_id: str):
        """Tubería por ID exacto (consulta en la tabla hash del grafo), o ``None``."""
        if self.graph is None:
            return None
        return self.graph.get_pipe(pipe_id)

    def find_pipe(self, text: str) -> str:
        """ID canónico de la tubería escrita en el buscador. Lanza si no existe.

        Usa la búsqueda por tabla hash de la Persona A: tolera mayúsculas, espacios
        y el prefijo ``P`` (``"12"`` → ``"P12"``).
        """
        self._require_loaded()
        return find_pipe_in_graph(self.graph, text).id

    def pipe_connections(self, pipe_id: str) -> tuple[set[str], set[str]]:
        self._require_loaded()
        return connected_pipes(self.graph, pipe_id)

    def traversal_order(self, algorithm: str, start: str) -> list[str]:
        self._require_loaded()
        if algorithm == "BFS":
            return bfs(self.graph, start)
        if algorithm == "DFS":
            return dfs(self.graph, start)
        raise InputValidationError(f"Algoritmo de recorrido desconocido: {algorithm}.")

    def find_node(self, text: str) -> str:
        self._require_loaded()
        return find_node_in_graph(self.graph, text).node_id

    def scenario_choices(self) -> list[tuple[str, str]]:
        """Pares ``(id, texto)`` para el selector de escenarios (RF04)."""
        dataset = self._require_loaded()
        return [(s.id, f"{s.id} — {s.condition or 'Escenario'} ({s.intensity_mm_h:g} mm/h)")
                for s in dataset.scenarios]

    def _scenario(self, scenario_id: str) -> ScenarioRecord:
        dataset = self._require_loaded()
        found = dataset.scenario_by_id().get(str(scenario_id).strip())
        if found is None:
            raise InputValidationError(f"No existe el escenario '{scenario_id}'.")
        return found

    def _simulate(self, scenario: ScenarioRecord, params: SimulationParams, on_step=None):
        return Simulator(self._require_loaded(), params, graph=self.graph).run(scenario.id, on_step=on_step)

    def run_simulation(self, scenario_id: str, params: SimulationParams, *, on_step: Callable[[int], None] | None = None):
        """Ejecuta la simulación de un escenario y devuelve su historial (RF06).

        El historial cumple lo que espera la ventana: ``len(h)``,
        ``h.get_at(paso)`` -> {id_tubería: % de utilización} y ``h.critical_rows(paso)``.
        Queda guardado como «última simulación» para exportar el reporte.
        """
        self._require_loaded()
        scenario = self._scenario(scenario_id)
        history = self._simulate(scenario, params, on_step)
        self.last_run = SimulationRun(scenario, params, history)
        return history

    @staticmethod
    def _scenario_name(scenario: ScenarioRecord) -> str:
        return f"Escenario {scenario.id} ({scenario.intensity_mm_h:g} mm/h)"

    def compare_scenarios(self, scenario_a: str, scenario_b: str,
                          params: SimulationParams, *, on_step: Callable[[int], None] | None = None) -> ScenarioComparison:
        """Simula dos escenarios con los mismos parámetros y los compara (RF11).

        Compara la utilización máxima de cada tubería durante toda la simulación.
        No cambia la «última simulación» que se ve en la ventana.
        """
        self._require_loaded()
        if str(scenario_a).strip() == str(scenario_b).strip():
            raise InputValidationError("Elija dos escenarios distintos para compararlos.")
        a, b = self._scenario(scenario_a), self._scenario(scenario_b)
        second_progress = None
        if on_step is not None:
            def second_progress(step: int):
                on_step(params.n_steps + step)
        result = compare_histories(
            self._simulate(a, params, on_step), self._simulate(b, params, second_progress),
            name_a=self._scenario_name(a), name_b=self._scenario_name(b))
        self.last_comparison = ComparisonRun(a, b, params, result)
        return result

    def _comparison_for(self, run: SimulationRun) -> ScenarioComparison | None:
        """La última comparación, solo si habla de la misma simulación que se exporta."""
        cmp_ = self.last_comparison
        if cmp_ is None or cmp_.params != run.params:
            return None
        return cmp_.result if run.scenario.id in (cmp_.scenario_a.id, cmp_.scenario_b.id) else None

    def export_report(self, folder: str | Path) -> tuple[Path, list[Path]]:
        """Guarda el reporte de la última simulación (RF12) y devuelve ``(carpeta, archivos)``.

        Crea dentro de ``folder`` una subcarpeta nueva (con escenario y hora) que contiene
        ``reporte.txt`` y los CSV: resumen, tuberías críticas, historial de utilización y,
        si hay una comparación de ese escenario, ``comparacion_escenarios.csv``.
        """
        dataset = self._require_loaded()
        run = self.last_run
        if run is None:
            raise InvalidStateError("Primero ejecute una simulación (botón «Iniciar») para poder exportar el reporte.")
        label = re.sub(r"[^\w\-]+", "_", str(run.scenario.id)).strip("_") or "x"
        destination = Path(folder)
        prefix = f"reporte_escenario_{label}_{datetime.now():%Y%m%d_%H%M%S}_"
        comparison = self._comparison_for(run)
        critical = critical_pipes(run.history)
        balance = mass_balance(run.history, self.graph, steps=_balance_steps(len(run.history)))
        try:
            destination.mkdir(parents=True, exist_ok=True)
            with TemporaryDirectory(dir=destination, prefix=".reporte_") as temporary:
                staging = Path(temporary) / "archivos"
                text_file = write_report(
                    staging / "reporte.txt", history=run.history, graph=self.graph, dataset=dataset,
                    scenario=run.scenario, params=run.params, critical=critical,
                    comparison=comparison, balance=balance)
                csv_files = write_csv_report(
                    staging, history=run.history, scenario=run.scenario, critical=critical,
                    graph=self.graph, comparison=comparison)
                out_dir = destination / (prefix + Path(temporary).name.removeprefix(".reporte_"))
                staging.rename(out_dir)
        except OSError as exc:
            raise InvalidStateError(
                f"No se pudo guardar el reporte en «{folder}»: {exc.strerror or exc}") from exc
        return out_dir, [out_dir / path.name for path in (text_file, *csv_files)]
