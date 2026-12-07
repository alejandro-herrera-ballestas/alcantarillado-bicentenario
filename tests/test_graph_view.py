"""Pruebas del área del grafo: vista (zoom y desplazamiento), dibujo, clics y minimapa.

No abren ninguna ventana: usan un lienzo falso (``FakeCanvas``) que imita lo que
``GraphCanvas`` necesita de ``tkinter.Canvas``. Así prueban el comportamiento visual
(qué se dibuja, dónde, con qué color) sin depender de Tkinter.
"""

from __future__ import annotations

import math
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bicentenario.view import palette
from bicentenario.view.color_scale import LEVELS, NO_DATA_COLOR, classify  # noqa: E402
from bicentenario.view.graph_canvas import GraphCanvas  # noqa: E402
from bicentenario.view.minimap import MiniMap  # noqa: E402
from bicentenario.view.viewport import Viewport  # noqa: E402

DATA = ROOT / "data" / "DataSetBicentenario.xlsx"


class FakeCanvas:
    """Imita lo necesario de ``tkinter.Canvas``. El orden de ``items`` es el orden de apilado."""

    def __init__(self, width: int = 1000, height: int = 440):
        self.width, self.height = width, height
        self.items: list[dict] = []
        self.bindings: dict = {}
        self.cursor = ""
        self.focused = False
        self._next_id = 0

    # -- API que usan GraphCanvas y MiniMap
    def bind(self, sequence, func):
        self.bindings[sequence] = func

    def winfo_width(self):
        return self.width

    def winfo_height(self):
        return self.height

    def focus_set(self):
        self.focused = True

    def configure(self, **options):
        if "cursor" in options:
            self.cursor = options["cursor"]

    def create_line(self, *coords, **options):
        return self._add("line", coords, options)

    def create_oval(self, *coords, **options):
        return self._add("oval", coords, options)

    def create_rectangle(self, *coords, **options):
        return self._add("rectangle", coords, options)

    def create_text(self, x, y, **options):
        return self._add("text", (x, y), options)

    def delete(self, tag_or_id):
        if tag_or_id == "all":
            self.items = []
        else:
            self.items = [i for i in self.items if not self._matches(i, tag_or_id)]

    def itemconfigure(self, tag_or_id, **options):
        for item in self.items:
            if self._matches(item, tag_or_id):
                item["options"].update(options)

    def move(self, tag_or_id, dx, dy):
        for item in self.items:
            if self._matches(item, tag_or_id):
                item["coords"] = tuple(v + (dx if k % 2 == 0 else dy) for k, v in enumerate(item["coords"]))

    def tag_lower(self, tag, below=None):
        lowered = [i for i in self.items if tag in i["tags"]]
        rest = [i for i in self.items if tag not in i["tags"]]
        if below is not None:
            spot = next((k for k, i in enumerate(rest) if below in i["tags"]), None)
            if spot is not None:
                self.items = rest[:spot] + lowered + rest[spot:]
                return
        self.items = lowered + rest

    def find_overlapping(self, x1, y1, x2, y2):
        """Como Tk: una línea cuenta solo si su trazo toca el rectángulo; lo demás, por su caja."""
        found = []
        for item in self.items:
            xs, ys = item["coords"][0::2], item["coords"][1::2]
            if item["kind"] == "line":
                width = float(item["options"].get("width", 1)) / 2
                points = list(zip(xs, ys))
                hit = any(_segment_hits_rect(a, b, x1 - width, y1 - width, x2 + width, y2 + width)
                          for a, b in zip(points, points[1:]))
            else:
                hit = min(xs) <= x2 and max(xs) >= x1 and min(ys) <= y2 and max(ys) >= y1
            if hit:
                found.append(item["id"])
        return tuple(found)

    def gettags(self, item_id):
        return next(i["tags"] for i in self.items if i["id"] == item_id)

    # -- ayudas para las pruebas
    def with_tag(self, tag):
        return [i for i in self.items if tag in i["tags"]]

    def fire(self, sequence, x=0, y=0, delta=0):
        self.bindings[sequence](SimpleNamespace(x=x, y=y, delta=delta))

    def click(self, x, y):
        self.fire("<ButtonPress-1>", x, y)
        self.fire("<ButtonRelease-1>", x, y)

    def resize(self, width=None, height=None):
        self.width, self.height = width or self.width, height or self.height
        self.bindings["<Configure>"](None)

    def _add(self, kind, coords, options):
        self._next_id += 1
        options = dict(options)
        tags = options.pop("tags", ())
        tags = (tags,) if isinstance(tags, str) else tuple(tags)
        self.items.append({"id": self._next_id, "kind": kind, "coords": tuple(coords),
                           "options": options, "tags": tags})
        return self._next_id

    @staticmethod
    def _matches(item, tag_or_id):
        return tag_or_id == "all" or item["id"] == tag_or_id or tag_or_id in item["tags"]


