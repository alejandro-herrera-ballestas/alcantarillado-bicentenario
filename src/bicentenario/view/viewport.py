"""Matemática de la vista del grafo: zoom, desplazamiento y barras de scroll.
No depende de Tkinter. Hay dos sistemas de coordenadas:
* **plano** (mundo): donde viven los nodos; de ``0..world_w`` por ``0..world_h``.
* **pantalla**: píxeles del lienzo.
    pantalla = plano * zoom + (tx, ty)
"""

from __future__ import annotations


class Viewport:
    MAX_ZOOM = 3.0
    ABSOLUTE_MIN_ZOOM = 0.02
    SLACK = 60            # píxeles de borde que se pueden ver más allá del plano
    FIT_PADDING = 10      # margen al ajustar todo el plano a la ventana

    def __init__(self, world_w: float = 1.0, world_h: float = 1.0,
                 view_w: float = 300.0, view_h: float = 200.0):
        self.world_w = max(float(world_w), 1.0)
        self.world_h = max(float(world_h), 1.0)
        self.view_w = max(float(view_w), 1.0)
        self.view_h = max(float(view_h), 1.0)
        self.zoom = 1.0
        self.tx = 0.0
        self.ty = 0.0
        self.fit()

    #  configuración
    def set_world(self, world_w: float, world_h: float) -> None:
        self.world_w = max(float(world_w), 1.0)
        self.world_h = max(float(world_h), 1.0)
        self.fit()

    def set_view_size(self, view_w: float, view_h: float) -> None:
        self.view_w = max(float(view_w), 1.0)
        self.view_h = max(float(view_h), 1.0)

    #  zoom
    def fit_zoom(self) -> float:
        pad = 2 * self.FIT_PADDING
        zoom = min((self.view_w - pad) / self.world_w, (self.view_h - pad) / self.world_h)
        return min(max(zoom, self.ABSOLUTE_MIN_ZOOM), self.MAX_ZOOM)

    @property
    def min_zoom(self) -> float:
        """No se puede alejar más de lo que ya muestra todo el plano."""
        return self.fit_zoom()

    def fit(self) -> None:
        """Muestra todo el plano, centrado."""
        self.zoom = self.fit_zoom()
        self.tx = (self.view_w - self.world_w * self.zoom) / 2
        self.ty = (self.view_h - self.world_h * self.zoom) / 2

    def zoom_at(self, sx: float, sy: float, factor: float) -> bool:
        new_zoom = min(max(self.zoom * factor, self.min_zoom), self.MAX_ZOOM)
        if abs(new_zoom - self.zoom) < 1e-9:
            return False
        wx, wy = self.to_world(sx, sy)
        self.zoom = new_zoom
        self.tx, self.ty = sx - wx * new_zoom, sy - wy * new_zoom
        self.clamp()
        return True

    def zoom_percent(self) -> float:
        return 100.0 * self.zoom / self.fit_zoom()

    #  desplazamiento
    def clamp(self) -> None:
        self.zoom = min(max(self.zoom, self.min_zoom), self.MAX_ZOOM)
        self.tx = self._clamped(self.tx, self.world_w * self.zoom, self.view_w)
        self.ty = self._clamped(self.ty, self.world_h * self.zoom, self.view_h)

    def _clamped(self, offset: float, size: float, view: float) -> float:
        if size <= view:
            return (view - size) / 2
        return min(self.SLACK, max(view - size - self.SLACK, offset))

    def pan_by(self, dx: float, dy: float) -> tuple[float, float]:
        old = (self.tx, self.ty)
        self.tx += dx
        self.ty += dy
        self.clamp()
        return self.tx - old[0], self.ty - old[1]

    def center_on(self, wx: float, wy: float) -> tuple[float, float]:
        old = (self.tx, self.ty)
        self.tx = self.view_w / 2 - wx * self.zoom
        self.ty = self.view_h / 2 - wy * self.zoom
        self.clamp()
        return self.tx - old[0], self.ty - old[1]

    #  conversiones
    def to_screen(self, wx: float, wy: float) -> tuple[float, float]:
        return wx * self.zoom + self.tx, wy * self.zoom + self.ty

    def to_world(self, sx: float, sy: float) -> tuple[float, float]:
        return (sx - self.tx) / self.zoom, (sy - self.ty) / self.zoom

    def visible_world_rect(self) -> tuple[float, float, float, float]:
        x0, y0 = self.to_world(0, 0)
        x1, y1 = self.to_world(self.view_w, self.view_h)
        return x0, y0, x1, y1

    # barras de scroll
    def _extent(self, axis: str) -> tuple[float, float, float]:

        if axis == "x":
            size, view, offset = self.world_w * self.zoom, self.view_w, self.tx
        elif axis == "y":
            size, view, offset = self.world_h * self.zoom, self.view_h, self.ty
        else:
            raise ValueError(f"Eje no válido: {axis!r}")
        return (view if size <= view else size + 2 * self.SLACK), view, offset

    def scroll_fractions(self, axis: str) -> tuple[float, float]:
        content, view, offset = self._extent(axis)
        if content <= view:
            return 0.0, 1.0
        start = self.SLACK - offset            # borde de la ventana, en coordenadas del contenido
        return start / content, (start + view) / content

    def scroll_to_fraction(self, axis: str, fraction: float) -> tuple[float, float]:
        content, view, offset = self._extent(axis)
        if content <= view:
            return 0.0, 0.0
        new_offset = self.SLACK - fraction * content
        return self._shift(axis, new_offset - offset)

    def scroll_by(self, axis: str, pixels: float) -> tuple[float, float]:
        return self._shift(axis, -pixels)

    def _shift(self, axis: str, delta: float) -> tuple[float, float]:
        return self.pan_by(delta, 0.0) if axis == "x" else self.pan_by(0.0, delta)