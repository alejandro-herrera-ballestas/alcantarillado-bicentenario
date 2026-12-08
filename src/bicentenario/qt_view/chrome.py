"""Componentes visuales del panel hechos con widgets y pintura de Qt."""

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QFrame, QLabel, QProxyStyle, QPushButton, QStyle

from bicentenario.qt_view import palette as p


class DesktopStyle(QProxyStyle):
    def __init__(self):
        super().__init__("Fusion")

    def drawPrimitive(self, element, option, painter, widget=None):
        if element != QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            super().drawPrimitive(element, option, painter, widget)
            return

        state = option.state
        checked = bool(state & QStyle.StateFlag.State_On)
        partial = bool(state & QStyle.StateFlag.State_NoChange)
        enabled = bool(state & QStyle.StateFlag.State_Enabled)
        fill, border, mark = p.PANEL, p.CONTROL_BORDER, p.WHITE
        if not enabled:
            fill, border, mark = p.DISABLED_BG, p.BORDER, p.DISABLED_FG
        elif checked or partial:
            fill = border = p.ELECTRIC_BLUE
        elif state & QStyle.StateFlag.State_MouseOver:
            fill, border = p.HOVER, p.ACCENT_INK

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bounds = QRectF(option.rect).adjusted(1, 1, -1, -1)
        painter.setBrush(QColor(fill))
        painter.setPen(QPen(QColor(border)))
        painter.drawRoundedRect(bounds, 3, 3)
        if checked or partial:
            painter.setPen(QPen(QColor(mark), 1.6, Qt.PenStyle.SolidLine,
                                 Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            center = bounds.center()
            if partial:
                painter.drawLine(center + QPointF(-3, 0), center + QPointF(3, 0))
            else:
                tick = QPainterPath(center + QPointF(-3.2, 0))
                tick.lineTo(center + QPointF(-0.8, 2.5))
                tick.lineTo(center + QPointF(3.5, -2.7))
                painter.drawPath(tick)
        painter.restore()


class Surface(QFrame):
    """Superficie de un panel, con fondo y bordes dibujados desde Python."""

    def __init__(self, *, background=p.PANEL, border=p.BORDER, radius=9):
        super().__init__()
        self._background = QColor(background)
        self._border = QColor(border) if border else None
        self._radius = radius

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self._border) if self._border is not None else Qt.PenStyle.NoPen)
        painter.setBrush(self._background)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.drawRoundedRect(rect, self._radius, self._radius)


def label_style(widget: QLabel, *, color=p.INK, size=None, bold=False) -> QLabel:
    font = widget.font()
    if size is not None:
        font.setPointSize(size)
    font.setBold(bold)
    widget.setFont(font)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.WindowText, QColor(color))
    widget.setPalette(palette)
    return widget


def heading(text, size=12, color=p.INK) -> QLabel:
    return label_style(QLabel(text), size=size, color=color, bold=True)


class ActionButton(QPushButton):
    def __init__(self, text, *, primary=False):
        super().__init__(text)
        self._primary = primary
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self):
        metrics = self.fontMetrics()
        return QSize(max(31, metrics.horizontalAdvance(self.text()) + 22), max(30, metrics.height() + 12))

    minimumSizeHint = sizeHint

    def paintEvent(self, event):
        if not self.isEnabled():
            background, foreground, border = p.DISABLED_BG, p.DISABLED_FG, p.BORDER
        elif self._primary:
            background = p.ACCENT_HOVER if self.underMouse() or self.isDown() else p.ELECTRIC_BLUE
            foreground, border = p.WHITE, background
        else:
            background = p.PRESSED if self.isDown() else p.HOVER if self.underMouse() else p.PANEL
            foreground, border = p.INK, p.BORDER
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(border)))
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(rect, 6, 6)
        if self.hasFocus():
            focus_color = p.WHITE if self._primary else p.ACCENT_INK
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(focus_color), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(rect.adjusted(3, 3, -3, -3), 4, 4)
        painter.setPen(QColor(foreground))
        painter.setFont(self.font())
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text())


def action(label, callback, *, primary=False) -> QPushButton:
    button = ActionButton(label, primary=primary)
    button.clicked.connect(callback)
    return button


class NavigationButton(QPushButton):
    def __init__(self, text):
        super().__init__(text)
        self.setCheckable(True)
        self.setMinimumHeight(39)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        selected = self.isChecked()
        bounds = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if selected or self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(p.ELECTRIC_BLUE if selected else p.NAV_HOVER))
            painter.drawRoundedRect(bounds, 7, 7)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(p.WHITE if selected else p.SAND), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(bounds.adjusted(2, 2, -2, -2), 5, 5)
        painter.setPen(QColor(p.WHITE if selected else p.SAND))
        font = self.font()
        font.setBold(selected)
        painter.setFont(font)
        painter.drawText(bounds.adjusted(13, 0, -8, 0),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
