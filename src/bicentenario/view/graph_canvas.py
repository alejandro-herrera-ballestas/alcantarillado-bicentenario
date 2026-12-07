"""Dibujo de la red sobre un lienzo (RF03, RF07, RF08).

No importa Tkinter: recibe un ``tk.Canvas`` ya creado y solo usa sus métodos
(create_line, itemconfigure, move, find_overlapping...). Eso permite probar toda la
lógica de dibujo, de zoom y de clics con un lienzo falso (tests/test_graph_view.py).

El grafo se dibuja sobre un plano de cuadrícula más grande que la ventana:

* Arrastrar con el botón izquierdo mueve el plano; la rueda del mouse acerca y aleja.
* «Ajustar» (``fit``) muestra todo el plano. Mientras no se mueva ni se acerque, el
  plano se reajusta solo cuando cambia el tamaño de la ventana.
* Un clic (sin arrastrar) sobre una tubería la selecciona.
"""

from __future__ import annotations

import math
from collections import Counter

from bicentenario.view import palette
from bicentenario.view.color_scale import NO_DATA_COLOR
from bicentenario.view.viewport import Viewport

SOURCE_FILL, SOURCE_OUTLINE = palette.AQUA, palette.NAVY
SINK_FILL = palette.NAVY
NODE_FILL, NODE_OUTLINE = palette.WHITE, palette.SAPPHIRE
TEXT_COLOR = palette.NAVY
HALO_COLOR = palette.NAVY
FONT_FAMILY = palette.FONT_FAMILY


