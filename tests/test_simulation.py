"""Pruebas de la simulación (Parte B): método racional, reglas, historial.

Se usa ``unittest`` (stdlib) y datasets construidos en memoria, sin
``openpyxl`` ni archivos externos. Los supuestos citados (S6, S8–S12) están
en ``docs/supuestos.md``.
"""

from __future__ import annotations

import math
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from bicentenario.errors import InputValidationError, InvalidStateError  # noqa: E402
from bicentenario.io.records import (  # noqa: E402
    BasinRecord,
    PipeRecord,
    RawDataset,
    ScenarioRecord,
)
from bicentenario.io.validators import SimulationParams  # noqa: E402
from bicentenario.model.algorithms.critical_pipes import critical_pipes  # noqa: E402
from bicentenario.model.algorithms.mass_balance import mass_balance  # noqa: E402
from bicentenario.model.graph.directed_graph import DirectedGraph  # noqa: E402
from bicentenario.model.simulation import (  # noqa: E402
    RATIONAL_COEFFICIENT,
    NodeState,
    PipeState,
    SimulationHistory,
    Simulator,
    Snapshot,
    compute_inflows,
    distribute_basin_flow,
    rational_flow,
    route_with_storage,
    source_capacity_weights,
    split_capacity,
    split_flow,
    transit_steps,
    utilization_pct,
)
from bicentenario.model.structures.doubly_linked_list import DoublyLinkedList  # noqa: E402

# Caudal de una cuenca C=0.5, A=100 ha con I=10 mm/h: 0.00278·0.5·10·100.
FLOW_10MM = 1.39
DELTA = 1e-9


def _pipe(
    pipe_id: str,
    from_node: str,
    to_node: str,
    qmax: float = 1.0,
    length_m: float = 60.0,
) -> PipeRecord:
    """Tubería de prueba con tránsito de 1 paso (60 m, V=1 m/s, Δt=1 min)."""
    return PipeRecord(
        id=pipe_id,
        from_node=from_node,
        to_node=to_node,
        diameter_m=0.2,
        roughness_n=0.013,
        slope=0.01,
        qmax=qmax,
        length_m=length_m,
    )


def _dataset(
    pipes: list[PipeRecord],
    basins: list[BasinRecord],
    sources: list[str],
    sinks: list[str],
    scenarios: list[ScenarioRecord] | None = None,
) -> RawDataset:
    """Dataset en memoria con el escenario lluvioso (10 mm/h) por defecto."""
    return RawDataset(
        sources=list(sources),
        sinks=list(sinks),
        pipes=list(pipes),
        basins=list(basins),
        scenarios=list(scenarios) if scenarios is not None else [ScenarioRecord("2", 10.0)],
    )


def _params(n_steps: int = 6, step_min: float = 1.0) -> SimulationParams:
    """Parámetros coherentes: ``n_steps`` pasos de ``step_min`` minutos."""
    return SimulationParams(
        duration_min=n_steps * step_min,
        step_min=step_min,
        n_steps=n_steps,
    )


def _linear_dataset() -> RawDataset:
    """Red 1 → 2 → 3 (sumidero), cuenca única sin nodo."""
    return _dataset(
        pipes=[_pipe("P1", "1", "2"), _pipe("P2", "2", "3")],
        basins=[BasinRecord(0.5, 100.0)],
        sources=["1"],
        sinks=["3"],
    )


def _convergent_dataset() -> RawDataset:
    """Red con dos ramas que convergen en 3 y una salida 3 → 4 (sumidero)."""
    return _dataset(
        pipes=[
            _pipe("P1", "1", "3"),
            _pipe("P2", "2", "3"),
            _pipe("P3", "3", "4"),
        ],
        basins=[
            BasinRecord(0.5, 100.0, node="1"),
            BasinRecord(0.5, 100.0, node="2"),
        ],
        sources=["1", "2"],
        sinks=["4"],
    )


