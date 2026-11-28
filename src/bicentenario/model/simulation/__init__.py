"""Simulación de la red de alcantarillado (Parte B).

Punto de entrada: ``Simulator(dataset, params).run(scenario_id)``.
Supuestos del modelo en ``docs/supuestos.md`` (S1–S12).
"""

from __future__ import annotations

from bicentenario.model.simulation.rational_method import (
    RATIONAL_COEFFICIENT,
    compute_inflows,
    distribute_basin_flow,
    rational_flow,
    source_capacity_weights,
)
from bicentenario.model.simulation.rules import (
    MIN_TRANSIT_STEPS,
    REFERENCE_VELOCITY_M_S,
    SECONDS_PER_MINUTE,
    route_with_storage,
    split_capacity,
    split_flow,
    transit_steps,
    utilization_pct,
)
from bicentenario.model.simulation.simulator import QueueLike, Simulator, simulate
from bicentenario.model.simulation.snapshot import (
    DoublyLinkedListLike,
    NodeState,
    PipeState,
    SimulationHistory,
    Snapshot,
)

__all__ = [
    "MIN_TRANSIT_STEPS",
    "RATIONAL_COEFFICIENT",
    "REFERENCE_VELOCITY_M_S",
    "SECONDS_PER_MINUTE",
    "DoublyLinkedListLike",
    "NodeState",
    "PipeState",
    "QueueLike",
    "SimulationHistory",
    "Simulator",
    "Snapshot",
    "compute_inflows",
    "distribute_basin_flow",
    "rational_flow",
    "route_with_storage",
    "simulate",
    "source_capacity_weights",
    "split_capacity",
    "split_flow",
    "transit_steps",
    "utilization_pct",
]