class GraphCanvas:
    # --- medidas del plano (en unidades del plano, no en píxeles)
    COL_GAP = 170       # distancia mínima entre dos columnas de nodos
    ROW_GAP = 72        # distancia mínima entre dos nodos de una misma columna
    MARGIN = 90         # borde del plano alrededor de la red
    GRID = 50           # tamaño de un cuadro de la cuadrícula
    GRID_MAJOR_EVERY = 5

    # --- símbolos (en píxeles a zoom "normal"; crecen con la raíz del zoom)
    NODE_RADIUS = 13
    PIPE_WIDTH = 4
    HALO_WIDTH = 9
    HIT_RADIUS = 6      # tolerancia (px) al hacer clic sobre una tubería
    CLICK_SLOP = 4      # un movimiento menor a esto sigue siendo un clic, no un arrastre
    ZOOM_STEP = 1.2     # factor por «paso» de rueda o por botón + / −
    LABEL_MIN_ZOOM = 1.2   # desde este zoom se escribe el ID de cada tubería
    SCROLL_STEP = 40    # píxeles por «unidad» de las barras de desplazamiento

    def __init__(self, canvas, on_pipe_selected=None):
        """``on_pipe_selected(pipe_id | None)`` se llama al hacer clic (None = clic en vacío)."""
        self.canvas = canvas
        self._on_pipe_selected = on_pipe_selected
        self.view = Viewport()
        self._listeners: list = []
        self._layout: dict[str, tuple[float, float]] = {}
        self._paths: dict[tuple[str, str], list[tuple[float, float]]] = {}   # puntos intermedios
        self._pipes: list[tuple[str, str, str]] = []        # (id, nodo inicial, nodo final)
        self._index_by_id: dict[str, int] = {}
        self._sources: set[str] = set()
        self._sinks: set[str] = set()
        self._colors: dict[str, str] = {}
        self._selected: str | None = None
        self._flow_pipes: tuple[str, ...] = ()
        self._flow_phase = 0.0
        self._upstream: set[str] = set()
        self._downstream: set[str] = set()
        self._inner_w = 0.0
        self._inner_h = 0.0
        self._fit_mode = True
        self._press: tuple[float, float] | None = None
        self._last: tuple[float, float] = (0.0, 0.0)
        self._dragged = False

        canvas.bind("<Configure>", self._on_resize)
        canvas.bind("<ButtonPress-1>", self._on_press)
        canvas.bind("<B1-Motion>", self._on_drag)
        canvas.bind("<ButtonRelease-1>", self._on_release)
        canvas.bind("<MouseWheel>", self._on_wheel)                          # Windows y macOS
        canvas.bind("<Button-4>", lambda event: self._wheel_steps(event, +1))    # Linux
        canvas.bind("<Button-5>", lambda event: self._wheel_steps(event, -1))
        canvas.bind("<Enter>", self._on_enter)

    # ------------------------------------------------------------------ datos
    def set_network(self, layout, pipes, sources, sinks, paths=None) -> None:
        """Define la red a dibujar. ``pipes``: objetos con ``id``, ``from_node``, ``to_node``.
        ``paths`` (opcional): ``{(nodo_inicial, nodo_final): [(x, y), ...]}`` con los puntos
        intermedios, normalizados como ``layout``, por los que pasa una tubería larga para
        no tapar otros nodos.
        """
        self._layout = dict(layout)
        self._paths = {edge: list(points) for edge, points in (paths or {}).items()}
        self._pipes = [(p.id, p.from_node, p.to_node) for p in pipes]
        self._index_by_id = {pid: i for i, (pid, _, _) in enumerate(self._pipes)}
        self._sources, self._sinks = set(sources), set(sinks)
        self._colors = {}
        self._selected = None
        self._flow_pipes = ()
        self._flow_phase = 0.0
        self._upstream.clear()
        self._downstream.clear()
        self._measure_world()
        self.view.set_world(self._inner_w + 2 * self.MARGIN, self._inner_h + 2 * self.MARGIN)
        self.view.set_view_size(*self._size())
        self._fit_mode = True
        self.view.fit()
        self.redraw()
        self._notify("network")

    def set_colors(self, colors: dict[str, str]) -> None:
        """Pinta tuberías: ``{id_tubería: color_hex}``. IDs desconocidos se ignoran."""
        for pipe_id, color in colors.items():
            index = self._index_by_id.get(pipe_id)
            if index is None:
                continue
            self._colors[pipe_id] = color
            self.canvas.itemconfigure(f"pipe:{index}", fill=color)
        self._notify("colors")

    def clear_colors(self) -> None:
        """Vuelve todas las tuberías al color "sin dato"."""
        self._colors = {}
        for index in range(len(self._pipes)):
            self.canvas.itemconfigure(f"pipe:{index}", fill=NO_DATA_COLOR)
        self._notify("colors")

    @property
    def colors(self) -> dict[str, str]:
        return dict(self._colors)

    def select_pipe(self, pipe_id: str | None) -> None:
        """Resalta una tubería (o quita la selección con ``None``)."""
        selected = pipe_id if pipe_id in self._index_by_id else None
        if selected != self._selected:
            self._upstream.clear()
            self._downstream.clear()
        self._selected = selected
        self._draw_selection()

    def set_route_highlights(self, upstream: set[str], downstream: set[str]) -> None:
        self._upstream = upstream.intersection(self._index_by_id)
        self._downstream = downstream.intersection(self._index_by_id)
        self._draw_selection()

    def set_flow_pipes(self, pipe_ids: tuple[str, ...]) -> None:
        self._flow_pipes = tuple(pipe_id for pipe_id in pipe_ids if pipe_id in self._index_by_id)
        self._draw_flow()

    def advance_flow(self, amount: float) -> None:
        self._flow_phase = (self._flow_phase + amount) % 1.0
        self._draw_flow()

    def reveal_pipe(self, pipe_id: str) -> None:
        if pipe_id not in self._index_by_id:
            return
        route = self._world_route(pipe_id)
        if route is not None:
            center = self._label_anchor(route)
            x, y = self.view.to_screen(*center)
            if not (0 <= x <= self.view.view_w and 0 <= y <= self.view.view_h):
                self.center_on_world(*center)

    @property
    def selected(self) -> str | None:
        return self._selected

    def add_listener(self, callback) -> None:
        """``callback(evento)`` con evento ``"view"`` (zoom/desplazamiento), ``"network"`` o ``"colors"``."""
        self._listeners.append(callback)

    def _notify(self, event: str) -> None:
        for callback in list(self._listeners):
            callback(event)

    # ------------------------------------------------------------ vista (zoom)
    @property
    def world_size(self) -> tuple[float, float]:
        return self.view.world_w, self.view.world_h

    def fit(self) -> None:
        """Muestra toda la red."""
        self._fit_mode = True
        self.view.set_view_size(*self._size())
        self.view.fit()
        self.redraw()
        self._notify("view")

    def zoom_in(self) -> None:
        self._zoom_at_center(self.ZOOM_STEP)

    def zoom_out(self) -> None:
        self._zoom_at_center(1 / self.ZOOM_STEP)

    def zoom_at(self, sx: float, sy: float, factor: float) -> None:
        """Acerca (``factor`` > 1) o aleja alrededor del punto de pantalla ``(sx, sy)``."""
        if self.view.zoom_at(sx, sy, factor):
            self._fit_mode = False
            self.redraw()
            self._notify("view")

    def _zoom_at_center(self, factor: float) -> None:
        self.zoom_at(self.view.view_w / 2, self.view.view_h / 2, factor)

    def center_on_world(self, wx: float, wy: float) -> None:
        """Lleva la vista al punto ``(wx, wy)`` del plano (lo usa el minimapa)."""
        self._apply_pan(*self.view.center_on(wx, wy))

    def scroll(self, axis: str, *args) -> None:
        """Atiende los comandos de una barra de desplazamiento (``moveto f`` / ``scroll n units|pages``)."""
        if not args:
            return
        if args[0] == "moveto":
            moved = self.view.scroll_to_fraction(axis, float(args[1]))
        elif args[0] == "scroll":
            amount = float(args[1])
            if len(args) > 2 and args[2] == "pages":
                size = self.view.view_w if axis == "x" else self.view.view_h
                moved = self.view.scroll_by(axis, amount * 0.9 * size)
            else:
                moved = self.view.scroll_by(axis, amount * self.SCROLL_STEP)
        else:
            return
        self._apply_pan(*moved)

    def _apply_pan(self, dx: float, dy: float) -> None:
        if dx == 0 and dy == 0:
            return
        self.canvas.move("all", dx, dy)
        self._fit_mode = False
        self._notify("view")

    # ------------------------------------------------------------ medidas
    def _measure_world(self) -> None:
        """Tamaño del plano: lo bastante grande para que los nodos no se amontonen."""
        points = list(self._layout.values()) + [p for pts in self._paths.values() for p in pts]
        columns = Counter(round(x, 4) for x, _ in points)
        self._inner_w = max(len(columns) - 1, 0) * self.COL_GAP
        self._inner_h = max(columns.values(), default=1) * self.ROW_GAP

    def _world_xy(self, position) -> tuple[float, float]:
        x, y = position
        return self.MARGIN + x * self._inner_w, self.MARGIN + y * self._inner_h

    def _symbol_scale(self) -> float:
        """Los símbolos crecen con la raíz del zoom (no tan rápido como el plano)."""
        return min(max(math.sqrt(self.view.zoom), 0.75), 1.6)

    def _radius(self) -> float:
        return self.NODE_RADIUS * self._symbol_scale()

    # ---------------------------------------------------------------- dibujo
    def redraw(self) -> None:
        canvas = self.canvas
        canvas.delete("all")
        if not self._layout:
            return
        scale = self._symbol_scale()
        radius = self._radius()
        self._draw_sheet()

        routes: dict[str, list[tuple[float, float]]] = {}
        for index, (pipe_id, _a, _b) in enumerate(self._pipes):
            points = self._pipe_points(pipe_id)
            if points is None:
                continue
            routes[pipe_id] = points
            canvas.create_line(*[value for point in points for value in point],
                               width=self.PIPE_WIDTH * scale, arrow="last",
                               arrowshape=(11 * scale, 13 * scale, 5 * scale),
                               capstyle="round", joinstyle="round",
                               fill=self._colors.get(pipe_id, NO_DATA_COLOR),
                               tags=("pipe", f"pipe:{index}"))

        if self.view.zoom >= self.LABEL_MIN_ZOOM:
            for pipe_id, points in routes.items():
                x, y = self._label_anchor(points)
                canvas.create_text(x, y - 11 * scale, text=pipe_id, fill=palette.MUTED,
                                   font=(FONT_FAMILY, max(8, round(9 * scale))), tags=("label",))

        font = (FONT_FAMILY, max(8, round(10 * scale)), "bold")
        for node, position in self._layout.items():
            x, y = self.view.to_screen(*self._world_xy(position))
            if node in self._sinks:
                canvas.create_rectangle(x - radius, y - radius, x + radius, y + radius,
                                        fill=SINK_FILL, outline=palette.NAVY, width=1, tags=("node",))
                text_color = palette.WHITE
            else:
                is_source = node in self._sources
                canvas.create_oval(x - radius, y - radius, x + radius, y + radius,
                                   fill=SOURCE_FILL if is_source else NODE_FILL,
                                   outline=SOURCE_OUTLINE if is_source else NODE_OUTLINE,
                                   width=3 if is_source else 1.5, tags=("node",))
                text_color = TEXT_COLOR
            canvas.create_text(x, y, text=node, font=font, fill=text_color, tags=("node",))
        self._draw_selection()
        self._draw_flow()

    def _draw_flow(self) -> None:
        self.canvas.delete("flow")
        radius = max(2.25, 2.8 * self._symbol_scale())
        for pipe_id in self._flow_pipes:
            points = self._pipe_points(pipe_id)
            if points is None:
                continue
            segments = [(a, b, math.dist(a, b)) for a, b in zip(points, points[1:])]
            length = math.fsum(distance for _, _, distance in segments)
            if length <= 4 * radius:
                continue
            pulse_count = 2 if length >= 44 else 1
            for pulse in range(pulse_count):
                phase = (self._flow_phase + pulse / pulse_count) % 1.0
                distance_left = radius + phase * (length - 2 * radius)
                for start, end, distance in segments:
                    if distance > 0 and distance_left <= distance:
                        fraction = distance_left / distance
                        x = start[0] + (end[0] - start[0]) * fraction
                        y = start[1] + (end[1] - start[1]) * fraction
                        self.canvas.create_oval(
                            x - radius, y - radius, x + radius, y + radius,
                            fill=palette.WHITE, outline=palette.HEADER, width=1, tags=("flow",),
                        )
                        break
                    distance_left -= distance

    def _draw_sheet(self) -> None:
        """El «papel» del plano y su cuadrícula (cada 5 cuadros, una línea más marcada)."""
        canvas, view = self.canvas, self.view
        x0, y0 = view.to_screen(0, 0)
        x1, y1 = view.to_screen(view.world_w, view.world_h)
        canvas.create_rectangle(x0, y0, x1, y1, fill=palette.SHEET, outline=palette.BORDER,
                                width=1, tags=("sheet",))
        minor_visible = self.GRID * view.zoom >= 9          # si son muy chicos, solo las marcadas
        for axis, size in (("x", view.world_w), ("y", view.world_h)):
            for i in range(int(size // self.GRID) + 1):
                major = i % self.GRID_MAJOR_EVERY == 0
                if not (major or minor_visible):
                    continue
                color = palette.GRID_MAJOR if major else palette.GRID_MINOR
                if axis == "x":
                    x, _ = view.to_screen(i * self.GRID, 0)
                    canvas.create_line(x, y0, x, y1, fill=color, width=1, tags=("grid",))
                else:
                    _, y = view.to_screen(0, i * self.GRID)
                    canvas.create_line(x0, y, x1, y, fill=color, width=1, tags=("grid",))

    def _draw_selection(self) -> None:
        canvas = self.canvas
        canvas.delete("selection")
        canvas.delete("connections")
        scale = self._symbol_scale()
        for ids, color in ((self._upstream, palette.UPSTREAM), (self._downstream, palette.DOWNSTREAM)):
            for pipe_id in sorted(ids):
                route = self._pipe_points(pipe_id)
                if route is not None:
                    canvas.create_line(*[value for point in route for value in point],
                                       width=self.HALO_WIDTH * scale, fill=color,
                                       dash=(4, 3), tags=("connections",))
        if self._upstream or self._downstream:
            canvas.tag_lower("connections", "pipe")
        if self._selected is None or not self._layout:
            return
        pipe_id = self._selected
        points = self._pipe_points(pipe_id)
        if points is None:
            return
        canvas.create_line(*[value for point in points for value in point],
                           width=self.HALO_WIDTH * scale, fill=HALO_COLOR,
                           capstyle="round", joinstyle="round", tags=("selection",))
        x, y = self._label_anchor(points)
        canvas.create_text(x, y - 15 * scale, text=pipe_id, fill=HALO_COLOR,
                           font=(FONT_FAMILY, max(8, round(10 * scale)), "bold"), tags=("selection",))
        canvas.tag_lower("selection", "pipe")       # el halo queda debajo de las tuberías

    @staticmethod
    def _label_anchor(points) -> tuple[float, float]:
        """Punto medio del tramo más largo de la tubería (ahí se escribe su ID)."""
        (x1, y1), (x2, y2) = max(zip(points, points[1:]),
                                 key=lambda seg: math.hypot(seg[1][0] - seg[0][0],
                                                            seg[1][1] - seg[0][1]))
        return (x1 + x2) / 2, (y1 + y2) / 2

    # ------------------------------------------------------------- geometría
    def _size(self) -> tuple[int, int]:
        # Antes de mostrarse, Tk informa tamaño 1x1: se usa un mínimo razonable.
        width, height = int(self.canvas.winfo_width()), int(self.canvas.winfo_height())
        return (width if width > 1 else 300, height if height > 1 else 200)

    def _world_route(self, pipe_id: str):
        """Puntos de la tubería en el plano (inicio, puntos intermedios, fin) o ``None``."""
        _, a, b = self._pipes[self._index_by_id[pipe_id]]
        if a not in self._layout or b not in self._layout:
            return None
        middle = [self._world_xy(p) for p in self._paths.get((a, b), ())]
        return [self._world_xy(self._layout[a]), *middle, self._world_xy(self._layout[b])]

    def _pipe_points(self, pipe_id: str):
        """Puntos (en pixeles) de la tubería: inicio, puntos intermedios y fin.

        Los extremos se acortan para no quedar tapados por los nodos. Devuelve
        ``None`` si algún extremo no tiene posición.
        """
        route = self._world_route(pipe_id)
        if route is None:
            return None
        points = [self.view.to_screen(*p) for p in route]
        if len(points) == 2:
            return list(self._shorten(*points))
        return [self._toward(points[0], points[1]), *points[1:-1], self._toward(points[-1], points[-2])]

    def _toward(self, point, target):
        """Mueve ``point`` hacia ``target`` el espacio que ocupa un nodo (si cabe)."""
        (x1, y1), (x2, y2) = point, target
        length = math.hypot(x2 - x1, y2 - y1)
        gap = self._radius() + 1
        if length <= gap:
            return point
        return (x1 + (x2 - x1) / length * gap, y1 + (y2 - y1) / length * gap)

    def _shorten(self, start, end):
        """Acorta la línea para que no quede tapada por los círculos de los nodos."""
        (x1, y1), (x2, y2) = start, end
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        gap = self._radius() + 1
        if length <= 2 * gap:
            return start, end
        ux, uy = dx / length, dy / length
        return (x1 + ux * gap, y1 + uy * gap), (x2 - ux * gap, y2 - uy * gap)

    # --------------------------------------------------- datos para el minimapa
    def minimap_data(self):
        """``(tuberías, nodos)`` en coordenadas del plano.

        ``tuberías``: ``[(id, [(x, y), ...])]``. ``nodos``: ``[(id, (x, y), tipo)]`` con tipo
        ``"source"``, ``"sink"`` o ``"node"``.
        """
        pipes = []
        for pipe_id, _a, _b in self._pipes:
            route = self._world_route(pipe_id)
            if route is not None:
                pipes.append((pipe_id, route))
        nodes = [(node, self._world_xy(position),
                  "sink" if node in self._sinks else "source" if node in self._sources else "node")
                 for node, position in self._layout.items()]
        return pipes, nodes

    # --------------------------------------------------------------- clics
    def pipe_at(self, x: float, y: float) -> str | None:
        """ID de la tubería bajo el punto (x, y) en píxeles, o ``None``."""
        r = self.HIT_RADIUS
        for item in reversed(self.canvas.find_overlapping(x - r, y - r, x + r, y + r)):
            for tag in self.canvas.gettags(item):
                if tag.startswith("pipe:"):
                    return self._pipes[int(tag[5:])][0]
        return None

    def _on_press(self, event) -> None:
        self._press = (event.x, event.y)
        self._last = (event.x, event.y)
        self._dragged = False

    def _on_drag(self, event) -> None:
        if self._press is None:
            return
        if not self._dragged:
            if math.hypot(event.x - self._press[0], event.y - self._press[1]) < self.CLICK_SLOP:
                return
            self._dragged = True
            self._set_cursor("fleur")
        dx, dy = event.x - self._last[0], event.y - self._last[1]
        self._last = (event.x, event.y)
        self._apply_pan(*self.view.pan_by(dx, dy))

    def _on_release(self, event) -> None:
        was_drag = self._dragged
        self._press, self._dragged = None, False
        self._set_cursor("")
        if was_drag:
            return
        pipe_id = self.pipe_at(event.x, event.y)
        self.select_pipe(pipe_id)
        if self._on_pipe_selected is not None:
            self._on_pipe_selected(pipe_id)

    def _on_wheel(self, event) -> None:
        delta = getattr(event, "delta", 0)
        if delta:
            # Windows manda múltiplos de 120; macOS, valores chicos. Se usa el signo (1 a 3 pasos).
            steps = max(1, min(3, round(abs(delta) / 120)))
            self._wheel_steps(event, steps if delta > 0 else -steps)

    def _wheel_steps(self, event, steps: int) -> None:
        self.zoom_at(event.x, event.y, self.ZOOM_STEP ** steps)

    def _on_enter(self, _event) -> None:
        # En Windows la rueda solo llega al widget con el foco del teclado.
        focus = getattr(self.canvas, "focus_set", None)
        if focus is not None:
            focus()

    def _set_cursor(self, name: str) -> None:
        configure = getattr(self.canvas, "configure", None)
        if configure is not None:
            try:
                configure(cursor=name)
            except Exception:       # un cursor que no existe en este sistema no debe romper nada
                pass

    def _on_resize(self, _event) -> None:
        self.view.set_view_size(*self._size())
        if self._fit_mode:
            self.view.fit()
        else:
            self.view.clamp()
        self.redraw()
        self._notify("view")