def _segment_hits_rect(a, b, x1, y1, x2, y2):
    """¿El segmento a-b toca el rectángulo? (recorte de Liang-Barsky)."""
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, ax - x1), (dx, x2 - ax), (-dy, ay - y1), (dy, y2 - ay)):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            t0 = max(t0, t)
        else:
            t1 = min(t1, t)
        if t0 > t1:
            return False
    return True


def centre(item):
    xs, ys = item["coords"][0::2], item["coords"][1::2]
    return (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2


PIPES = [SimpleNamespace(id=f"P{i}", from_node=a, to_node=b)
         for i, (a, b) in enumerate([("1", "2"), ("2", "3"), ("1", "3")], start=1)]
LAYOUT = {"1": (0.0, 0.25), "2": (0.5, 0.75), "3": (1.0, 0.5)}
PATHS = {("1", "3"): [(0.5, 0.1)]}          # P3 pasa por un punto intermedio


def small_network():
    canvas = FakeCanvas()
    events, selected = [], []
    graph = GraphCanvas(canvas, on_pipe_selected=selected.append)
    graph.add_listener(events.append)
    graph.set_network(LAYOUT, PIPES, sources=["1"], sinks=["3"], paths=PATHS)
    return canvas, graph, events, selected


def pipe_midpoint(canvas, pipe_index):
    """Un punto sobre la tubería (el centro de su primer tramo)."""
    coords = canvas.with_tag(f"pipe:{pipe_index}")[0]["coords"]
    return (coords[0] + coords[2]) / 2, (coords[1] + coords[3]) / 2


def test_palette_is_exactly_the_one_requested():
    assert (palette.MINT, palette.AQUA, palette.SKY, palette.SAPPHIRE, palette.NAVY) == (
        "#E3F6F5", "#A7E0DB", "#5FB0C9", "#3E6D9C", "#2A2F63")


def test_status_colors_and_thresholds_are_untouched_by_the_theme():
    """Los 5 colores de utilización los fija la guía: la paleta no los puede reemplazar."""
    assert [(lv.upper, lv.color) for lv in LEVELS] == [
        (25, "#2E9E44"), (50, "#F2C811"), (75, "#F28C28"), (100, "#D62728"), (None, "#7A0B0B")]
    for pct, key in ((0, "low"), (25, "low"), (25.01, "moderate"), (50, "moderate"), (75, "high"),
                     (100, "near"), (100.01, "exceeded"), (5000, "exceeded")):
        assert classify(pct).key == key
    theme_colors = {palette.MINT, palette.AQUA, palette.SKY, palette.SAPPHIRE, palette.NAVY}
    assert not theme_colors & {lv.color for lv in LEVELS}
    assert NO_DATA_COLOR == palette.SKY


def test_view_logic_does_not_need_tkinter():
    """graph_layout, graph_canvas, minimap, viewport, color_scale y palette son Python puro;
    el controlador los importa, así que no deben arrastrar tkinter."""
    code = ("import sys; "
            "import bicentenario.view.graph_canvas, bicentenario.view.minimap, bicentenario.view.viewport, "
            "bicentenario.view.color_scale, bicentenario.view.palette, bicentenario.view.graph_layout, "
            "bicentenario.controller.app_controller; "
            "assert 'tkinter' not in sys.modules, 'se importó tkinter'")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                            env={"PYTHONPATH": str(ROOT / "src"), "PATH": ""}, cwd=str(ROOT))
    assert result.returncode == 0, result.stderr


