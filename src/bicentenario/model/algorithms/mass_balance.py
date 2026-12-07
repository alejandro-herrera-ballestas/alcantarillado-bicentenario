"""Verifica que el volumen de lluvia termine descargado, almacenado o en tránsito.

Los historiales antiguos, que solo registran caudales ofrecidos, se comprueban
con el balance de caudales disponible en esos estados.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from bicentenario.model.algorithms.critical_pipes import offered_flows
from bicentenario.model.graph.directed_graph import DirectedGraph

__all__ = ["BalanceIssue", "MassBalanceReport", "mass_balance"]


@dataclass(frozen=True)
class BalanceIssue:
    """Desviación detectada en un paso."""

    step: int
    kind: str
    where: str
    expected: float
    actual: float
    delta: float
    message: str

    def __str__(self) -> str:
        return (
            f"[paso {self.step}, {self.kind}] {self.where}: {self.message} "
            f"(esperado {self.expected:.9g}, obtenido {self.actual:.9g}, "
            f"diferencia {self.delta:.3g})"
        )


@dataclass(frozen=True)
class MassBalanceReport:
    """Resultado de la verificación."""

    issues: tuple[BalanceIssue, ...]
    steps_checked: int
    max_delta: float
    ok: bool
    volume_based: bool = False

    def summary(self) -> str:
        """Resumen de una línea."""
        state = "CORRECTO" if self.ok else "CON DESVIACIONES"
        unit = " m³" if self.volume_based else ""
        return (
            f"Balance de masa {state}: {self.steps_checked} paso(s) revisado(s), "
            f"{len(self.issues)} incidencia(s), desviación máxima {self.max_delta:.3g}{unit}"
        )

    def format(self) -> str:
        """Informe completo, una incidencia por línea."""
        lines = [self.summary()]
        lines.extend(str(issue) for issue in self.issues)
        return "\n".join(lines)


def _state_attr(state: object, name: str, default: float = 0.0) -> float:
    value = getattr(state, name, default)
    if value is None:
        return default
    return float(value)


def mass_balance(
    history: object,
    graph: DirectedGraph | None = None,
    *,
    dataset: object | None = None,
    tolerance: float = 1e-9,
    steps: int | Iterable[int] | None = None,
) -> MassBalanceReport:
    """Verifica la conservación de masa en el historial.

    Args:
        history: ``SimulationHistory`` o iterable de snapshots.
        graph: Grafo de la red. Si se omite, se construye desde ``dataset``.
        dataset: Fuente alternativa de topología cuando no se da ``graph``.
        tolerance: Tolerancia absoluta para comparar flotantes.
        steps: ``None`` (todos), un paso concreto o un iterable de pasos.

    Returns:
        :class:`MassBalanceReport` con las incidencias encontradas.
    """
    if graph is None:
        if dataset is None:
            raise ValueError("Se necesita ``graph`` o ``dataset`` para el balance.")
        graph = DirectedGraph.build_from_dataset(dataset)

    snapshots = list(history)  # type: ignore[arg-type]
    if not snapshots and hasattr(history, "get_at"):
        snapshots = [history.get_at(i) for i in range(len(history))]  # type: ignore[arg-type]
    if not snapshots:
        return MassBalanceReport((), 0, 0.0, True)

    if steps is None:
        selected = list(range(len(snapshots)))
    elif isinstance(steps, int) and not isinstance(steps, bool):
        selected = [steps]
    else:
        selected = sorted(int(value) for value in steps)  # type: ignore[union-attr]
    for step in selected:
        if not 0 <= step < len(snapshots):
            raise IndexError(f"Paso {step} fuera de rango (0…{len(snapshots) - 1}).")

    if all(getattr(snapshot, "rainfall_m3", None) is not None for snapshot in snapshots):
        return _volume_balance(snapshots, graph, selected, tolerance)

    issues: list[BalanceIssue] = []
    previous_stored: dict[str, float] = {}
    previous_excess = 0.0

    for step in selected:
        snapshot = snapshots[step]
        nodes: Mapping[str, object] = getattr(snapshot, "nodes", {})  # type: ignore[assignment]
        offered = offered_flows(snapshot)
        sink_ids = set(graph.sinks())
        dead_ends = {
            node for node in nodes
            if not graph.out_neighbors(node) and node not in sink_ids
        }

        total_inflow = 0.0
        total_stored = 0.0
        discharged = 0.0
        dead_inflow = 0.0
        forwarded = 0.0

        for node_id, state in nodes.items():
            identifier = str(node_id)
            inflow = _state_attr(state, "inflow")
            stored = _state_attr(state, "stored")
            total_inflow += inflow
            total_stored += stored

            if inflow < -tolerance or stored < -tolerance:
                issues.append(BalanceIssue(
                    step, "nodo", identifier, 0.0, min(inflow, stored),
                    abs(min(inflow, stored)),
                    "caudal o almacenamiento negativo",
                ))

            outgoing_ids = [
                pipe.id for pipe in graph.out_pipes(identifier)
                if pipe.id in offered
            ]
            offered_sum = math.fsum(offered[pid] for pid in outgoing_ids)

            if identifier in sink_ids:
                discharged += inflow
                if abs(stored) > tolerance:
                    issues.append(BalanceIssue(
                        step, "nodo", identifier, 0.0, stored, abs(stored),
                        "el sumidero no debe retener agua (S8)",
                    ))
            elif not outgoing_ids:
                dead_inflow += inflow
                expected_growth = inflow
                growth = stored - previous_stored.get(identifier, 0.0)
                if abs(growth - expected_growth) > tolerance:
                    issues.append(BalanceIssue(
                        step, "almacenamiento", identifier, expected_growth, growth,
                        abs(growth - expected_growth),
                        "el extremo muerto debe acumular todo su caudal",
                    ))
            else:
                forwarded += offered_sum
                if abs(offered_sum - inflow) > tolerance:
                    issues.append(BalanceIssue(
                        step, "nodo", identifier, inflow, offered_sum,
                        abs(offered_sum - inflow),
                        "la suma de caudales ofrecidos debe igualar el caudal entrante",
                    ))

        pipes: Mapping[str, object] = getattr(snapshot, "pipes", {})  # type: ignore[assignment]
        for pipe_id, state in pipes.items():
            value = _state_attr(state, "flow")
            excess = _state_attr(state, "excess")
            if value < -tolerance or excess < -tolerance:
                issues.append(BalanceIssue(
                    step, "tubería", str(pipe_id), 0.0, min(value, excess),
                    abs(min(value, excess)), "caudal o exceso negativo",
                ))

        expected_total = forwarded + discharged + dead_inflow
        delta = total_inflow - expected_total
        if abs(delta) > tolerance:
            issues.append(BalanceIssue(
                step, "global", "toda la red", expected_total, total_inflow, abs(delta),
                "el agua entrante debe repartirse entre salientes, sumideros y retención",
            ))

        excess_total = math.fsum(_state_attr(state, "excess") for state in pipes.values())
        if excess_total + tolerance < previous_excess:
            issues.append(BalanceIssue(
                step, "exceso", "toda la red", previous_excess, excess_total,
                previous_excess - excess_total,
                "el exceso acumulado no puede disminuir",
            ))
        previous_excess = excess_total

        if total_stored + tolerance < math.fsum(previous_stored.values()):
            issues.append(BalanceIssue(
                step, "almacenamiento", "toda la red",
                math.fsum(previous_stored.values()), total_stored,
                math.fsum(previous_stored.values()) - total_stored,
                "el almacenamiento total no puede disminuir",
            ))

        previous_stored = {
            identifier: _state_attr(state, "stored") for identifier, state in nodes.items()
        }

    max_delta = max((issue.delta for issue in issues), default=0.0)
    return MassBalanceReport(tuple(issues), len(selected), max_delta, not issues)



def _volume_balance(snapshots, graph, selected, tolerance) -> MassBalanceReport:
    """Contrasta el volumen total y la continuidad de cada nodo y tubería."""
    issues: list[BalanceIssue] = []
    pipes = {pipe.id: pipe for pipe in graph.pipes()}
    sinks = set(graph.sinks())
    requested_steps = set(selected)
    cumulative_rainfall = cumulative_discharge = max_delta = 0.0
    previous = None

    def check(step: int, kind: str, name: str, expected: float, actual: float, message: str) -> None:
        if not math.isclose(expected, actual, rel_tol=1e-12, abs_tol=tolerance):
            delta = abs(expected - actual)
            if not math.isfinite(delta):
                delta = math.inf
            issues.append(BalanceIssue(step, kind, name, expected, actual, delta, message))

    for step in range(max(selected, default=-1) + 1):
        snapshot = snapshots[step]
        cumulative_rainfall += snapshot.rainfall_m3
        cumulative_discharge += snapshot.discharged_m3
        if step in requested_steps:
            seconds = (snapshot.time_min - previous.time_min) * 60 if previous is not None else 0.0
            stored = math.fsum(node.stored for node in snapshot.nodes.values())
            in_transit = math.fsum(pipe.in_transit_m3 for pipe in snapshot.pipes.values())
            accounted = cumulative_discharge + stored + in_transit
            delta = abs(cumulative_rainfall - accounted)
            max_delta = max(max_delta, delta if math.isfinite(delta) else math.inf)
            check(step, "global", "toda la red", cumulative_rainfall, accounted,
                  "la lluvia acumulada debe igualar la descarga, el almacenamiento y el tránsito")

            sent_by_node = dict.fromkeys(snapshot.nodes, 0.0)
            arrived_by_node = dict.fromkeys(snapshot.nodes, 0.0)
            for pipe_id, pipe in pipes.items():
                state = snapshot.pipes[pipe_id]
                sent_m3 = state.transported_m3_s * seconds
                sent_by_node[pipe.from_node] += sent_m3
                arrived_by_node[pipe.to_node] += state.arrived_m3
                previous_volume = previous.pipes[pipe_id].in_transit_m3 if previous is not None else 0.0
                check(step, "tubería", pipe_id, previous_volume + sent_m3,
                      state.in_transit_m3 + state.arrived_m3, "el volumen en tránsito debe conservarse")
                check(step, "tubería", pipe_id, sent_m3,
                      min(max(0.0, sent_m3), pipe.qmax * seconds), "caudal transportado fuera de capacidad")

            inferred_rainfall = 0.0
            discharged = 0.0
            for node_id, node in snapshot.nodes.items():
                incoming_m3 = node.inflow * seconds
                inferred_rainfall += incoming_m3 - arrived_by_node[node_id]
                if node_id in sinks:
                    discharged += incoming_m3
                    check(step, "almacenamiento", node_id, 0.0, node.stored,
                          "el sumidero debe descargar sin retener agua")
                else:
                    previous_stored = previous.nodes[node_id].stored if previous is not None else 0.0
                    check(step, "nodo", node_id, previous_stored + incoming_m3,
                          node.stored + sent_by_node[node_id], "el volumen del pozo debe conservarse")
            check(step, "lluvia", "toda la red", snapshot.rainfall_m3, inferred_rainfall,
                  "el agua que entra desde fuera debe coincidir con el aporte de lluvia")
            check(step, "descarga", "sumideros", snapshot.discharged_m3, discharged,
                  "el volumen descargado debe coincidir con el agua que llega a los sumideros")
        previous = snapshot

    max_delta = max(max_delta, max((issue.delta for issue in issues), default=0.0))
    return MassBalanceReport(tuple(issues), len(selected), max_delta, not issues, volume_based=True)
