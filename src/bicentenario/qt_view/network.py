"""Vista vectorial de la red. El trazado y los estados provienen del modelo propio."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import hypot
from time import monotonic

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPainterPath, QPen, QPolygonF, QTransform
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFrame, QGraphicsEllipseItem, QGraphicsPathItem, QGraphicsPolygonItem,
    QGraphicsScene, QGraphicsView,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QToolTip, QVBoxLayout, QWidget,
)

from bicentenario.model.algorithms.critical_pipes import CriticalPipe
from bicentenario.qt_view import palette
from bicentenario.qt_view.chrome import Surface, action, heading, label_style
from bicentenario.qt_view.crossings import path_segments, separate_crossings
from bicentenario.view.color_scale import utilization_color


@dataclass
class PipeDrawing:
    line: QGraphicsPathItem
    arrow: QGraphicsPolygonItem
    halo: QGraphicsPathItem
    pulse: QGraphicsEllipseItem
    route: QPainterPath
    source: str
    target: str
    capacity: float
    length: float
    center: QPointF
    phase_offset: float

    def pulse_position(self, phase: float) -> QPointF:
        return self.route.pointAtPercent(self.route.percentAtLength((0.06 + 0.88 * phase) * self.length))


def _segment_distance(point: QPointF, start: QPointF, end: QPointF) -> float:
    edge = end - start
    relative = point - start
    length_squared = QPointF.dotProduct(edge, edge)
    if length_squared:
        position = min(1.0, max(0.0, QPointF.dotProduct(relative, edge) / length_squared))
        relative -= edge * position
    return hypot(relative.x(), relative.y())


def _toward(start: QPointF, end: QPointF, distance: float) -> QPointF:
    delta = end - start
    length = (delta.x() ** 2 + delta.y() ** 2) ** 0.5
    return start + delta * (min(distance, length / 3) / length) if length else start


def _offset_route(points, offset):
    """Separa el centro del trazo manteniendo los dos extremos de la conexión."""
    start, end = points[0], points[-1]
    direction = end - start
    length = hypot(direction.x(), direction.y())
    if not length:
        return points
    shift = QPointF(-direction.y(), direction.x()) * (offset / length)
    entry = start + (points[1] - start) * 0.24
    exit_ = end + (points[-2] - end) * 0.24
    return [start, entry + shift, *(point + shift for point in points[1:-1]), exit_ + shift, end]


class NetworkCanvas(QGraphicsView):
    pipe_selected = Signal(object)
    node_selected = Signal(str)
    viewport_changed = Signal()
    overview_changed = Signal()
    DOMAIN = QRectF(0, 0, 1120, 490)
    PIPE_CLICK_RADIUS = 7
    MAX_ZOOM = 5.0

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setSceneRect(self.DOMAIN)
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._pipes: dict[str, PipeDrawing] = {}
        self._nodes: dict[str, QPointF] = {}
        self._traversal_rings: dict[str, QGraphicsEllipseItem] = {}
        self._node_selection = None
        self._colors: dict[str, str] = {}
        self._peaks: dict[str, tuple[CriticalPipe, float]] = {}
        self.color_mode = "transported"
        self._selected = None
        self._auto_fit = True
        self.fit_scale = 1.0
        self._start = QPoint()
        self._dragged = False
        self._frame = None
        self._wet: tuple[str, ...] = ()
        self._flow_on = False
        self._flow_playing = False
        self._phase = 0.0
        self._last_tick = 0.0
        self.timer = QTimer(self, interval=32)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._animate)
        self.camera = QVariantAnimation(self)
        self.camera.setDuration(260)
        self.camera.setStartValue(0.0)
        self.camera.setEndValue(1.0)
        self.camera.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.camera.valueChanged.connect(self._camera_frame)
        self.camera.finished.connect(self._camera_finished)

    @staticmethod
    def _position(coords) -> QPointF:
        return QPointF(43 + 1034 * coords[0], 37 + 416 * coords[1])

    def set_network(self, layout, pipes, sources, sinks, paths=None):
        self.camera.stop()
        self.timer.stop()
        self.scene().clear()
        self._pipes.clear()
        self._nodes.clear()
        self._traversal_rings.clear()
        self._node_selection = None
        self._colors.clear()
        self._peaks.clear()
        self.color_mode = "transported"
        self._selected = self._frame = None
        self._wet = ()
        self._phase = 0.0
        paths = paths or {}
        pipes = tuple(pipes)
        counts = Counter((pipe.from_node, pipe.to_node) for pipe in pipes)
        positions = defaultdict(int)
        for pipe in pipes:
            a, b = pipe.from_node, pipe.to_node
            points = [self._position(p) for p in (layout[a], *paths.get((a, b), ()), layout[b])]
            group = a, b
            if counts[group] > 1:
                offset = (positions[group] - (counts[group] - 1) / 2) * 16
                if offset:
                    points = _offset_route(points, offset)
                positions[group] += 1
            points[0] = _toward(points[0], points[1], 13)
            points[-1] = _toward(points[-1], points[-2], 13)
            line_path = QPainterPath(points[0])
            for point in points[1:]:
                line_path.lineTo(point)
            line_path.setCachingEnabled(True)
            item = self.scene().addPath(line_path)
            end = points[-1]
            base = _toward(end, points[-2], 9)
            delta = end - base
            side = QPointF(-delta.y(), delta.x()) * 0.52
            arrow = self.scene().addPolygon(QPolygonF([end, base + side, base - side]))
            arrow.setPen(Qt.PenStyle.NoPen)
            halo = self.scene().addPath(line_path)
            halo.setZValue(-1)
            halo.hide()
            pulse = self.scene().addEllipse(
                -3.8, -3.8, 7.6, 7.6, QPen(QColor(palette.CHARCOAL)), QColor(palette.WHITE),
            )
            pulse.setZValue(3)
            pulse.hide()
            length = line_path.length()
            center = line_path.pointAtPercent(line_path.percentAtLength(length / 2)) if length else points[0]
            self._pipes[pipe.id] = PipeDrawing(
                item, arrow, halo, pulse, line_path, a, b, pipe.qmax, length, center,
                len(self._pipes) * 0.17 % 1.0,
            )
            self._paint_pipe(pipe.id, palette.IDLE_PIPE)
        routes = {pipe_id: drawing.route for pipe_id, drawing in self._pipes.items()}
        for pipe_id, visible_path in separate_crossings(routes).items():
            self._pipes[pipe_id].line.setPath(visible_path)
            self._pipes[pipe_id].halo.setPath(visible_path)
        for node, position in layout.items():
            xy = self._position(position)
            self._nodes[node] = xy
            ring = self.scene().addEllipse(-19, -19, 38, 38)
            ring.setPos(xy)
            ring.setZValue(2)
            ring.hide()
            self._traversal_rings[node] = ring
            pen = QPen(QColor(palette.UPSTREAM), 1.7)
            if node in sinks:
                circle = self.scene().addRect(-10, -10, 20, 20, pen, QColor(palette.CHARCOAL))
            else:
                fill = palette.SOURCE_FILL if node in sources else palette.PANEL
                circle = self.scene().addEllipse(-10, -10, 20, 20, pen, QColor(fill))
            circle.setPos(xy)
            circle.setZValue(4)
            circle.setData(0, node)
            label = self.scene().addSimpleText(node)
            font = label.font()
            font.setPixelSize(12)
            font.setBold(True)
            label.setFont(font)
            label.setBrush(QColor(palette.WHITE if node in sinks else palette.INK))
            label.setPos(xy.x() - label.boundingRect().width() / 2, xy.y() - label.boundingRect().height() / 2)
            label.setZValue(5)
            label.setData(0, node)
        self._node_selection = self.scene().addEllipse(-15, -15, 30, 30, QPen(QColor(palette.ELECTRIC_BLUE), 2.8))
        self._node_selection.setZValue(2)
        self._node_selection.hide()
        self.fit_network()

    def select_node(self, node_id, *, reveal=False):
        if self._node_selection is None:
            return
        center = self._nodes.get(node_id)
        self._node_selection.setVisible(center is not None)
        if center is not None:
            self._node_selection.setPos(center)
            if reveal:
                self._move_camera(center, max(self.transform().m11(), self.fit_scale * 1.65))
        self.overview_changed.emit()

    def show_traversal(self, visited: list[str], current: str | None) -> None:
        visited_ids = set(visited)
        visited_pen = QPen(QColor(palette.PLOT_TRANSPORT), 2, Qt.PenStyle.DashLine)
        current_pen = QPen(QColor(palette.PLOT_TRANSPORT), 4)
        for node, ring in self._traversal_rings.items():
            ring.setVisible(node in visited_ids)
            if node in visited_ids:
                ring.setPen(current_pen if node == current else visited_pen)

    def _paint_pipe(self, pipe_id, color):
        drawing = self._pipes[pipe_id]
        pen = QPen(QColor(color), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        drawing.line.setPen(pen)
        drawing.arrow.setBrush(QColor(color))
        self._colors[pipe_id] = color

    def pipe_color(self, pipe_id):
        return self._colors.get(pipe_id, palette.IDLE_PIPE)

    def show_frame(self, frame):
        self._frame = frame
        if not self.showing_peaks:
            self._update_pipe_colors(self.color_mode)
        self._wet = tuple(pipe_id for pipe_id, state in frame.pipes.items() if state.in_transit_m3 > 1e-9)
        self._sync_flow_timer()
        self._place_pulses()

    def set_peaks(self, peaks, history):
        self._peaks = {peak.pipe_id: (peak, history.get_at(peak.peak_step).time_min) for peak in peaks}

    @property
    def showing_peaks(self):
        return self.color_mode == "peaks"

    def set_color_mode(self, mode):
        self.color_mode = mode if self._peaks else "transported"
        self._update_pipe_colors(self.color_mode)
        self._sync_flow_timer()
        self._place_pulses()

    def _update_pipe_colors(self, mode):
        changed = False
        for pipe_id, drawing in self._pipes.items():
            if mode == "peaks":
                peak, _ = self._peaks[pipe_id]
                color = utilization_color(peak.max_utilization_pct) if peak.overloaded else palette.PEAK_CONTEXT_PIPE
            elif self._frame is not None:
                state = self._frame.pipes[pipe_id]
                percent = state.demand_pct if mode == "demand" else state.transported_utilization_pct(drawing.capacity)
                color = utilization_color(percent)
            else:
                color = palette.IDLE_PIPE
            if self._colors.get(pipe_id) != color:
                self._paint_pipe(pipe_id, color)
                changed = True
        if changed:
            self.overview_changed.emit()

    def select_pipe(self, pipe_id, upstream=(), downstream=(), *, reveal=False):
        self._selected = pipe_id
        for identifier, drawing in self._pipes.items():
            if identifier == pipe_id:
                color, style, width = palette.CHARCOAL, Qt.PenStyle.SolidLine, 8
            elif identifier in upstream:
                color, style, width = palette.UPSTREAM, Qt.PenStyle.DashLine, 7
            elif identifier in downstream:
                color, style, width = palette.DOWNSTREAM, Qt.PenStyle.DotLine, 7
            else:
                drawing.halo.hide()
                continue
            drawing.halo.setPen(QPen(QColor(color), width, style, Qt.PenCapStyle.RoundCap))
            drawing.halo.setZValue(-0.5 if identifier == pipe_id else -1)
            drawing.halo.show()
        if reveal and pipe_id in self._pipes:
            point = self._pipes[pipe_id].center
            interior = self.viewport().rect().adjusted(16, 16, -16, -16)
            if not interior.contains(self.mapFromScene(point)):
                self._move_camera(point, self.transform().m11())
        self.viewport().update()
        self.overview_changed.emit()

    def drawForeground(self, painter, _rect):
        drawing = self._pipes.get(self._selected)
        if drawing is None:
            return
        # El identificador pertenece a la vista principal y mantiene su tamaño al acercar.
        painter.save()
        painter.translate(drawing.center)
        scale = 1 / self.transform().m11()
        painter.scale(scale, scale)
        font = self.font()
        font.setBold(True)
        metrics = QFontMetricsF(font)
        background = QRectF(5, -metrics.height() - 11, metrics.horizontalAdvance(self._selected) + 12,
                            metrics.height() + 5)
        painter.setFont(font)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(palette.CHARCOAL))
        painter.drawRoundedRect(background, 4, 4)
        painter.setPen(QColor(palette.WHITE))
        painter.drawText(background, Qt.AlignmentFlag.AlignCenter, self._selected)
        painter.restore()

    def render_map(self, painter, target):
        overlays = [
            item for drawing in self._pipes.values()
            for item in (drawing.halo, drawing.pulse) if item.isVisible()
        ]
        if self._node_selection is not None and self._node_selection.isVisible():
            overlays.append(self._node_selection)
        for item in overlays:
            item.hide()
        try:
            if self.color_mode != "transported":
                self._update_pipe_colors("transported")
            self.scene().render(painter, target, self.DOMAIN)
        finally:
            if self.color_mode != "transported":
                self._update_pipe_colors(self.color_mode)
            for item in overlays:
                item.show()

    def center_selection(self):
        drawing = self._pipes.get(self._selected)
        if drawing is None:
            return
        self._move_camera(drawing.center, max(self.transform().m11(), self.fit_scale * 1.65))

    def _move_camera(self, center, scale, *, fit=False):
        self.camera.stop()
        self._auto_fit = False
        self._camera_start = (self.mapToScene(self.viewport().rect().center()), self.transform().m11())
        self._camera_target = (center, scale)
        self._camera_fit = fit
        self.camera.start()

    def _camera_frame(self, progress):
        start_center, start_scale = self._camera_start
        center, scale = self._camera_target
        zoom = start_scale + (scale - start_scale) * progress
        self.setTransform(QTransform.fromScale(zoom, zoom))
        self.centerOn(start_center + (center - start_center) * progress)
        self.viewport_changed.emit()

    def _camera_finished(self):
        if self._camera_fit:
            self.fit_network()

    def zoom_center(self, factor):
        current = self.transform().m11()
        if self.camera.state() == QVariantAnimation.State.Running:
            _, current = self._camera_target
        target = min(self.fit_scale * self.MAX_ZOOM, max(self.fit_scale, current * factor))
        if target == self.fit_scale:
            self.fit_animated()
        else:
            self._move_camera(self.mapToScene(self.viewport().rect().center()), target)

    def fit_animated(self):
        self._move_camera(self.DOMAIN.center(), self.fit_scale, fit=True)

    def set_flow(self, enabled: bool, playing: bool):
        self._flow_on = enabled
        self._flow_playing = playing
        self._sync_flow_timer()
        self._place_pulses()

    def _sync_flow_timer(self):
        if self._flow_on and self._flow_playing and self._wet and not self.showing_peaks:
            if not self.timer.isActive():
                self._last_tick = monotonic()
                self.timer.start()
        else:
            self.timer.stop()

    def _animate(self):
        now = monotonic()
        elapsed = min(now - self._last_tick, 2 * self.timer.interval() / 1000)
        self._phase = (self._phase + elapsed / 1.15) % 1.0
        self._last_tick = now
        self._move_pulses()

    def _place_pulses(self):
        active = set(self._wet) if self._flow_on and not self.showing_peaks else set()
        for pipe_id, drawing in self._pipes.items():
            drawing.pulse.setVisible(pipe_id in active)
        if active:
            self._move_pulses()

    def _move_pulses(self):
        for pipe_id in self._wet:
            drawing = self._pipes[pipe_id]
            drawing.pulse.setPos(drawing.pulse_position((self._phase + drawing.phase_offset) % 1.0))

    def fit_network(self):
        self.camera.stop()
        self._auto_fit = True
        self.fitInView(self.DOMAIN, Qt.AspectRatioMode.KeepAspectRatio)
        self.fit_scale = self.transform().m11()
        self.viewport_changed.emit()

    def change_zoom(self, factor, anchor: QPoint | None = None):
        self.camera.stop()
        current = self.transform().m11()
        target = min(self.fit_scale * self.MAX_ZOOM, max(self.fit_scale, current * factor))
        if abs(target - current) < 1e-8:
            return
        if target == self.fit_scale:
            self.fit_network()
            return
        center = self.viewport().rect().center()
        anchor = center if anchor is None else anchor
        screen_position = self.mapToScene(anchor)
        self._auto_fit = False
        self.scale(target / current, target / current)
        displacement = screen_position - self.mapToScene(anchor)
        self.centerOn(self.mapToScene(center) + displacement)
        self.viewport_changed.emit()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.change_zoom(1.18 ** (delta / 120), event.position().toPoint())
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._auto_fit:
            self.fit_network()
        elif self.camera.state() != QVariantAnimation.State.Running:
            # El tamaño máximo excluye la aparición de barras durante el zoom.
            area = self.maximumViewportSize()
            if area.width() > 4 and area.height() > 4:
                self.fit_scale = min((area.width() - 4) / self.DOMAIN.width(),
                                     (area.height() - 4) / self.DOMAIN.height())

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.viewport_changed.emit()

    def mousePressEvent(self, event):
        self.camera.stop()
        self._start = event.position().toPoint()
        self._dragged = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._dragged |= (event.position().toPoint() - self._start).manhattanLength() > 5
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        point = event.position().toPoint()
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and not self._dragged:
            if (point - self._start).manhattanLength() <= 5:
                node = self._node_at(point)
                if node is not None:
                    self.node_selected.emit(node)
                else:
                    self.pipe_selected.emit(self._pipe_at(point))

    def _node_at(self, position: QPoint) -> str | None:
        item = self.itemAt(position)
        return item.data(0) if item is not None else None

    def _pipe_at(self, position: QPoint) -> str | None:
        point = self.mapToScene(position)
        tolerance = self.PIPE_CLICK_RADIUS / self.transform().m11()
        nearest_id, nearest_distance = None, tolerance
        for pipe_id, drawing in self._pipes.items():
            visible = drawing.line.path()
            bounds = visible.boundingRect().adjusted(-tolerance, -tolerance, tolerance, tolerance)
            if bounds.contains(point):
                distance = min((_segment_distance(point, line.p1(), line.p2())
                                for line in path_segments(visible)), default=tolerance)
                if distance < nearest_distance:
                    nearest_id, nearest_distance = pipe_id, distance
        return nearest_id

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            node = self._node_at(event.pos())
            if node is not None:
                QToolTip.showText(event.globalPos(), f"Nodo {node} · Haz clic para consultar la ficha", self.viewport())
                return True
            pipe_id = self._pipe_at(event.pos())
            if pipe_id is None:
                QToolTip.hideText()
            else:
                drawing = self._pipes[pipe_id]
                message = f"{pipe_id} · {drawing.source} → {drawing.target}\nCapacidad: {drawing.capacity:.6f} m³/s"
                if self.showing_peaks:
                    peak, minute = self._peaks[pipe_id]
                    message += f"\nPico de demanda: {peak.max_utilization_pct:.2f} % en el minuto {minute:g}"
                elif self._frame is not None:
                    state = self._frame.pipes[pipe_id]
                    use = state.transported_utilization_pct(drawing.capacity)
                    message += (f"\nUtilización transportada: {use:.2f} %"
                                f"\nDemanda: {state.demand_pct:.2f} %"
                                f"\nTransportado: {state.transported_m3_s:.6f} m³/s")
                QToolTip.showText(event.globalPos(), message, self.viewport())
            return True
        return super().viewportEvent(event)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor(palette.SHEET))
        painter.setPen(QPen(QColor(palette.GRID), 0))
        if self.transform().m11() >= 0.22:
            for x in range(int(rect.left()) // 26 * 26, int(rect.right()) + 1, 26):
                painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
            for y in range(int(rect.top()) // 26 * 26, int(rect.bottom()) + 1, 26):
                painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))


class MiniMap(QGraphicsView):
    def __init__(self, main):
        super().__init__(main.scene())
        self.main = main
        self.setSceneRect(main.DOMAIN)
        self.setFixedSize(150, 86)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setToolTip("Haz clic o arrastra para desplazar el grafo")
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.NoViewportUpdate)
        self.setBackgroundBrush(QColor(palette.SHEET))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        main.viewport_changed.connect(self.viewport().update)
        main.overview_changed.connect(self.viewport().update)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def drawForeground(self, painter, _rect):
        visible = self.main.mapToScene(self.main.viewport().rect()).boundingRect()
        selection = self.sceneRect().intersected(visible)
        if selection.isEmpty():
            return
        entire_map, mask = QPainterPath(), QPainterPath()
        entire_map.addRect(self.sceneRect())
        mask.addRect(selection)
        shade = QColor(palette.CHARCOAL)
        shade.setAlpha(32)
        painter.fillPath(entire_map.subtracted(mask), shade)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(palette.ELECTRIC_BLUE), 0))
        painter.drawRect(selection)

    def _pan_main(self, event):
        target = self.mapToScene(event.position().toPoint())
        if self.sceneRect().contains(target):
            self.main.camera.stop()
            self.main.centerOn(target)
            self.viewport().update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            self._pan_main(event)
            event.accept()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton:
            self._pan_main(event)
            event.accept()

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        event.accept()


class NetworkPanel(Surface):
    traversal_requested = Signal(str, str)

    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        tools.addWidget(heading("Grafo de la red"))
        tools.addStretch()
        self.canvas = NetworkCanvas()
        for label, callback, icon in (
            ("−", lambda: self.canvas.zoom_center(1 / 1.18), None),
            ("+", lambda: self.canvas.zoom_center(1.18), None),
            ("Ajustar", self.canvas.fit_animated, "fit-to-screen-outline"),
        ):
            tools.addWidget(action(label, callback, icon=icon))
        self.center_button = action("Enfocar", self.canvas.center_selection, icon="crosshairs")
        self.center_button.setToolTip("Acerca y centra la tubería seleccionada")
        self.center_button.setEnabled(False)
        tools.addWidget(self.center_button)
        zoom = QLabel("100 %")
        zoom.setMinimumWidth(40)
        self.canvas.viewport_changed.connect(
            lambda: zoom.setText(f"{100 * self.canvas.transform().m11() / self.canvas.fit_scale:.0f} %")
        )
        tools.addWidget(zoom)
        self.minimap_toggle = QCheckBox("Minimapa")
        self.minimap_toggle.setChecked(True)
        self.connections = QCheckBox("Conexiones")
        self.flow = QCheckBox("Animar flujo")
        for button in (self.minimap_toggle, self.connections, self.flow):
            tools.addWidget(button)
        layout.addLayout(tools)
        views = QWidget()
        grid = QGridLayout(views)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.canvas, 0, 0)
        self.minimap = MiniMap(self.canvas)
        grid.addWidget(self.minimap, 0, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)
        self.minimap_toggle.toggled.connect(self.minimap.setVisible)
        layout.addWidget(views, 1)

        self.traversal_origin: str | None = None
        self.traversal_order: list[str] = []
        self.traversal_step = 0
        traversal_controls = QHBoxLayout()
        self.traversal_algorithm = QComboBox()
        self.traversal_algorithm.setAccessibleName("Algoritmo de recorrido")
        self.traversal_algorithm.addItems(["BFS", "DFS"])
        self.traversal_algorithm.currentIndexChanged.connect(self.clear_traversal)
        self.traversal_start = action("Iniciar", self._request_traversal)
        self.traversal_previous = action("Anterior", lambda: self._move_traversal(-1))
        self.traversal_next = action("Siguiente", lambda: self._move_traversal(1))
        self.traversal_clear = action("Limpiar", self.clear_traversal)
        self.traversal_status = QLabel()
        traversal_controls.addWidget(QLabel("Recorrido"))
        traversal_controls.addWidget(self.traversal_algorithm)
        for button in (self.traversal_start, self.traversal_previous, self.traversal_next, self.traversal_clear):
            traversal_controls.addWidget(button)
        traversal_controls.addWidget(self.traversal_status, 1)
        layout.addLayout(traversal_controls)
        self.traversal_sequence = QLineEdit(readOnly=True)
        self.traversal_sequence.setAccessibleName("Orden de visita")
        self.traversal_sequence.setToolTip("En el mapa, el nodo actual tiene un anillo continuo y los visitados uno discontinuo.")
        layout.addWidget(self.traversal_sequence)
        self.clear_traversal()

        map_controls = QHBoxLayout()
        self.view_mode = QComboBox()
        self.view_mode.setAccessibleName("Vista del grafo")
        self.view_mode.addItem("Uso transportado actual", "transported")
        self.view_mode.addItem("Demanda actual", "demand")
        self.view_mode.addItem("Picos del escenario", "peaks")
        self.view_mode.setEnabled(False)
        self.view_mode.currentIndexChanged.connect(self._change_view_mode)
        self.view_note = label_style(QLabel(), color=palette.MUTED, size=9)
        self.view_note.setWordWrap(True)
        map_controls.addWidget(self.view_mode)
        map_controls.addWidget(self.view_note, 1)
        layout.addLayout(map_controls)
        self._overload_count = 0
        self._change_view_mode()

        legend = QHBoxLayout()
        legend.setSpacing(13)
        self.highlight_source = label_style(QLabel("Aguas arriba · línea discontinua"), color=palette.UPSTREAM)
        self.highlight_target = label_style(QLabel("Aguas abajo · línea punteada"), color=palette.DOWNSTREAM)
        legend.addWidget(self.highlight_source)
        legend.addWidget(self.highlight_target)
        legend.addStretch()
        layout.addLayout(legend)
        self.highlight_source.hide()
        self.highlight_target.hide()

    def _request_traversal(self) -> None:
        if self.traversal_origin is not None:
            self.traversal_requested.emit(self.traversal_algorithm.currentText(), self.traversal_origin)

    def set_traversal_origin(self, node_id: str | None) -> None:
        if node_id != self.traversal_origin:
            self.traversal_origin = node_id
            self.clear_traversal()

    def show_traversal(self, order: list[str]) -> None:
        self.traversal_order = order
        self.traversal_step = 0
        self._refresh_traversal()

    def clear_traversal(self) -> None:
        self.show_traversal([])

    def _move_traversal(self, offset: int) -> None:
        step = self.traversal_step + offset
        if 0 <= step < len(self.traversal_order):
            self.traversal_step = step
            self._refresh_traversal()

    def _refresh_traversal(self) -> None:
        step = self.traversal_step
        count = len(self.traversal_order)
        visited = self.traversal_order[:step + 1]
        self.canvas.show_traversal(visited, visited[-1] if visited else None)
        self.traversal_sequence.setText(" → ".join(visited))
        self.traversal_sequence.setVisible(bool(visited))
        self.traversal_start.setEnabled(self.traversal_origin is not None)
        self.traversal_previous.setEnabled(step > 0)
        self.traversal_next.setEnabled(step + 1 < count)
        self.traversal_clear.setEnabled(bool(visited))
        status = "Selecciona un nodo de origen"
        if self.traversal_origin is not None:
            status = f"Origen {self.traversal_origin}"
            if visited:
                status += f" · Paso {step + 1} de {count}"
        self.traversal_status.setText(status)

    def set_peaks(self, peaks, history):
        self.canvas.set_peaks(peaks, history)
        self._overload_count = sum(peak.overloaded for peak in peaks)
        self.view_mode.setEnabled(bool(peaks))
        if not peaks:
            self.view_mode.setCurrentIndex(0)
        self._change_view_mode()

    def _change_view_mode(self):
        self.canvas.set_color_mode(self.view_mode.currentData())
        self.flow.setEnabled(not self.canvas.showing_peaks)
        if self.canvas.showing_peaks:
            label = f"Demanda >100 %: {self._overload_count} tuberías · Haz clic para ir al pico."
        else:
            label = "Un corte en la línea indica un cruce sin conexión."
        self.view_note.setText(label)

    def select_pipe(self, pipe_id, upstream, downstream, *, reveal=False):
        self.center_button.setEnabled(pipe_id is not None)
        self.highlight_source.setVisible(bool(upstream))
        self.highlight_target.setVisible(bool(downstream))
        self.canvas.select_pipe(pipe_id, upstream, downstream, reveal=reveal)