class TestRationalMethod(unittest.TestCase):
    """Método racional y reparto de aportes (S10, S10b, S10c)."""

    def test_rational_coefficient_value(self):
        self.assertEqual(RATIONAL_COEFFICIENT, 0.00278)

    def test_rational_flow_exact_formula(self):
        flow = rational_flow(0.75, 10.0, 388.0)
        self.assertAlmostEqual(flow, 0.00278 * 0.75 * 10.0 * 388.0, places=12)

    def test_rational_flow_dry_is_zero(self):
        self.assertEqual(rational_flow(0.75, 0.0, 388.0), 0.0)

    def test_rational_flow_rejects_negative(self):
        with self.assertRaises(ValueError):
            rational_flow(-0.1, 10.0, 100.0)
        with self.assertRaises(ValueError):
            rational_flow(0.5, -1.0, 100.0)
        with self.assertRaises(ValueError):
            rational_flow(0.5, 10.0, -1.0)

    def test_basin_with_node_gets_all_flow(self):
        """S10c: una cuenca con nodo inyecta todo su caudal en ese nodo."""
        dataset = _dataset(
            pipes=[_pipe("P1", "1", "2"), _pipe("P2", "2", "3")],
            basins=[BasinRecord(0.5, 100.0, node="2")],
            sources=["1"],
            sinks=["3"],
        )
        inflows = compute_inflows(dataset.scenarios[0], dataset.basins, dataset.pipes, dataset.sources)

        self.assertAlmostEqual(inflows["2"], FLOW_10MM, delta=DELTA)
        self.assertEqual(inflows["1"], 0.0)
        self.assertAlmostEqual(math.fsum(inflows.values()), FLOW_10MM, delta=DELTA)

    def test_two_basins_on_same_node_accumulate(self):
        """S10c: varias cuencas sobre el mismo pozo suman sus aportes."""
        dataset = _dataset(
            pipes=[_pipe("P1", "1", "2"), _pipe("P2", "2", "3")],
            basins=[
                BasinRecord(0.5, 100.0, node="2"),
                BasinRecord(0.25, 100.0, node="2"),
            ],
            sources=["1"],
            sinks=["3"],
        )
        inflows = compute_inflows(dataset.scenarios[0], dataset.basins, dataset.pipes, dataset.sources)
        expected = rational_flow(0.5, 10.0, 100.0) + rational_flow(0.25, 10.0, 100.0)

        self.assertAlmostEqual(inflows["2"], expected, delta=DELTA)

    def test_basin_without_node_splits_equally_despite_different_capacities(self):
        """S10b: dos fuentes reciben la misma área aunque sus tuberías tengan distinta capacidad."""
        dataset = _dataset(
            pipes=[_pipe("P1", "1", "3", qmax=1.0), _pipe("P2", "2", "3", qmax=3.0)],
            basins=[BasinRecord(0.5, 100.0)],
            sources=["1", "2"],
            sinks=["3"],
        )
        inflows = compute_inflows(dataset.scenarios[0], dataset.basins, dataset.pipes, dataset.sources)

        self.assertAlmostEqual(inflows["1"], FLOW_10MM / 2, delta=DELTA)
        self.assertAlmostEqual(inflows["2"], FLOW_10MM / 2, delta=DELTA)
        self.assertAlmostEqual(math.fsum(inflows.values()), FLOW_10MM, delta=DELTA)

    def test_basin_without_node_uniform_when_no_capacity(self):
        """S10b: si todas las salidas tienen Qmax = 0, el reparto es uniforme."""
        pipes = [_pipe("P1", "1", "3", qmax=0.0), _pipe("P2", "2", "3", qmax=0.0)]
        shares = distribute_basin_flow(FLOW_10MM, ["1", "2"], pipes)

        self.assertAlmostEqual(shares["1"], FLOW_10MM / 2.0, delta=DELTA)
        self.assertAlmostEqual(shares["2"], FLOW_10MM / 2.0, delta=DELTA)

    def test_source_capacity_weights_sums_outgoing_qmax(self):
        pipes = [
            _pipe("P1", "1", "3", qmax=1.5),
            _pipe("P2", "1", "4", qmax=0.5),
            _pipe("P3", "2", "4", qmax=2.0),
        ]
        weights = source_capacity_weights(["1", "2"], pipes)

        self.assertEqual(weights, {"1": 2.0, "2": 2.0})

    def test_inflows_include_all_sources_and_conserve_mass(self):
        dataset = _linear_dataset()
        inflows = compute_inflows(dataset.scenarios[0], dataset.basins, dataset.pipes, dataset.sources)

        self.assertEqual(set(inflows), {"1"})
        self.assertAlmostEqual(math.fsum(inflows.values()), FLOW_10MM, delta=DELTA)