def test_fit_shows_the_whole_plane_centered():
    view = Viewport(2000, 800, 1000, 500)
    x0, y0 = view.to_screen(0, 0)
    x1, y1 = view.to_screen(2000, 800)
    assert 0 <= x0 < x1 <= 1000 and 0 <= y0 < y1 <= 500
    assert view.zoom == pytest.approx(view.fit_zoom()) and view.zoom_percent() == pytest.approx(100)
    assert (x0 + x1) / 2 == pytest.approx(500) and (y0 + y1) / 2 == pytest.approx(250)


def test_zoom_keeps_the_point_under_the_cursor_still():
    view = Viewport(2000, 800, 1000, 500)
    before = view.to_world(300, 200)
    assert view.zoom_at(300, 200, 2.0)
    assert view.to_world(300, 200) == pytest.approx(before)
    assert view.zoom_percent() == pytest.approx(200)


def test_zoom_has_limits():
    view = Viewport(2000, 800, 1000, 500)
    assert not view.zoom_at(500, 250, 0.5)              # no se aleja más que «Ajustar»
    for _ in range(40):
        view.zoom_at(500, 250, 1.5)
    assert view.zoom == pytest.approx(Viewport.MAX_ZOOM)
    assert not view.zoom_at(500, 250, 2.0)


def test_cannot_pan_when_everything_fits_and_cannot_lose_the_plane_when_zoomed():
    view = Viewport(2000, 800, 1000, 500)
    assert view.pan_by(300, -200) == (0.0, 0.0)
    view.zoom_at(500, 250, 3.0)
    view.pan_by(10_000, 10_000)                          # tanto como se pueda hacia la derecha/abajo
    assert view.tx == pytest.approx(Viewport.SLACK) and view.ty == pytest.approx(Viewport.SLACK)
    view.pan_by(-100_000, -100_000)
    assert view.tx == pytest.approx(view.view_w - view.world_w * view.zoom - Viewport.SLACK)
    assert view.ty == pytest.approx(view.view_h - view.world_h * view.zoom - Viewport.SLACK)


def test_scroll_fractions_follow_the_view():
    view = Viewport(2000, 800, 1000, 500)
    assert view.scroll_fractions("x") == (0.0, 1.0) and view.scroll_fractions("y") == (0.0, 1.0)
    view.zoom_at(500, 250, 3.0)
    first, last = view.scroll_fractions("x")
    assert 0.0 <= first < last <= 1.0 and last - first < 1.0
    view.pan_by(-200, 0)                                 # el dibujo se mueve a la izquierda: se ve más a la derecha
    assert view.scroll_fractions("x")[0] > first
    view.scroll_to_fraction("x", 0.0)
    assert view.scroll_fractions("x")[0] == pytest.approx(0.0)
    view.scroll_to_fraction("x", 1.0)
    assert view.scroll_fractions("x")[1] == pytest.approx(1.0)
    with pytest.raises(ValueError):
        view.scroll_fractions("z")


def test_center_on_and_visible_rect():
    view = Viewport(2000, 800, 1000, 500)
    view.zoom_at(500, 250, 3.0)
    view.center_on(1000, 400)
    x0, y0, x1, y1 = view.visible_world_rect()
    assert (x0 + x1) / 2 == pytest.approx(1000) and (y0 + y1) / 2 == pytest.approx(400)


