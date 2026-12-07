"""Vista vectorial de la red. El trazado y los estados provienen del modelo propio."""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPainterPathStroker, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGraphicsPathItem, QGraphicsScene, QGraphicsView,
    QGridLayout, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget,
)

from bicentenario.view.color_scale import NO_DATA_COLOR, utilization_color
from bicentenario.view import palette


class EdgeItem(QGraphicsPathItem):
    def shape(self):
        hit = QPainterPathStroker()
        hit.setWidth(14)
        return hit.createStroke(self.path())


@dataclass
class PipeDrawing:
    line: EdgeItem
    arrow: object
    halo: object
    pulse: object


def _toward(start: QPointF, end: QPointF, distance: float) -> QPointF:
    delta = end - start
    length = (delta.x() ** 2 + delta.y() ** 2) ** 0.5
    return start + delta * (min(distance, length / 3) / length) if length else start


class NetworkCanvas(QGraphicsView):
    pipe_selected = Signal(object)
    viewport_changed = Signal()
    DOMAIN = QRectF(0, 0, 1120, 490)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(QGraphicsScene(self))
        self.setSceneRect(self.DOMAIN)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._pipes: dict[str, PipeDrawing] = {}
        self._colors: dict[str, str] = {}
        self._selected = None
        self._label = None
        self._auto_fit = True
        self.fit_scale = 1.0
        self._start = QPoint()
        self._wet: tuple[str, ...] = ()
        self._flow_on = False
        self._phase = 0.0
        self._last_tick = 0.0
        self.timer = QTimer(self, interval=32)
        self.timer.timeout.connect(self._animate)

    @staticmethod
    def _position(coords) -> QPointF:
        return QPointF(43 + 1034 * coords[0], 37 + 416 * coords[1])

    def set_network(self, layout, pipes, sources, sinks, paths=None):
        self.timer.stop()
        self.scene().clear()
        self._pipes.clear()
        self._colors.clear()
        self._selected = self._label = None
        self._wet = ()
        self._phase = 0.0
        paths = paths or {}
        for pipe in pipes:
            a, b = pipe.from_node, pipe.to_node
            points = [self._position(p) for p in (layout[a], *paths.get((a, b), ()), layout[b])]
            points[0] = _toward(points[0], points[1], 13)
            points[-1] = _toward(points[-1], points[-2], 13)
            line_path = QPainterPath(points[0])
            for point in points[1:]:
                line_path.lineTo(point)
            item = EdgeItem(line_path)
            item.setData(0, pipe.id)
            self.scene().addItem(item)
            end = points[-1]
            base = _toward(end, points[-2], 9)
            delta = end - base
            side = QPointF(-delta.y(), delta.x()) * 0.52
            arrow = self.scene().addPolygon(QPolygonF([end, base + side, base - side]))
            arrow.setPen(Qt.PenStyle.NoPen)
            arrow.setData(0, pipe.id)
            halo = self.scene().addPath(line_path)
            halo.setZValue(-1)
            halo.hide()
            pulse = self.scene().addEllipse(-3.8, -3.8, 7.6, 7.6, QPen(QColor(palette.HEADER)), QColor("white"))
            pulse.setZValue(3)
            pulse.hide()
            self._pipes[pipe.id] = PipeDrawing(item, arrow, halo, pulse)
            self._paint_pipe(pipe.id, NO_DATA_COLOR)
        for node, position in layout.items():
            xy = self._position(position)
            pen = QPen(QColor(palette.SAPPHIRE), 1.7)
            if node in sinks:
                circle = self.scene().addRect(-10, -10, 20, 20, pen, QColor(palette.HEADER))
            else:
                fill = palette.AQUA if node in sources else palette.WHITE
                circle = self.scene().addEllipse(-10, -10, 20, 20, pen, QColor(fill))
            circle.setPos(xy)
            circle.setZValue(4)
            label = self.scene().addSimpleText(node)
            font = label.font()
            font.setPixelSize(12)
            font.setBold(True)
            label.setFont(font)
            label.setBrush(QColor(palette.WHITE if node in sinks else palette.INK))
            label.setPos(xy.x() - label.boundingRect().width() / 2, xy.y() - label.boundingRect().height() / 2)
            label.setZValue(5)
        self.fit_network()

    def _paint_pipe(self, pipe_id, color):
        drawing = self._pipes[pipe_id]
        pen = QPen(QColor(color), 2.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        drawing.line.setPen(pen)
        drawing.arrow.setBrush(QColor(color))
        self._colors[pipe_id] = color

    def show_frame(self, frame):
        for pipe_id, state in frame.pipes.items():
            color = utilization_color(state.utilization_pct)
            if self._colors.get(pipe_id) != color:
                self._paint_pipe(pipe_id, color)
        self._wet = tuple(pipe_id for pipe_id, state in frame.pipes.items() if state.in_transit_m3 > 1e-9)
        self._place_pulses()

    def select_pipe(self, pipe_id, upstream=(), downstream=(), *, reveal=False):
        self._selected = pipe_id
        for identifier, drawing in self._pipes.items():
            color = (palette.HEADER if identifier == pipe_id else palette.UPSTREAM if identifier in upstream
                     else palette.DOWNSTREAM if identifier in downstream else None)
            drawing.halo.setVisible(color is not None)
            if color is not None:
                style = Qt.PenStyle.SolidLine if identifier == pipe_id else Qt.PenStyle.DashLine
                drawing.halo.setPen(QPen(QColor(color), 7, style, Qt.PenCapStyle.RoundCap))
        if self._label is not None:
            self.scene().removeItem(self._label)
            self._label = None
        if pipe_id in self._pipes:
            point = self._pipes[pipe_id].line.path().pointAtPercent(0.5)
            self._label = self.scene().addSimpleText(pipe_id)
            font = self._label.font()
            font.setBold(True)
            self._label.setFont(font)
            self._label.setBrush(QColor(palette.HEADER))
            self._label.setPos(point + QPointF(4, -22))
            self._label.setZValue(6)
            if reveal and not self.viewport().rect().contains(self.mapFromScene(point)):
                self.centerOn(point)
                self.viewport_changed.emit()

    def set_flow(self, enabled: bool, playing: bool):
        self._flow_on = enabled
        if enabled and playing and not self.timer.isActive():
            self._last_tick = monotonic()
            self.timer.start()
        elif not (enabled and playing):
            self.timer.stop()
        self._place_pulses()

    def _animate(self):
        now = monotonic()
        self._phase = (self._phase + (now - self._last_tick) / 0.9) % 1.0
        self._last_tick = now
        self._place_pulses()

    def _place_pulses(self):
        active = set(self._wet) if self._flow_on else set()
        for pipe_id, drawing in self._pipes.items():
            visible = pipe_id in active
            drawing.pulse.setVisible(visible)
            if visible:
                path = drawing.line.path()
                distance = (0.04 + 0.92 * self._phase) * path.length()
                drawing.pulse.setPos(path.pointAtPercent(path.percentAtLength(distance)))

    def fit_network(self):
        self._auto_fit = True
        self.fitInView(self.DOMAIN, Qt.AspectRatioMode.KeepAspectRatio)
        self.fit_scale = self.transform().m11()
        self.viewport_changed.emit()

    def change_zoom(self, factor):
        scale = self.transform().m11()
        if 0.06 <= scale * factor <= 7:
            self._auto_fit = False
            self.scale(factor, factor)
            self.viewport_changed.emit()

    def wheelEvent(self, event):
        delta = event.angleDelta().y()
        if delta:
            self.change_zoom(1.18 ** (delta / 120))
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._auto_fit:
            self.fit_network()

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.viewport_changed.emit()

    def mousePressEvent(self, event):
        self._start = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        point = event.position().toPoint()
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and (point - self._start).manhattanLength() <= 5:
            match = next((item.data(0) for item in self.items(point) if item.data(0) is not None), None)
            self.pipe_selected.emit(match)

    def drawBackground(self, painter, rect):
        painter.fillRect(rect, QColor(palette.SHEET))
        painter.setPen(QPen(QColor(palette.GRID_MINOR), 0))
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
        self.setFixedSize(156, 88)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setBackgroundBrush(QColor(palette.SHEET))
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        main.viewport_changed.connect(self.viewport().update)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fitInView(self.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def drawForeground(self, painter, _rect):
        visible = self.main.mapToScene(self.main.viewport().rect()).boundingRect()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(palette.SAPPHIRE), 0))
        painter.drawRect(self.sceneRect().intersected(visible))

    def mousePressEvent(self, event):
        self.main.centerOn(self.mapToScene(event.position().toPoint()))
        self.viewport().update()


class NetworkPanel(QFrame):
    def __init__(self):
        super().__init__()
        self.setProperty("card", True)
        layout = QVBoxLayout(self)
        tools = QHBoxLayout()
        title = QLabel("Grafo de la red")
        title.setProperty("role", "section")
        tools.addWidget(title)
        tools.addStretch()
        self.canvas = NetworkCanvas()
        for label, callback in (
            ("−", lambda: self.canvas.change_zoom(1 / 1.18)),
            ("+", lambda: self.canvas.change_zoom(1.18)),
            ("Ajustar", self.canvas.fit_network),
        ):
            button = QPushButton(label)
            button.clicked.connect(callback)
            tools.addWidget(button)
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