class TestTransitRules(unittest.TestCase):
    """Tránsito (S9) y reparto de caudal (S11, S11b, S12b)."""

    def test_transit_steps_ceil(self):
        self.assertEqual(transit_steps(60.0, 1.0, 1.0), 1)
        self.assertEqual(transit_steps(60.1, 1.0, 1.0), 2)
        self.assertEqual(transit_steps(120.0, 1.0, 1.0), 2)
        self.assertEqual(transit_steps(180.0, 1.0, 1.0), 3)
        self.assertEqual(transit_steps(240.0, 1.0, 1.0), 4)

    def test_transit_steps_minimum_one(self):
        """S9b: una tubería muy corta tarda al menos un paso."""
        self.assertEqual(transit_steps(0.5, 1.0, 1.0), 1)
        self.assertEqual(transit_steps(1e-9, 1.0, 1.0), 1)

    def test_transit_steps_uses_step_and_velocity(self):
        self.assertEqual(transit_steps(120.0, 1.0, 2.0), 1)
        self.assertEqual(transit_steps(120.0, 2.0, 1.0), 1)
        self.assertEqual(transit_steps(360.0, 1.0, 1.0), 6)

    def test_transit_steps_rejects_invalid(self):
        with self.assertRaises(ValueError):
            transit_steps(0.0, 1.0, 1.0)
        with self.assertRaises(ValueError):
            transit_steps(-10.0, 1.0, 1.0)
        with self.assertRaises(ValueError):
            transit_steps(60.0, 0.0, 1.0)
        with self.assertRaises(ValueError):
            transit_steps(60.0, 1.0, 0.0)

    def test_split_flow_proportional(self):
        self.assertEqual(split_flow(9.0, [1.0, 2.0, 6.0]), [1.0, 2.0, 6.0])

    def test_split_flow_conserves_mass(self):
        """S11b: la suma de las partes es el caudal disponible."""
        shares = split_flow(10.0, [1.0, 1.0, 1.0])

        self.assertAlmostEqual(math.fsum(shares), 10.0, delta=DELTA)
        for share in shares:
            self.assertAlmostEqual(share, 10.0 / 3.0, delta=DELTA)

    def test_split_flow_uniform_when_zero_capacity(self):
        self.assertEqual(split_flow(3.0, [0.0, 0.0, 0.0]), [1.0, 1.0, 1.0])

    def test_split_flow_zero_total(self):
        self.assertEqual(split_flow(0.0, [1.0, 2.0]), [0.0, 0.0])

    def test_split_flow_requires_outlets(self):
        with self.assertRaises(ValueError):
            split_flow(1.0, [])

    def test_split_capacity_retains_excess(self):
        """S12b: solo se transporta hasta Qmax; el resto queda como exceso."""
        self.assertEqual(split_capacity(0.8, 1.0), (0.8, 0.0))
        self.assertEqual(split_capacity(1.0, 1.0), (1.0, 0.0))
        transported, excess = split_capacity(1.39, 1.0)
        self.assertAlmostEqual(transported, 1.0, delta=DELTA)
        self.assertAlmostEqual(excess, 0.39, delta=DELTA)

    def test_route_with_storage_retries_retained(self):
        """S12b: sin caudal nuevo, lo retenido se reintenta evacuar."""
        transported, retained = route_with_storage(0.0, 5.0, 1.0)
        self.assertAlmostEqual(transported, 1.0, delta=DELTA)
        self.assertAlmostEqual(retained, 4.0, delta=DELTA)

    def test_route_with_storage_prioritizes_retained(self):
        """S12b: disponible = retenido + nuevo; se transporta hasta Qmax."""
        transported, retained = route_with_storage(2.0, 1.0, 1.0)
        self.assertAlmostEqual(transported, 1.0, delta=DELTA)
        self.assertAlmostEqual(retained, 2.0, delta=DELTA)