def test_draws_sheet_grid_pipes_and_nodes():
    canvas, graph, _, _ = small_network()
    assert len(canvas.with_tag("sheet")) == 1
    assert len(canvas.with_tag("grid")) > 10
    assert {i["options"]["fill"] for i in canvas.with_tag("grid")} == {palette.GRID_MINOR, palette.GRID_MAJOR}
    assert len(canvas.with_tag("pipe")) == 3
    nodes = [i for i in canvas.with_tag("node") if i["kind"] in ("oval", "rectangle")]
    assert len(nodes) == 3
    sink = next(i for i in nodes if i["kind"] == "rectangle")
    source = next(i for i in nodes if i["kind"] == "oval" and i["options"]["fill"] == palette.AQUA)
    assert sink["options"]["fill"] == palette.NAVY and source["options"]["outline"] == palette.NAVY
    assert all(i["options"]["fill"] == NO_DATA_COLOR for i in canvas.with_tag("pipe"))   # sin simulación


def test_the_grid_is_drawn_under_the_pipes_and_nodes():
    canvas, *_ = small_network()
    order = [i["tags"][0] for i in canvas.items]
    assert order.index("sheet") < order.index("grid") < order.index("pipe") < order.index("node")


def test_a_long_pipe_goes_through_its_waypoint():
    canvas, graph, *_ = small_network()
    p3 = canvas.with_tag("pipe:2")[0]
    assert len(p3["coords"]) == 6                          # inicio + punto intermedio + fin


def test_empty_network_draws_nothing_and_does_not_fail():
    canvas, graph, events, _ = small_network()
    graph.set_network({}, [], [], [])
    assert canvas.items == []
    graph.fit(); graph.zoom_in(); canvas.resize(500, 300)
    assert canvas.items == []


def test_colors_are_applied_cleared_and_survive_zoom_and_resize():
    canvas, graph, *_ = small_network()
    graph.set_colors({"P1": "#D62728", "P2": "#2E9E44", "P999": "#000000"})    # P999 no existe: se ignora
    assert canvas.with_tag("pipe:0")[0]["options"]["fill"] == "#D62728"
    graph.zoom_at(500, 220, 2.0)
    canvas.resize(900, 500)
    assert canvas.with_tag("pipe:0")[0]["options"]["fill"] == "#D62728"
    assert canvas.with_tag("pipe:1")[0]["options"]["fill"] == "#2E9E44"
    assert canvas.with_tag("pipe:2")[0]["options"]["fill"] == NO_DATA_COLOR
    graph.clear_colors()
    assert all(i["options"]["fill"] == NO_DATA_COLOR for i in canvas.with_tag("pipe"))


def test_symbols_grow_with_zoom_but_slower_than_the_plane():
    canvas, graph, *_ = small_network()
    radius_fit = (lambda o: (o["coords"][2] - o["coords"][0]) / 2)(canvas.with_tag("node")[0])
    zoom_fit = graph.view.zoom
    graph.zoom_at(500, 220, 3.0)
    radius_zoomed = (lambda o: (o["coords"][2] - o["coords"][0]) / 2)(canvas.with_tag("node")[0])
    assert radius_zoomed > radius_fit
    assert radius_zoomed / radius_fit < graph.view.zoom / zoom_fit


def test_pipe_ids_are_written_only_when_zoomed_in():
    canvas = FakeCanvas(400, 250)                           # ventana chica: el plano completo queda a poco zoom
    graph = GraphCanvas(canvas)
    graph.set_network(LAYOUT, PIPES, sources=["1"], sinks=["3"], paths=PATHS)
    assert graph.view.zoom < GraphCanvas.LABEL_MIN_ZOOM
    assert canvas.with_tag("label") == []
    for _ in range(12):
        graph.zoom_in()
    assert graph.view.zoom >= GraphCanvas.LABEL_MIN_ZOOM
    assert sorted(i["options"]["text"] for i in canvas.with_tag("label")) == ["P1", "P2", "P3"]


