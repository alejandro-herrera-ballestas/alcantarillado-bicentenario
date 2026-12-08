"""Exportador TXT/CSV del reporte de resultados (RF12, Parte A).

No importa Tkinter ni controladores: solo recibe el historial (de Persona B),
el grafo/dataset (de Persona C) y los resultados calculados por los algoritmos
de la Parte A. Así se puede llamar tanto desde la interfaz como desde una
prueba o un script.
"""

from __future__ import annotations

import csv
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from bicentenario.model.algorithms.critical_pipes import critical_pipes
from bicentenario.model.algorithms.mass_balance import MassBalanceReport
from bicentenario.model.algorithms.scenario_comparison import ScenarioComparison, ScenarioVolumes, scenario_volumes
from bicentenario.model.ordering import natural_key
from bicentenario.model.simulation.rules import utilization_pct

__all__ = ["write_csv_report", "write_report"]


def _snapshots(history: object) -> list[object]:
    snapshots = list(history)  # type: ignore[arg-type]
    if not snapshots and hasattr(history, "get_at"):
        snapshots = [history.get_at(i) for i in range(len(history))]  # type: ignore[arg-type]
    return snapshots


def _pipe_pct(state: object) -> float:
    attribute = getattr(state, "utilization_pct", None)
    return float(attribute if attribute is not None else state)


def _capacities(graph, dataset=None) -> dict[str, float]:
    pipes = graph.pipes() if graph is not None else getattr(dataset, "pipes", ())
    return {pipe.id: pipe.qmax for pipe in pipes}


def _transported_pct(frame, pipe_id: str, capacity: float | None) -> float | None:
    if capacity is None or getattr(frame, "rainfall_m3", None) is None:
        return None
    state = frame.pipes.get(pipe_id)
    transported = getattr(state, "transported_m3_s", None)
    return utilization_pct(transported, capacity) if transported is not None else None


def _scenario_text(scenario: Any) -> str:
    if scenario is None:
        return "No especificado"
    if isinstance(scenario, str):
        return scenario
    identifier = getattr(scenario, "id", "?")
    intensity = getattr(scenario, "intensity_mm_h", None)
    condition = getattr(scenario, "condition", "")
    text = f"{identifier} — {condition or 'Escenario'}"
    if intensity is not None:
        text += f" ({float(intensity):g} mm/h)"
    return text


def _critical_rows(history: object, critical: Any) -> list[Any]:
    if critical is None:
        return critical_pipes(history)
    return list(critical)


_VOLUME_FIELDS = (
    ("lluvia_acumulada_m3", "Lluvia acumulada", "rainfall_m3"),
    ("descargado_m3", "Descargado", "discharged_m3"),
    ("retenido_en_pozos_m3", "Retenido en pozos", "stored_m3"),
    ("en_transito_m3", "En tránsito", "in_transit_m3"),
)


def _capacity_reached(row) -> bool:
    return math.isclose(row.max_utilization_pct, 100.0, rel_tol=0.0, abs_tol=1e-9)


def _volume_values(volumes: ScenarioVolumes):
    return [getattr(volumes, field) for _, _, field in _VOLUME_FIELDS]


def _format_measure(value) -> str:
    return "" if value is None else f"{value:.9f}"