class TestUtilization(unittest.TestCase):
    """Utilización O = Q / Qmax · 100 (S12, S12d)."""

    def test_utilization_boundaries(self):
        self.assertEqual(utilization_pct(0.0, 2.0), 0.0)
        self.assertEqual(utilization_pct(0.5, 2.0), 25.0)
        self.assertEqual(utilization_pct(1.0, 2.0), 50.0)
        self.assertEqual(utilization_pct(1.5, 2.0), 75.0)
        self.assertEqual(utilization_pct(2.0, 2.0), 100.0)

    def test_utilization_overload(self):
        self.assertAlmostEqual(utilization_pct(3.0, 2.0), 150.0, delta=DELTA)
        self.assertGreater(utilization_pct(2.1, 2.0), 100.0)

    def test_pipe_state_flags(self):
        at_capacity = PipeState.from_flow("P1", 2.0, 2.0)
        overloaded = PipeState.from_flow("P2", 2.5, 2.0)

        self.assertFalse(at_capacity.overloaded)
        self.assertEqual(at_capacity.utilization_pct, 100.0)
        self.assertTrue(overloaded.overloaded)
        self.assertGreater(overloaded.utilization_pct, 100.0)
        self.assertAlmostEqual(overloaded.flow, 2.5, delta=DELTA)

    def test_utilization_rejects_invalid(self):
        with self.assertRaises(ValueError):
            utilization_pct(-0.1, 2.0)
        with self.assertRaises(ValueError):
            utilization_pct(1.0, 0.0)


