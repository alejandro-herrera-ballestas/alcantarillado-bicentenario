"""Minimapa: la red completa en chiquito, con un recuadro que marca lo que se ve ahora.
"""

from __future__ import annotations

from bicentenario.view import palette
from bicentenario.view.color_scale import NO_DATA_COLOR


class MiniMap:
    PAD = 6

    def __init__(self, canvas, graph, width: int = 190, height: int = 120):
        self.canvas = canvas
        self.graph = graph
        self.width, self.height = width, height
        self._scale = 1.0
        self._offset = (0.0, 0.0)
        self._pipe_index: dict[str, int] = {}
        canvas.bind("<ButtonPress-1>", self._navigate)
        canvas.bind("<B1-Motion>", self._navigate)
        graph.add_listener(self.on_graph_event)

    #  eventos
    def on_graph_event(self, event: str) -> None:
        if event == "network":
            self.rebuild()
        elif event == "colors":
            self.update_colors()
        elif event == "view":
            self.update_viewport()

    #  dibujo
    def rebuild(self) -> None:
        """Dibuja de nuevo toda la red (cuando se cargan datos nuevos)."""
        canvas = self.canvas
        canvas.delete("all")
        pipes, nodes = self.graph.minimap_data()
        world_w, world_h = self.graph.world_size
        if not nodes:
            return
        inner_w, inner_h = self.width - 2 * self.PAD, self.height - 2 * self.PAD
        self._scale = min(inner_w / world_w, inner_h / world_h)
        self._offset = ((self.width - world_w * self._scale) / 2, (self.height - world_h * self._scale) / 2)

        x0, y0 = self._to_map(0, 0)
        x1, y1 = self._to_map(world_w, world_h)
        canvas.create_rectangle(x0, y0, x1, y1, fill=palette.SHEET, outline=palette.SKY, width=1)

        colors = self.graph.colors
        self._pipe_index = {}
        for index, (pipe_id, route) in enumerate(pipes):
            self._pipe_index[pipe_id] = index
            points = [value for point in route for value in self._to_map(*point)]
            canvas.create_line(*points, width=1.5, fill=colors.get(pipe_id, NO_DATA_COLOR),
                               tags=("mpipe", f"mpipe:{index}"))
        for _node, (x, y), kind in nodes:
            mx, my = self._to_map(x, y)
            r = 2.5 if kind == "node" else 3.5
            color = palette.NAVY if kind != "node" else palette.SAPPHIRE
            canvas.create_oval(mx - r, my - r, mx + r, my + r, fill=color, outline=color)
        self.update_viewport()

    def update_colors(self) -> None:
        colors = self.graph.colors
        for pipe_id, index in self._pipe_index.items():
            self.canvas.itemconfigure(f"mpipe:{index}", fill=colors.get(pipe_id, NO_DATA_COLOR))

    def update_viewport(self) -> None:
        canvas = self.canvas
        canvas.delete("viewport")
        if not self._pipe_index and not self.graph.minimap_data()[1]:
            return
        view = self.graph.view
        world_w, world_h = view.world_w, view.world_h
        vx0, vy0, vx1, vy1 = view.visible_world_rect()
        # El recuadro no se sale del plano.
        vx0, vx1 = max(vx0, 0.0), min(vx1, world_w)
        vy0, vy1 = max(vy0, 0.0), min(vy1, world_h)
        if vx1 <= vx0 or vy1 <= vy0:
            return
        x0, y0 = self._to_map(vx0, vy0)
        x1, y1 = self._to_map(vx1, vy1)
        canvas.create_rectangle(x0, y0, x1, y1, outline=palette.NAVY, width=2, tags=("viewport",))

    #  conversiones
    def _to_map(self, wx: float, wy: float) -> tuple[float, float]:
        return wx * self._scale + self._offset[0], wy * self._scale + self._offset[1]

    def to_world(self, mx: float, my: float) -> tuple[float, float]:
        return (mx - self._offset[0]) / self._scale, (my - self._offset[1]) / self._scale

    def _navigate(self, event) -> None:
        wx, wy = self.to_world(event.x, event.y)
        world_w, world_h = self.graph.world_size
        self.graph.center_on_world(min(max(wx, 0.0), world_w), min(max(wy, 0.0), world_h))