def test_nodes_never_overlap_at_the_fit_zoom_on_the_real_network():
    pytest.importorskip("openpyxl")
    if not DATA.exists():
        pytest.skip("No está data/DataSetBicentenario.xlsx")
    from bicentenario.controller.app_controller import AppController
    app = AppController()
    app.load(DATA)
    canvas = FakeCanvas(1000, 440)
    graph = GraphCanvas(canvas)
    graph.set_network(app.layout, app.dataset.pipes, app.dataset.sources, app.dataset.sinks, app.paths)
    nodes = [i for i in canvas.with_tag("node") if i["kind"] in ("oval", "rectangle")]
    pipes = canvas.with_tag("pipe")
    assert len(nodes) == 46 and len(pipes) == 59
    radius = (nodes[0]["coords"][2] - nodes[0]["coords"][0]) / 2
    centres = [centre(n) for n in nodes]
    closest = min(math.dist(a, b) for k, a in enumerate(centres) for b in centres[k + 1:])
    assert closest > 2 * radius + 4                        # entre círculos queda aire
    # al acercar, todo sigue ahí y los nodos se alejan entre sí
    graph.zoom_at(500, 220, 2.0)
    assert len([i for i in canvas.with_tag("node") if i["kind"] in ("oval", "rectangle")]) == 46


#  mouse: clic, arrastre, rueda
def test_click_on_a_pipe_selects_it_and_click_on_empty_space_clears_it():
    canvas, graph, _, selected = small_network()
    x, y = pipe_midpoint(canvas, 0)
    canvas.click(x, y)
    assert graph.selected == "P1" and selected == ["P1"]
    assert canvas.with_tag("selection")
    canvas.click(5, 5)                                      # una esquina vacía del plano
    assert graph.selected is None and selected == ["P1", None]
    assert canvas.with_tag("selection") == []


def test_selection_halo_is_above_the_grid_and_below_the_pipes():
    canvas, graph, *_ = small_network()
    graph.select_pipe("P2")
    order = [i["tags"][0] for i in canvas.items]
    assert order.index("grid") < order.index("selection") < order.index("pipe")
    graph.select_pipe("P999")                               # no existe: se quita la selección
    assert graph.selected is None and canvas.with_tag("selection") == []


def test_flow_pulses_follow_the_bends_without_changing_pipe_colors():
    canvas, graph, *_ = small_network()
    graph.set_colors({"P3": "#7A0B0B"})
    graph.set_flow_pipes(("P3", "unknown"))
    before = [centre(dot) for dot in canvas.with_tag("flow")]
    assert before
    graph.advance_flow(0.2)
    after = [centre(dot) for dot in canvas.with_tag("flow")]
    assert all(end[0] > start[0] for start, end in zip(before, after))
    assert all(graph.pipe_at(*point) == "P3" for point in after)
    assert canvas.with_tag("pipe:2")[0]["options"]["fill"] == "#7A0B0B"
    graph.zoom_in()
    assert canvas.with_tag("flow")
    graph.set_flow_pipes(())
    assert not canvas.with_tag("flow")


def test_dragging_pans_the_drawing_and_does_not_select():
    canvas, graph, events, selected = small_network()
    for _ in range(4):
        graph.zoom_in()                                     # con zoom hay a dónde moverse
    events.clear()
    x, y = canvas.with_tag("node")[0]["coords"][:2]
    before = canvas.with_tag("node")[0]["coords"]
    canvas.fire("<ButtonPress-1>", 500, 200)
    canvas.fire("<B1-Motion>", 480, 190)
    assert canvas.cursor == "fleur"
    canvas.fire("<B1-Motion>", 440, 170)
    canvas.fire("<ButtonRelease-1>", 440, 170)
    assert canvas.cursor == "" and selected == []
    after = canvas.with_tag("node")[0]["coords"]
    assert after[0] - before[0] == pytest.approx(-60) and after[1] - before[1] == pytest.approx(-30)
    assert "view" in events