class TestSimulatorTemporal(unittest.TestCase):
    """Simulación paso a paso, retención, sumidero y balance (S8, S12b)."""

    def setUp(self):
        self.dataset = _linear_dataset()
        self.params = _params(6)
        self.history = Simulator(self.dataset, self.params).run("2")

    def test_initial_snapshot_is_zero(self):
        first = self.history.get_at(0)

        self.assertEqual(first.step, 0)
        self.assertEqual(first.time_min, 0.0)
        for state in first.pipes.values():
            self.assertEqual(state.flow, 0.0)
            self.assertEqual(state.utilization_pct, 0.0)
            self.assertFalse(state.overloaded)
        for state in first.nodes.values():
            self.assertEqual(state.inflow, 0.0)
            self.assertEqual(state.stored, 0.0)

    def test_history_length(self):
        self.assertEqual(len(self.history), self.params.n_steps + 1)

    def test_excess_retained_upstream(self):
        """S12b: Q > Qmax deja el exceso en el pozo de aguas arriba."""
        step1 = self.history.get_at(1)
        pipe = step1.pipes["P1"]
        node = step1.nodes["1"]

        self.assertAlmostEqual(pipe.requested_m3_s, FLOW_10MM, delta=DELTA)
        self.assertAlmostEqual(pipe.utilization_pct, 139.0, delta=DELTA)
        self.assertTrue(pipe.overloaded)
        self.assertAlmostEqual(node.stored, 23.4, delta=DELTA)
        self.assertAlmostEqual(pipe.excess, 23.4, delta=DELTA)
        self.assertAlmostEqual(pipe.transported_m3_s, 1.0, delta=DELTA)
        self.assertAlmostEqual(pipe.in_transit_m3, 60.0, delta=DELTA)

    def test_excess_accumulates_and_is_reattempted(self):
        """S12b: lo retenido se reofrece en los pasos siguientes."""
        for step, expected_stored in ((1, 0.39), (2, 0.78), (3, 1.17), (6, 2.34)):
            snapshot = self.history.get_at(step)
            self.assertAlmostEqual(
                snapshot.nodes["1"].stored, expected_stored * 60, delta=DELTA
            )

        last = self.history.get_at(6)
        self.assertAlmostEqual(last.pipes["P1"].excess, last.nodes["1"].stored, delta=DELTA)

    def test_downstream_flow_is_capped(self):
        """S12d: la tubería nunca transporta más que su Qmax."""
        for step in range(2, self.params.n_steps + 1):
            self.assertAlmostEqual(
                self.history.get_at(step).nodes["2"].inflow, 1.0, delta=DELTA
            )

    def test_sink_discharges_without_storage(self):
        """S8: el sumidero retira el agua en el mismo paso y no la acumula."""
        for snapshot in self.history:
            sink = snapshot.nodes["3"]
            self.assertTrue(sink.is_sink)
            self.assertEqual(sink.stored, 0.0)

        for step in range(3, self.params.n_steps + 1):
            self.assertAlmostEqual(
                self.history.get_at(step).nodes["3"].inflow, 1.0, delta=DELTA
            )

    def test_convergence_node_accumulates(self):
        """S12b: dos ramas que convergen superan la capacidad de la salida."""
        history = Simulator(_convergent_dataset(), _params(4)).run("2")

        step2 = history.get_at(2)
        self.assertAlmostEqual(step2.nodes["3"].inflow, 2.0, delta=DELTA)
        self.assertAlmostEqual(step2.nodes["3"].stored, 60.0, delta=DELTA)
        self.assertAlmostEqual(step2.pipes["P3"].flow, 2.0, delta=DELTA)
        self.assertAlmostEqual(step2.pipes["P3"].utilization_pct, 200.0, delta=DELTA)
        self.assertTrue(step2.pipes["P3"].overloaded)

        step3 = history.get_at(3)
        self.assertAlmostEqual(step3.nodes["3"].stored, 120.0, delta=DELTA)
        self.assertAlmostEqual(step3.nodes["4"].inflow, 1.0, delta=DELTA)
        self.assertEqual(step3.nodes["4"].stored, 0.0)

    def test_mass_balance_holds(self):
        """La identidad de masa se cumple en toda la simulación."""
        for dataset in (_linear_dataset(), _convergent_dataset()):
            report = mass_balance(
                Simulator(dataset, _params(5)).run("2"), dataset=dataset
            )
            self.assertTrue(report.ok)
            self.assertEqual(len(report.issues), 0)

    def test_mass_balance_identity_per_step(self):
        """Las confluencias y los retardos conservan volumen con un paso de 30 s."""
        simulator = Simulator(_convergent_dataset(), _params(8, step_min=0.5))
        history = simulator.run("2")
        self.assertEqual(history.get_at(2).pipes["P1"].in_transit_m3, 60.0)
        self.assertEqual(history.get_at(2).nodes["3"].inflow, 0.0)
        self.assertEqual(history.get_at(3).nodes["3"].inflow, 2.0)
        self.assertEqual(history.get_at(3).nodes["3"].stored, 30.0)
        self.assertEqual(history.get_at(5).discharged_m3, 30.0)

        cumulative_rain = cumulative_discharge = 0.0
        for snapshot in history:
            cumulative_rain += snapshot.rainfall_m3
            cumulative_discharge += snapshot.discharged_m3
            stored = math.fsum(state.stored for state in snapshot.nodes.values())
            transit = math.fsum(state.in_transit_m3 for state in snapshot.pipes.values())
            self.assertAlmostEqual(cumulative_rain, cumulative_discharge + stored + transit, delta=DELTA)
        report = mass_balance(history, simulator.graph, steps=[3, 8])
        self.assertTrue(report.ok, report.format())
        self.assertEqual(report.steps_checked, 2)

    def test_balance_detects_lost_water_in_transit(self):
        history = list(self.history)
        step = history[-1]
        pipe = replace(step.pipes["P1"], in_transit_m3=step.pipes["P1"].in_transit_m3 - 1)
        history[-1] = replace(step, pipes={**step.pipes, "P1": pipe})

        report = mass_balance(history, dataset=self.dataset, steps=step.step)
        self.assertFalse(report.ok)
        self.assertEqual({issue.kind for issue in report.issues}, {"global", "tubería"})
        self.assertAlmostEqual(report.max_delta, 1.0, delta=DELTA)

    def test_balance_allows_stored_water_to_drain(self):
        dataset = _dataset(
            pipes=[_pipe("P1", "1", "2")],
            basins=[BasinRecord(0.5, 100.0)],
            sources=["1"],
            sinks=["2"],
        )
        simulator = Simulator(dataset, _params(1))
        history = list(simulator.run("2"))
        first_rain = history[-1]
        retained = first_rain.nodes["1"].stored
        history.append(Snapshot(
            step=2, time_min=2.0,
            pipes={"P1": PipeState.from_flow(
                "P1", 0.0, 1.0, transported_m3_s=retained / 60,
                in_transit_m3=retained, arrived_m3=60.0,
            )},
            nodes={
                "1": NodeState("1", 0.0, 0.0, is_source=True),
                "2": NodeState("2", 1.0, 0.0, is_sink=True),
            },
            rainfall_m3=0.0, discharged_m3=60.0,
        ))

        report = mass_balance(history, simulator.graph)
        self.assertGreater(retained, 0.0)
        self.assertTrue(report.ok, report.format())

    def test_dry_scenario_is_all_zero(self):
        dataset = _linear_dataset()
        dataset.scenarios = [ScenarioRecord("1", 0.0), ScenarioRecord("2", 10.0)]
        history = Simulator(dataset, _params(3)).run("1")

        for snapshot in history:
            for state in snapshot.pipes.values():
                self.assertEqual(state.flow, 0.0)
                self.assertEqual(state.utilization_pct, 0.0)
            for state in snapshot.nodes.values():
                self.assertEqual(state.inflow, 0.0)
                self.assertEqual(state.stored, 0.0)

    def test_external_graph_matches_internal(self):
        """Ajuste C: reutilizar el DirectedGraph no cambia los resultados."""
        graph = DirectedGraph.build_from_dataset(self.dataset)
        external = Simulator(self.dataset, self.params, graph=graph).run("2")

        self.assertEqual(list(self.history), list(external))
        self.assertEqual(graph.sinks(), ["3"])

    def test_external_graph_missing_pipes_raises(self):
        with self.assertRaises(InputValidationError):
            Simulator(self.dataset, self.params, graph=DirectedGraph())

    def test_unknown_scenario_raises(self):
        with self.assertRaises(InputValidationError):
            Simulator(self.dataset, self.params).run("999")

    def test_duplicate_pipe_raises(self):
        pipe = _pipe("P1", "1", "2")
        dataset = _dataset(
            pipes=[pipe, pipe],
            basins=[BasinRecord(0.5, 100.0)],
            sources=["1"],
            sinks=["2"],
        )
        with self.assertRaises(InputValidationError):
            Simulator(dataset, _params(1))

    def test_non_positive_qmax_raises(self):
        dataset = _dataset(
            pipes=[_pipe("P1", "1", "2", qmax=0.0)],
            basins=[BasinRecord(0.5, 100.0)],
            sources=["1"],
            sinks=["2"],
        )
        with self.assertRaises(InputValidationError):
            Simulator(dataset, _params(1))