def write_report(
    path: str | Path,
    *,
    history: object,
    graph: object | None = None,
    dataset: object | None = None,
    scenario: Any = None,
    params: Any = None,
    critical: Any = None,
    comparison: ScenarioComparison | None = None,
    balance: MassBalanceReport | None = None,
    title: str = "Reporte de simulación — Ciudad Bicentenario",
) -> Path:
    """Escribe un reporte de texto y devuelve la ruta creada.

    Todos los argumentos excepto ``history`` son opcionales: el reporte se
    puede generar con solo el historial de la simulación.
    """
    if history is None:
        raise ValueError("Se necesita el historial de la simulación.")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)

    snapshots = _snapshots(history)
    rows = _critical_rows(history, critical)
    overloaded = [row for row in rows if getattr(row, "overloaded", False)]
    pipe_count = max((len(getattr(s, "pipes", {})) for s in snapshots), default=0)
    auto_critical = critical is None
    frames = {getattr(frame, "step", n): frame for n, frame in enumerate(snapshots)}
    capacities = _capacities(graph, dataset)

    lines = [
        "=" * 72,
        title,
        "=" * 72,
        "",
        f"Escenario: {_scenario_text(scenario)}",
    ]
    if params is not None:
        duration = getattr(params, "duration_min", None)
        step = getattr(params, "step_min", None)
        steps = getattr(params, "n_steps", None)
        if duration is not None and step is not None:
            lines.append(f"Duración: {duration:g} min · Intervalo: {step:g} min")
        if steps is not None:
            lines.append(f"Pasos simulados: {steps}")
    if dataset is not None:
        origin = getattr(dataset, "origin", "")
        if origin:
            lines.append(f"Origen de los datos: {origin}")

    lines += [
        f"Instantes registrados: {len(snapshots)}",
        f"Tuberías en la red: {pipe_count}",
        "",
        "-" * 72,
        "TUBERÍAS CRÍTICAS (por demanda máxima)",
        "-" * 72,
        "Los dos porcentajes se muestran en el instante del pico de demanda.",
        f"{'Tubería':<10}{'Demanda %':>11}{'Uso transp. %':>15}{'Paso':>7}{'Minuto':>9}  Nivel",
    ]
    if rows:
        for row in rows:
            frame = frames.get(row.peak_step)
            transported = _transported_pct(frame, row.pipe_id, capacities.get(row.pipe_id))
            use = "—" if transported is None else f"{transported:.2f}"
            lines.append(
                f"{str(getattr(row, 'pipe_id', '?')):<10}"
                f"{float(getattr(row, 'max_utilization_pct', 0.0)):>11.2f}"
                f"{use:>15}"
                f"{int(getattr(row, 'peak_step', 0)):>7}"
                f"{getattr(frame, 'time_min', float(row.peak_step)):>9.2f}  {row.label}"
            )
    else:
        lines.append("(sin datos)")
    if auto_critical:
        lines.append("Clasificación: 0–25 verde, >25–50 amarillo, >50–75 naranja, "
                     ">75–100 rojo, >100 rojo oscuro.")

    lines += [
        "",
        "-" * 72,
        "SOBRECARGA",
        "-" * 72,
        f"Tuberías cuya demanda superó el 100 % de su capacidad: {len(overloaded)}",
        f"Tuberías cuya demanda máxima fue 100 %: {sum(_capacity_reached(row) for row in rows)}",
    ]
    if overloaded:
        lines.append("IDs: " + ", ".join(
            sorted((str(getattr(row, "pipe_id")) for row in overloaded), key=natural_key)
        ))

    volumes = scenario_volumes(snapshots)
    if volumes is not None:
        lines += ["", "-" * 72, "VOLUMEN DE AGUA (m³)", "-" * 72]
        for (_, label, _), value in zip(_VOLUME_FIELDS, _volume_values(volumes)):
            lines.append(f"{label}: {value:.6f}")

    if balance is not None:
        lines += ["", "-" * 72, "BALANCE DE MASA", "-" * 72, balance.summary()]
        for issue in balance.issues[:20]:
            lines.append(f"  {issue}")
        if len(balance.issues) > 20:
            lines.append(f"  … y {len(balance.issues) - 20} incidencia(s) más.")

    if comparison is not None:
        lines += [
            "", "-" * 72, "COMPARACIÓN DE ESCENARIOS", "-" * 72,
            "La comparación por tubería corresponde a la demanda máxima.",
            comparison.summary(),
        ]
        if comparison.volumes_a is not None and comparison.volumes_b is not None:
            for (_, label, _), a, b in zip(
                _VOLUME_FIELDS, _volume_values(comparison.volumes_a), _volume_values(comparison.volumes_b)
            ):
                lines.append(f"  {label}: {a:.6f} → {b:.6f} m³ (B − A: {b - a:+.6f})")
        for row in comparison.per_pipe[:15]:
            lines.append(
                f"  {row.pipe_id:<8} {row.a_pct:8.2f} % → {row.b_pct:8.2f} % "
                f"({row.delta_pct:+8.2f} pp)"
            )
        if len(comparison.per_pipe) > 15:
            lines.append(f"  … y {len(comparison.per_pipe) - 15} tubería(s) más "
                         "(listado completo en comparacion_escenarios.csv).")

    lines += ["", "=" * 72, "Fin del reporte.", ""]
    destination.write_text("\n".join(lines), encoding="utf-8")
    return destination