def test_a_tiny_movement_is_still_a_click():
    canvas, graph, _, selected = small_network()
    x, y = pipe_midpoint(canvas, 0)
    canvas.fire("<ButtonPress-1>", x, y)
    canvas.fire("<B1-Motion>", x + 1, y + 1)
    canvas.fire("<ButtonRelease-1>", x + 1, y + 1)
    assert selected == ["P1"]


def test_after_panning_the_redraw_matches_the_moved_items():
    """El dibujo movido con ``move`` y el redibujado desde cero deben coincidir."""
    canvas, graph, *_ = small_network()
    for _ in range(4):
        graph.zoom_in()
    canvas.fire("<ButtonPress-1>", 500, 200)
    canvas.fire("<B1-Motion>", 380, 150)
    canvas.fire("<ButtonRelease-1>", 380, 150)
    moved = [i["coords"] for i in canvas.items]
    graph.redraw()
    redrawn = [i["coords"] for i in canvas.items]
    assert len(redrawn) == len(moved)
    for a, b in zip(moved, redrawn):
        assert a == pytest.approx(b)


def test_wheel_zooms_around_the_cursor():
    canvas, graph, events, _ = small_network()
    node = canvas.with_tag("node")[0]
    cx, cy = centre(node)
    start = graph.view.zoom
    canvas.fire("<MouseWheel>", cx, cy, delta=120)
    assert graph.view.zoom == pytest.approx(start * GraphCanvas.ZOOM_STEP)
    assert "view" in events
    canvas.fire("<MouseWheel>", cx, cy, delta=-120)
    assert graph.view.zoom == pytest.approx(start)
    canvas.fire("<MouseWheel>", cx, cy, delta=-120)             # ya está en «Ajustar»: no baja más
    assert graph.view.zoom == pytest.approx(start)
    canvas.fire("<Button-4>", cx, cy)                           # Linux: rueda hacia arriba
    assert graph.view.zoom > start
    canvas.fire("<Button-5>", cx, cy)
    assert graph.view.zoom == pytest.approx(start)
    # el nodo bajo el cursor se queda quieto al acercar (se prueba con el del medio del plano)
    middle = [i for i in canvas.with_tag("node") if i["kind"] == "oval"][1]
    mx, my = centre(middle)
    canvas.fire("<MouseWheel>", mx, my, delta=360)
    assert graph.view.zoom > start * 1.5
    after = [i for i in canvas.with_tag("node") if i["kind"] == "oval"][1]
    assert centre(after) == pytest.approx((mx, my), abs=1e-6)


def test_fit_button_and_resize_behaviour():
    canvas, graph, *_ = small_network()
    fit_zoom = graph.view.zoom
    canvas.resize(1400, 700)                                     # sin tocar nada: se reajusta solo
    assert graph.view.zoom == pytest.approx(graph.view.fit_zoom()) and graph.view.zoom > fit_zoom
    graph.zoom_in(); graph.zoom_in()
    kept = graph.view.zoom
    canvas.resize(1200, 600)                                     # el usuario ya acercó: se respeta
    assert graph.view.zoom == pytest.approx(kept)
    graph.fit()
    assert graph.view.zoom_percent() == pytest.approx(100)


def test_canvas_takes_keyboard_focus_on_enter_so_the_wheel_works_on_windows():
    canvas, *_ = small_network()
    canvas.fire("<Enter>")
    assert canvas.focused