class TestHistoryAndDeterminism(unittest.TestCase):
    """Historial, navegación, críticas y repetibilidad (S6)."""

    def setUp(self):
        self.history = Simulator(_linear_dataset(), _params(6)).run("2")

    def test_navigation_cursor(self):
        self.assertEqual(self.history.step, 0)
        self.assertEqual(self.history.siguiente().step, 1)
        self.assertEqual(self.history.anterior().step, 0)
        self.assertEqual(self.history.anterior().step, 0)  # se queda en 0

        self.assertEqual(self.history.seek(4).step, 4)
        self.assertEqual(self.history.current().step, 4)
        self.assertEqual(self.history.reiniciar().step, 0)

        self.history.seek(len(self.history) - 1)
        self.assertEqual(self.history.siguiente().step, len(self.history) - 1)

    def test_get_at_bounds(self):
        self.assertEqual(self.history.get_at(0).step, 0)
        self.assertEqual(self.history.get_at(6).step, 6)

        for invalid in (-1, len(self.history), 1.5, True):
            with self.assertRaises(InputValidationError):
                self.history.get_at(invalid)  # type: ignore[arg-type]

    def test_empty_history(self):
        empty = SimulationHistory()

        with self.assertRaises(InvalidStateError):
            empty.current()
        with self.assertRaises(InvalidStateError):
            empty.get_at(0)
        with self.assertRaises(InvalidStateError):
            empty.critical_rows(0)

    def test_critical_rows_natural_order(self):
        """Empate de utilización: P1 < P2 < P10 (orden natural, S6)."""
        def snapshot(step: int, pct: float) -> Snapshot:
            pipes = {
                pipe_id: PipeState(pipe_id, 1.0, pct, False, 0.0)
                for pipe_id in ("P1", "P2", "P10")
            }
            return Snapshot(step=step, time_min=float(step), pipes=pipes, nodes={})

        history = SimulationHistory(snapshots=[snapshot(0, 10.0), snapshot(1, 90.0)])

        self.assertEqual(
            history.critical_rows(0),
            [("P1", 10.0), ("P2", 10.0), ("P10", 10.0)],
        )
        self.assertEqual(
            history.critical_rows(1),
            [("P1", 90.0), ("P2", 90.0), ("P10", 90.0)],
        )

    def test_critical_rows_matches_algorithms(self):
        history = Simulator(_convergent_dataset(), _params(4)).run("2")

        ours = history.critical_rows(len(history) - 1)
        theirs = [(row.pipe_id, row.max_utilization_pct) for row in critical_pipes(history)]

        self.assertEqual(ours, theirs)

    def test_snapshot_mapping_contract(self):
        """Snapshot se comporta como pipe_id -> utilización (%) para la vista."""
        frame = self.history.get_at(3)

        self.assertEqual(len(frame), 2)
        self.assertEqual(frame["P1"], frame.pipes["P1"].utilization_pct)
        self.assertEqual(frame.get("P2"), frame.pipes["P2"].utilization_pct)
        self.assertEqual(frame.get("P99", -1.0), -1.0)
        self.assertEqual(list(frame.keys()), ["P1", "P2"])

    def test_deterministic_repeatability(self):
        """S6: dos ejecuciones idénticas producen el mismo historial."""
        other = Simulator(_linear_dataset(), _params(6)).run("2")

        def dump(history):
            return [
                (
                    snapshot.step,
                    snapshot.time_min,
                    {pid: (state.flow, state.utilization_pct, state.excess)
                     for pid, state in snapshot.pipes.items()},
                    {nid: (state.inflow, state.stored)
                     for nid, state in snapshot.nodes.items()},
                )
                for snapshot in history
            ]

        self.assertEqual(dump(self.history), dump(other))
        self.assertEqual(
            self.history.critical_rows(len(self.history) - 1),
            other.critical_rows(len(other) - 1),
        )

    def test_storage_is_persona_a_doubly_linked_list(self):
        self.assertIsInstance(self.history.storage._linked, DoublyLinkedList)
        self.assertEqual(list(self.history.storage), list(self.history))


class TestPackageExports(unittest.TestCase):
    """Ajuste D: el paquete reexporta su API principal."""

    def test_all_names_are_exported(self):
        import bicentenario.model.simulation as simulation

        for name in simulation.__all__:
            self.assertTrue(hasattr(simulation, name), name)
        self.assertIs(simulation.Simulator, Simulator)
        self.assertIs(simulation.SimulationHistory, SimulationHistory)
        self.assertIs(simulation.compute_inflows, compute_inflows)
        self.assertIs(simulation.transit_steps, transit_steps)


if __name__ == "__main__":
    unittest.main()
