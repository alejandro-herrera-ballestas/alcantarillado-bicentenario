"""Simulador de la red 

Ejecuta un escenario paso a paso: aportes (método racional), reparto en pozos,
tránsito por tubería y retención de excesos. Devuelve el historial que consume
la vista. Supuestos S4–S12 en ``docs/supuestos.md``.

Integración: ``Simulator(dataset, params).run(scenario_id)``.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from typing import Protocol, cast

from bicentenario.errors import InputValidationError, InvalidStateError
from bicentenario.model.graph.directed_graph import DirectedGraph
from bicentenario.model.ordering import natural_key
from bicentenario.model.simulation.rational_method import compute_inflows
from bicentenario.model.simulation.rules import (
    REFERENCE_VELOCITY_M_S,
    split_capacity,
    split_flow,
    transit_steps,
)
from bicentenario.model.simulation.snapshot import (
    NodeState,
    PipeState,
    SimulationHistory,
    Snapshot,
)

__all__ = ["QueueLike", "Simulator", "simulate"]


# --- Tipos de entrada (compatibles con records.py) ---
class PipeLike(Protocol):
    id: str
    from_node: str
    to_node: str
    qmax: float
    length_m: float


class BasinLike(Protocol):
    runoff_coeff: float
    area_ha: float
    node: str | None


class ScenarioLike(Protocol):
    id: str
    intensity_mm_h: float


class ParamsLike(Protocol):
    step_min: float
    n_steps: int


class DatasetLike(Protocol):
    sources: Sequence[str]
    sinks: Sequence[str]
    pipes: Sequence[PipeLike]
    basins: Sequence[BasinLike]
    scenarios: Sequence[ScenarioLike]


class QueueLike(Protocol):
    def enqueue(self, item: float) -> None: ...

    def dequeue(self) -> float: ...

    def __len__(self) -> int: ...


# --- Cola de Persona A ---
_ENQUEUE_NAMES = ("enqueue", "push", "put", "add")
_DEQUEUE_NAMES = ("dequeue", "pop", "get", "poll", "remove", "popleft")


def _first_method(target: object, names: Sequence[str], action: str):
    for name in names:
        method = getattr(target, name, None)
        if callable(method):
            return method
    raise InvalidStateError(
        f"La Queue de Persona A no permite {action} "
        f"(se esperaba alguno de: {', '.join(names)})."
    )


def _positive(value: float, name: str) -> float:
    """Exige un número finito mayor que 0."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise InputValidationError(f"{name} debe ser un número mayor que 0 (recibido {value!r}).")
    return float(value)


class _QueueAdapter:
    """Normaliza la API de la ``Queue`` de Persona A."""

    def __init__(self, queue: object) -> None:
        self._queue = queue
        self._enqueue = _first_method(queue, _ENQUEUE_NAMES, "encolar")
        self._dequeue = _first_method(queue, _DEQUEUE_NAMES, "desencolar")

    def __len__(self) -> int:
        try:
            return len(self._queue)  # type: ignore[arg-type]
        except TypeError as exc:
            raise InvalidStateError("La Queue de Persona A no implementa __len__.") from exc

    def put(self, item: float) -> None:
        self._enqueue(item)

    def get(self) -> float:
        return self._dequeue()


def _default_queue_factory() -> QueueLike:
    try:
        from bicentenario.model.structures.queue import Queue
    except ImportError as exc:
        raise InvalidStateError(
            "La simulación necesita la Queue de Persona A "
            "(src/bicentenario/model/structures/queue.py), aún sin implementar. "
            "Mientras tanto, use Simulator(..., queue_factory=...)."
        ) from exc
    return _QueueAdapter(Queue())


def _as_queue(queue: object) -> _QueueAdapter:
    """Envuelve una cola cruda; deja intacto un adaptador ya construido."""
    return queue if isinstance(queue, _QueueAdapter) else _QueueAdapter(queue)