def write_csv_report(
    out_dir: str | Path,
    *,
    history: object,
    scenario: Any = None,
    critical: Any = None,
    comparison: ScenarioComparison | None = None,
    include_history: bool = True,
    graph: object | None = None,
) -> list[Path]:
    """Escribe CSVs separados y devuelve las rutas creadas, en orden fijo.

    Archivos: ``resumen.csv``, ``tuberias_criticas.csv``,
    ``comparacion_escenarios.csv`` (si hay comparación) y
    ``historial_utilizacion.csv`` (si ``include_history``).
    """
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    snapshots = _snapshots(history)
    rows = _critical_rows(history, critical)

    frames = {getattr(frame, "step", n): frame for n, frame in enumerate(snapshots)}
    volumes = scenario_volumes(snapshots)
    capacities = _capacities(graph)

    summary_path = folder / "resumen.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["indicador", "valor"])
        writer.writerow(["escenario", _scenario_text(scenario)])
        writer.writerow(["instantes_registrados", len(snapshots)])
        writer.writerow(["tuberias_criticas", len(rows)])
        writer.writerow([
            "tuberias_sobrecapacidad",
            sum(1 for row in rows if getattr(row, "overloaded", False)),
        ])
        writer.writerow(["tuberias_maximo_100_pct", sum(_capacity_reached(row) for row in rows)])
        if volumes is not None:
            for (key, _, _), value in zip(_VOLUME_FIELDS, _volume_values(volumes)):
                writer.writerow([key, _format_measure(value)])
    written.append(summary_path)

    critical_path = folder / "tuberias_criticas.csv"
    with critical_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "pipe_id", "max_utilizacion_pct", "peak_step", "sobrecargada", "nivel", "minuto_pico", "estado",
            "demanda_max_pct", "utilizacion_transportada_en_pico_demanda_pct",
        ])
        for row in sorted(rows, key=lambda item: natural_key(getattr(item, "pipe_id", ""))):
            demand = f"{row.max_utilization_pct:.6f}"
            frame = frames.get(row.peak_step)
            transported = _transported_pct(frame, row.pipe_id, capacities.get(row.pipe_id))
            writer.writerow([
                getattr(row, "pipe_id", ""),
                demand,
                int(getattr(row, "peak_step", 0)),
                "si" if getattr(row, "overloaded", False) else "no",
                getattr(row, "level", ""),
                _format_measure(getattr(frame, "time_min", None)),
                row.label,
                demand,
                _format_measure(transported),
            ])
    written.append(critical_path)

    if comparison is not None:
        comparison_path = folder / "comparacion_escenarios.csv"
        with comparison_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow(["pipe_id", "a_pct", "b_pct", "delta_pct"])
            for pipe_id, a_pct, b_pct, delta_pct in comparison.to_rows():
                writer.writerow([
                    pipe_id, f"{a_pct:.6f}", f"{b_pct:.6f}", f"{delta_pct:.6f}"
                ])
        written.append(comparison_path)
        if comparison.volumes_a is not None and comparison.volumes_b is not None:
            volumes_path = folder / "volumenes_escenarios.csv"
            with volumes_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["indicador", "unidad", comparison.name_a, comparison.name_b, "diferencia_b_menos_a"])
                for (key, _, _), a, b in zip(
                    _VOLUME_FIELDS, _volume_values(comparison.volumes_a), _volume_values(comparison.volumes_b)
                ):
                    writer.writerow([key, "m³", _format_measure(a), _format_measure(b), _format_measure(b - a)])
            written.append(volumes_path)

    if include_history:
        history_path = folder / "historial_utilizacion.csv"
        with history_path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            writer.writerow([
                "paso", "tiempo_min", "pipe_id", "utilizacion_pct",
                "caudal_solicitado_m3_s", "caudal_transportado_m3_s", "capacidad_m3_s",
                "volumen_en_transito_m3", "volumen_retenido_atribuido_m3",
                "demanda_pct", "utilizacion_transportada_pct",
            ])
            for snapshot in snapshots:
                step = int(getattr(snapshot, "step", 0))
                time_min = float(getattr(snapshot, "time_min", step))
                pipes: Mapping[str, object] = getattr(snapshot, "pipes", {})  # type: ignore[assignment]
                has_volumes = getattr(snapshot, "rainfall_m3", None) is not None
                for pipe_id in sorted(pipes, key=natural_key):
                    state = pipes[pipe_id]
                    demand = f"{_pipe_pct(state):.6f}"
                    capacity = capacities.get(pipe_id)
                    writer.writerow([
                        step, f"{time_min:.6f}", pipe_id, demand,
                        _format_measure(getattr(state, "requested_m3_s", getattr(state, "flow", None))),
                        _format_measure(state.transported_m3_s if has_volumes else None),
                        _format_measure(capacity),
                        _format_measure(state.in_transit_m3 if has_volumes else None),
                        _format_measure(state.excess if has_volumes else None),
                        demand,
                        _format_measure(_transported_pct(snapshot, pipe_id, capacity)),
                    ])
        written.append(history_path)

    return written
