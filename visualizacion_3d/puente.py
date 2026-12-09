"""Entrada JSON para Unity y Blender. No requiere abrir Tkinter."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT / "src"))
    from hidraulica_provisional import crear_proveedor
else:
    from .hidraulica_provisional import crear_proveedor

from bicentenario.controller.app_controller import AppController
from bicentenario.errors import BicentenarioError
from bicentenario.io.validators import validate_simulation_params
from bicentenario.view.color_scale import legend_entries


def point(xy):
    x, y = xy
    return {"x": (x - 0.5) * 84, "y": -1.7, "z": (y - 0.5) * 48}


def network(app):
    dataset = app.dataset
    pipes = []
    for pipe in dataset.pipes:
        edge = (pipe.from_node, pipe.to_node)
        path = [app.layout[edge[0]], *app.paths.get(edge, ()), app.layout[edge[1]]]
        pipes.append({**asdict(pipe), "points": [point(xy) for xy in path]})
    return {
        "schema": 1,
        "provisional": True,
        "nodes": [
            {"id": node, **point(xy), "source": node in dataset.sources,
             "sink": node in dataset.sinks}
            for node, xy in app.layout.items()
        ],
        "pipes": pipes,
        "scenarios": [asdict(scenario) for scenario in dataset.scenarios],
        "legend": [
            {"range": interval, "label": label, "color": color}
            for interval, _, label, color in legend_entries()
        ],
        "warnings": app.report.format(),
    }


def run_history(app, scenario, params):
    app.run_simulation(scenario, params)
    return serialize_run(app)


def serialize_run(app):
    run = app.last_run
    read_hydraulics = crear_proveedor(app.dataset, run.params.step_min)
    frames = []
    for snapshot in run.history:
        pipes, nodes = read_hydraulics(snapshot)
        frames.append({"time_min": snapshot.time_min, "pipes": pipes, "nodes": nodes})
    return {
        "scenario": asdict(run.scenario),
        "discharge_peak": asdict(app.last_discharge_peak()),
        "frames": frames,
    }


def viewer_session(app, step=0, selected=None, color_mode="transported"):
    run = app.last_run
    return {
        "network": network(app),
        "has_run": run is not None,
        "run": serialize_run(app) if run is not None else None,
        "dataset": app.dataset.origin,
        "duration": str(run.params.duration_min) if run is not None else "",
        "interval": str(run.params.step_min) if run is not None else "",
        "step": step,
        "selected": selected,
        "color_mode": color_mode,
    }


def execute(args):
    app = AppController()
    app.load(args.dataset).raise_if_errors()
    if args.action == "load":
        return network(app)
    if args.action == "max-flow-intervention":
        result = app.max_flow_with_capacity(args.pipe, args.capacity)
        return {"total_m3_s": result.total_m3_s, "cut_ids": result.min_cut_pipe_ids}
    if args.action == "max-flow":
        result = app.calculate_max_flow()
        cut = set(result.min_cut_pipe_ids)
        return {
            "total_m3_s": result.total_m3_s,
            "rows": [
                {"id": pipe.id, "flow_m3_s": result.pipe_flows_m3_s[pipe.id],
                 "in_cut": pipe.id in cut}
                for pipe in app.graph.pipes()
            ],
        }
    params = validate_simulation_params(args.duration, args.interval)
    if args.action == "compare":
        result = app.compare_scenarios(args.scenario, args.other, params)
        return {"summary": result.summary(), "rows": [asdict(row) for row in result.per_pipe]}
    if args.action == "report":
        app.run_simulation(args.scenario, params)
        if args.compare_a and args.compare_b and args.scenario in (args.compare_a, args.compare_b):
            app.compare_scenarios(args.compare_a, args.compare_b, params)
        folder, _ = app.export_report(args.output_folder)
        return {"summary": f"Reporte guardado en {folder}"}
    if params.n_steps > 2000 or params.n_steps * (len(app.dataset.pipes) + len(app.layout)) > 250_000:
        raise ValueError("El historial 3D es demasiado grande. Aumente el intervalo o reduzca la duración.")
    return run_history(app, args.scenario, params)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("load", "run", "compare", "report", "max-flow", "max-flow-intervention"))
    parser.add_argument("--dataset", default=str(ROOT / "data/DataSetBicentenario.xlsx"))
    parser.add_argument("--scenario", default="2")
    parser.add_argument("--other", default="5")
    parser.add_argument("--duration", default="60")
    parser.add_argument("--interval", default="1")
    parser.add_argument("--output-folder")
    parser.add_argument("--compare-a")
    parser.add_argument("--compare-b")
    parser.add_argument("--pipe", default="")
    parser.add_argument("--capacity", default="")
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args(argv)
    status = 0
    try:
        result = execute(args)
        payload = json.dumps(result, ensure_ascii=True, allow_nan=False)
    except (BicentenarioError, OSError, ValueError, TypeError) as exc:
        payload = json.dumps({"error": str(exc)}, ensure_ascii=True)
        status = 1
    if args.output_json is None:
        print(payload)
    else:
        args.output_json.write_text(payload, encoding="utf-8")
    return status


if __name__ == "__main__":
    sys.exit(main())