def test_scrollbar_commands_move_the_view():
    canvas, graph, events, _ = small_network()
    graph.scroll("x", "scroll", "1", "units")                    # cabe todo: no se mueve
    assert graph.view.tx == graph.view.tx and "view" not in events
    for _ in range(5):
        graph.zoom_in()
    start = graph.view.tx
    graph.scroll("x", "scroll", "1", "units")
    assert graph.view.tx == pytest.approx(start - GraphCanvas.SCROLL_STEP)
    graph.scroll("x", "scroll", "-1", "pages")
    assert graph.view.tx > start - GraphCanvas.SCROLL_STEP
    graph.scroll("y", "moveto", "0.0")
    assert graph.view.scroll_fractions("y")[0] == pytest.approx(0.0)
    graph.scroll("x", "moveto", "1.0")
    assert graph.view.scroll_fractions("x")[1] == pytest.approx(1.0)
    graph.scroll("x", "nada")                                    # comando desconocido: se ignora
    graph.scroll("x")


def test_listeners_hear_network_view_and_color_changes():
    canvas, graph, events, _ = small_network()
    assert events[0] == "network"
    events.clear()
    graph.set_colors({"P1": "#000000"}); graph.zoom_in(); graph.fit()
    assert "colors" in events and events.count("view") >= 2


#  minimapa
def minimap_for(graph):
    canvas = FakeCanvas(190, 120)
    minimap = MiniMap(canvas, graph, 190, 120)
    minimap.rebuild()
    return canvas, minimap


def test_minimap_shows_the_whole_network_and_the_visible_rectangle():
    canvas, graph, *_ = small_network()
    mini, minimap = minimap_for(graph)
    assert len(mini.with_tag("mpipe")) == 3
    assert len([i for i in mini.items if i["kind"] == "oval"]) == 3
    assert len(mini.with_tag("viewport")) == 1
    # todo el plano a la vista: el recuadro cubre (casi) todo el minimapa
    x0, y0, x1, y1 = mini.with_tag("viewport")[0]["coords"]
    sx0, sy0, sx1, sy1 = [i for i in mini.items if i["kind"] == "rectangle" and not i["tags"]][0]["coords"]
    assert (x0, y0, x1, y1) == pytest.approx((sx0, sy0, sx1, sy1), abs=1e-6)
    # al acercar, el recuadro se achica
    for _ in range(5):
        graph.zoom_in()
    nx0, ny0, nx1, ny1 = mini.with_tag("viewport")[0]["coords"]
    assert (nx1 - nx0) < (x1 - x0) and (ny1 - ny0) < (y1 - y0)
    assert len(mini.with_tag("viewport")) == 1


def test_minimap_pipes_follow_the_colors_of_the_graph():
    canvas, graph, *_ = small_network()
    mini, _ = minimap_for(graph)
    assert all(i["options"]["fill"] == NO_DATA_COLOR for i in mini.with_tag("mpipe"))
    graph.set_colors({"P2": "#7A0B0B"})
    assert mini.with_tag("mpipe:1")[0]["options"]["fill"] == "#7A0B0B"
    graph.clear_colors()
    assert all(i["options"]["fill"] == NO_DATA_COLOR for i in mini.with_tag("mpipe"))


def test_clicking_the_minimap_centers_the_view_there():
    canvas, graph, *_ = small_network()
    mini, minimap = minimap_for(graph)
    for _ in range(6):
        graph.zoom_in()
    target = minimap._to_map(*graph._world_xy(LAYOUT["3"]))       # el nodo 3, visto en el minimapa
    mini.fire("<ButtonPress-1>", *target)
    x0, y0, x1, y1 = graph.view.visible_world_rect()
    wx, wy = graph._world_xy(LAYOUT["3"])
    assert x0 <= wx <= x1 and y0 <= wy <= y1
    before = graph.view.tx
    mini.fire("<B1-Motion>", target[0] - 40, target[1])
    assert graph.view.tx != before


def test_minimap_is_rebuilt_when_a_new_network_is_loaded():
    canvas, graph, *_ = small_network()
    mini, _ = minimap_for(graph)
    graph.set_network({"1": (0.0, 0.5), "2": (1.0, 0.5)}, PIPES[:1], ["1"], ["2"])
    assert len(mini.with_tag("mpipe")) == 1
    graph.set_network({}, [], [], [])
    assert mini.items == []