"""Flujo máximo teórico y corte mínimo para la red de alcantarillado."""

from dataclasses import dataclass
from math import fsum, inf

from bicentenario.model.graph.directed_graph import DirectedGraph
from bicentenario.model.structures.queue import Queue


@dataclass(frozen=True)
class MaxFlowResult:
    """Caudal total, caudal por tubería y un corte mínimo de la red."""

    total_m3_s: float
    pipe_flows_m3_s: dict[str, float]
    min_cut_pipe_ids: tuple[str, ...]


@dataclass
class _ResidualEdge:
    target: int
    reverse_index: int
    remaining: float


def _add_edge(
    adjacency: list[list[_ResidualEdge]], origin: int, target: int, capacity: float
) -> _ResidualEdge:
    forward = _ResidualEdge(target, len(adjacency[target]), capacity)
    reverse = _ResidualEdge(origin, len(adjacency[origin]), 0.0)
    adjacency[origin].append(forward)
    adjacency[target].append(reverse)
    return reverse


def _bfs(
    adjacency: list[list[_ResidualEdge]], source: int, sink: int
) -> dict[int, tuple[int, _ResidualEdge] | None]:
    parents: dict[int, tuple[int, _ResidualEdge] | None] = {source: None}
    queue = Queue([source])
    while not queue.is_empty():
        origin = queue.dequeue()
        for edge in adjacency[origin]:
            if edge.remaining <= 0 or edge.target in parents:
                continue
            parents[edge.target] = (origin, edge)
            if edge.target == sink:
                return parents
            queue.enqueue(edge.target)
    return parents


def max_flow(graph: DirectedGraph, *, capacities: dict[str, float] | None = None) -> MaxFlowResult:
    """Aplica Edmonds–Karp a todas las fuentes y sumideros del grafo.

    Las capacidades se copian a la red residual. Cada tubería conserva su
    propia pareja de aristas residuales, aunque comparta extremos con otra.
    """
    node_index = {node: index for index, node in enumerate(graph.node_ids())}
    source = len(node_index)
    sink = source + 1
    adjacency: list[list[_ResidualEdge]] = [[] for _ in range(sink + 1)]
    pipes = graph.pipes()
    overrides = capacities or {}
    capacity_by_pipe = {pipe.id: overrides.get(pipe.id, pipe.qmax) for pipe in pipes}
    reverse_by_pipe = {}
    for pipe in pipes:
        if pipe.from_node != pipe.to_node:
            reverse_by_pipe[pipe.id] = _add_edge(
                adjacency, node_index[pipe.from_node], node_index[pipe.to_node],
                capacity_by_pipe[pipe.id],
            )

    # Los enlaces artificiales dejan que la red física determine el límite.
    for node in graph.sources():
        _add_edge(adjacency, source, node_index[node], inf)
    for node in graph.sinks():
        _add_edge(adjacency, node_index[node], sink, inf)

    increases = []
    while True:
        parents = _bfs(adjacency, source, sink)
        if sink not in parents:
            break
        path = []
        predecessor = parents[sink]
        while predecessor is not None:
            origin, edge = predecessor
            path.append(edge)
            predecessor = parents[origin]
        amount = min(edge.remaining for edge in path)
        for edge in path:
            edge.remaining -= amount
            adjacency[edge.target][edge.reverse_index].remaining += amount
        increases.append(amount)

    pipe_flows = {
        pipe.id: reverse_by_pipe[pipe.id].remaining if pipe.id in reverse_by_pipe else 0.0
        for pipe in pipes
    }
    cut = tuple(
        pipe.id for pipe in pipes
        if capacity_by_pipe[pipe.id] > 0
        and node_index[pipe.from_node] in parents
        and node_index[pipe.to_node] not in parents
    )
    return MaxFlowResult(fsum(increases), pipe_flows, cut)
