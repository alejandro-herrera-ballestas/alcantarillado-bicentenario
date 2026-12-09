"""Adaptador temporal. Reemplazar crear_proveedor al exponer niveles reales."""

from math import exp, sqrt


def crear_proveedor(dataset, step_min):
    """Devuelve un lector secuencial de snapshots con estados visuales estimados."""
    levels = dict.fromkeys((pipe.id for pipe in dataset.pipes), 0.0)
    alpha = 1 - exp(-step_min / 3.0)

    def read(snapshot):
        nodes = []
        for node in snapshot.nodes.values():
            # Índice visual, sin interpretación volumétrica.
            index = max(0.0, node.stored) * step_min / 2.0
            nodes.append({
                "id": node.node_id,
                "depth_fraction": min(1.0, index),
                "spill_strength": min(1.0, max(0.0, (index - 1.0) / 3.0)),
            })

        pipes = []
        for pipe in dataset.pipes:
            state = snapshot.pipes[pipe.id]
            # Transición visual monotónica hacia un nivel normalizado de demostración.
            target = sqrt(min(1.0, max(0.0, state.utilization_pct / 100)))
            levels[pipe.id] += alpha * (target - levels[pipe.id])
            pipes.append({
                "id": pipe.id,
                "utilization": state.utilization_pct,
                "offered_m3_s": state.flow,
                "transported_m3_s": state.transported_m3_s,
                "transported_utilization": state.transported_utilization_pct(pipe.qmax),
                "depth_fraction": levels[pipe.id],
                # Escala visual del exceso instantáneo respecto de la capacidad.
                "spill_strength": min(1.0, max(0.0, (state.flow - pipe.qmax) / pipe.qmax)),
            })
        return pipes, nodes

    return read