# --- Simulador ---
class Simulator:
    """Simula un escenario completo y entrega su historial."""

    def __init__(
        self,
        dataset: DatasetLike,
        params: ParamsLike,
        *,
        velocity_m_s: float = REFERENCE_VELOCITY_M_S,
        queue_factory: Callable[[], QueueLike] | None = None,
        history_factory: Callable[[], SimulationHistory] | None = None,
        graph: DirectedGraph | None = None,
    ) -> None:
        """Valida los datos y precalcula topología, tránsitos y capacidades.

        ``queue_factory`` y ``history_factory`` permiten sustituir la ``Queue``
        y el historial de Persona A (útil mientras no estén implementados).
        ``graph`` permite reutilizar un ``DirectedGraph`` ya construido; si se
        omite, se construye uno con los registros del dataset.
        """
        self._velocity = _positive(velocity_m_s, "La velocidad de referencia")
        self._step_min = _positive(params.step_min, "El paso de simulación")

        n_steps = params.n_steps
        if isinstance(n_steps, bool) or not isinstance(n_steps, int) or n_steps < 0:
            raise InputValidationError(
                f"El número de pasos debe ser un entero mayor o igual que 0 (recibido {n_steps!r})."
            )
        self._n_steps = n_steps

        pipes = sorted(dataset.pipes, key=lambda pipe: natural_key(pipe.id))
        if not pipes:
            raise InputValidationError("La red no tiene tuberías para simular.")
        seen: set[str] = set()
        for pipe in pipes:
            pipe_id = str(pipe.id)
            if pipe_id in seen:
                raise InputValidationError(f"La tubería '{pipe_id}' está repetida en los datos.")
            seen.add(pipe_id)
            _positive(pipe.qmax, f"La capacidad de la tubería {pipe_id}")
            _positive(pipe.length_m, f"La longitud de la tubería {pipe_id}")

        self._pipes = pipes
        self._sources = frozenset(str(source) for source in dataset.sources)
        sink_ids = frozenset(str(sink) for sink in dataset.sinks)
        self._basins = tuple(dataset.basins)
        self._scenarios = tuple(dataset.scenarios)

        nodes = {str(pipe.from_node) for pipe in pipes}
        nodes |= {str(pipe.to_node) for pipe in pipes}
        nodes |= self._sources | sink_ids
        nodes |= {
            str(basin.node).strip()
            for basin in dataset.basins
            if basin.node is not None and str(basin.node).strip()
        }
        self._nodes = sorted(nodes, key=natural_key)

        # RF02: la topología sale del DirectedGraph de Persona A.
        self._graph = graph if graph is not None else self._build_graph(pipes, sink_ids)
        if graph is not None:
            missing = [pipe.id for pipe in pipes if not graph.has_pipe(pipe.id)]
            if missing:
                raise InputValidationError(
                    "El grafo no contiene las tuberías del dataset: "
                    + ", ".join(str(item) for item in missing)
                    + "."
                )
        self._sinks = frozenset(self._graph.sinks())

        dataset_ids = {pipe.id for pipe in pipes}
        outgoing: dict[str, tuple[PipeLike, ...]] = {}
        for node in self._nodes:
            outlets = tuple(
                cast(PipeLike, pipe)
                for pipe in self._graph.out_pipes(node)
                if pipe.id in dataset_ids
            )
            if outlets:
                outgoing[node] = outlets
        self._outgoing = outgoing
        self._capacities = {
            node: tuple(pipe.qmax for pipe in items) for node, items in outgoing.items()
        }

        # S9: t_i = max(1, ceil(L / (V · 60 · Δt)))
        try:
            self._transit = {
                pipe.id: transit_steps(pipe.length_m, self._velocity, self._step_min)
                for pipe in pipes
            }
        except ValueError as exc:
            raise InputValidationError(str(exc)) from exc

        self._queue_factory = queue_factory or _default_queue_factory
        self._history_factory = history_factory or SimulationHistory

    @property
    def graph(self) -> DirectedGraph:
        """Grafo de Persona A usado para el enrutamiento (RF02)."""
        return self._graph

    def _build_graph(
        self,
        pipes: Sequence[PipeLike],
        sink_ids: frozenset[str],
    ) -> DirectedGraph:
        """Crea el grafo conservando los registros originales del dataset."""
        graph = DirectedGraph()
        for node in self._nodes:
            graph.add_node(node)
        for source in self._sources:
            graph.add_source(source)
        for sink in sink_ids:
            graph.add_sink(sink)
        for pipe in pipes:
            graph.add_pipe(pipe)  # type: ignore[arg-type]
        return graph

    def run(self, scenario: str | ScenarioLike, *, on_step: Callable[[int], None] | None = None) -> SimulationHistory:
        """Devuelve ``n_steps + 1`` snapshots (el 0 es la condición inicial)."""
        if on_step is not None:
            on_step(0)
        record = self._resolve_scenario(scenario)
        inflows = self._inflows(record)
        duration_seconds = self._n_steps * self._step_min * 60.0
        if not math.isfinite(math.fsum(inflows.values()) * duration_seconds):
            raise InputValidationError("El volumen de lluvia está fuera del rango admitido. Reduzca la duración.")

        queues = {pipe.id: _as_queue(self._queue_factory()) for pipe in self._pipes}
        history = self._history_factory()
        stored = dict.fromkeys(self._nodes, 0.0)
        in_transit = dict.fromkeys(queues, 0.0)
        history.append(Snapshot(
            step=0,
            time_min=0.0,
            pipes={pipe.id: PipeState.from_flow(pipe.id, 0.0, pipe.qmax) for pipe in self._pipes},
            nodes={node: self._node_state(node, 0.0, 0.0) for node in self._nodes},
            rainfall_m3=0.0,
        ))
        for step in range(1, self._n_steps + 1):
            history.append(self._advance(step, inflows, queues, stored, in_transit))
            if on_step is not None:
                on_step(step)
        return history

    def _resolve_scenario(self, scenario: str | ScenarioLike) -> ScenarioLike:
        if not isinstance(scenario, str):
            if not hasattr(scenario, "intensity_mm_h"):
                raise InputValidationError(
                    "El escenario debe ser un id o un registro con 'intensity_mm_h' "
                    f"(recibido {scenario!r})."
                )
            return scenario
        wanted = scenario.strip()
        for candidate in self._scenarios:
            if str(candidate.id) == wanted:
                return candidate
        available = ", ".join(str(item.id) for item in self._scenarios)
        raise InputValidationError(
            f"No existe el escenario '{scenario}'. Disponibles: {available}."
        )

    def _inflows(self, scenario: ScenarioLike) -> dict[str, float]:
        try:
            return compute_inflows(
                scenario,
                self._basins,
                self._pipes,
                sorted(self._sources, key=natural_key),
            )
        except ValueError as exc:
            raise InputValidationError(str(exc)) from exc

    def _advance(
        self,
        step: int,
        inflows: dict[str, float],
        queues: dict[str, _QueueAdapter],
        stored: dict[str, float],
        in_transit: dict[str, float],
    ) -> Snapshot:
        """Mueve volúmenes por las colas y registra los caudales del intervalo."""
        seconds = self._step_min * 60.0
        arrived = {
            pipe.id: queues[pipe.id].get()
            for pipe in self._pipes
            if len(queues[pipe.id]) >= self._transit[pipe.id]
        }
        arrivals_by_node: dict[str, float] = {}
        for pipe in self._pipes:
            volume = arrived.get(pipe.id, 0.0)
            target = str(pipe.to_node)
            arrivals_by_node[target] = arrivals_by_node.get(target, 0.0) + volume
            in_transit[pipe.id] -= volume

        requested: dict[str, float] = {}
        transported: dict[str, float] = {}
        excess: dict[str, float] = {}
        nodes: dict[str, NodeState] = {}
        discharged = 0.0
        for node in self._nodes:
            incoming = arrivals_by_node.get(node, 0.0) + inflows.get(node, 0.0) * seconds
            incoming_rate = incoming / seconds
            if node in self._sinks:
                discharged += incoming
            else:
                stored[node] += incoming
                outlets = self._outgoing.get(node)
                if outlets:
                    capacities = self._capacities[node]
                    shares = split_flow(stored[node], capacities)
                    requests = split_flow(incoming_rate, capacities)
                    for pipe, share, request in zip(outlets, shares, requests):
                        shipped, retained = split_capacity(share, pipe.qmax * seconds)
                        requested[pipe.id] = request
                        transported[pipe.id] = shipped / seconds
                        excess[pipe.id] = retained
                        queues[pipe.id].put(shipped)
                        in_transit[pipe.id] += shipped
                    stored[node] = math.fsum(excess[pipe.id] for pipe in outlets)

            nodes[node] = self._node_state(node, incoming_rate, stored[node])

        return Snapshot(
            step=step,
            time_min=step * self._step_min,
            pipes={
                pipe.id: PipeState.from_flow(
                    pipe.id,
                    requested.get(pipe.id, 0.0),
                    pipe.qmax,
                    excess=excess.get(pipe.id, 0.0),
                    transported_m3_s=transported.get(pipe.id, 0.0),
                    in_transit_m3=in_transit[pipe.id],
                    arrived_m3=arrived.get(pipe.id, 0.0),
                )
                for pipe in self._pipes
            },
            nodes=nodes,
            rainfall_m3=math.fsum(inflows.values()) * seconds,
            discharged_m3=discharged,
        )

    def _node_state(self, node: str, inflow: float, stored: float) -> NodeState:
        return NodeState(
            node_id=node, inflow=inflow, stored=stored,
            is_source=node in self._sources, is_sink=node in self._sinks,
        )


def simulate(
    dataset: DatasetLike,
    scenario: str | ScenarioLike,
    params: ParamsLike,
    *,
    velocity_m_s: float = REFERENCE_VELOCITY_M_S,
    queue_factory: Callable[[], QueueLike] | None = None,
    history_factory: Callable[[], SimulationHistory] | None = None,
    graph: DirectedGraph | None = None,
) -> SimulationHistory:
    """Atajo: ``Simulator(dataset, params).run(scenario)``."""
    return Simulator(
        dataset,
        params,
        velocity_m_s=velocity_m_s,
        queue_factory=queue_factory,
        history_factory=history_factory,
        graph=graph,
    ).run(scenario)
