"""Componentes visuales del panel hechos con widgets y pintura de Qt."""

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPalette, QPen
from PySide6.QtWidgets import QFrame, QLabel, QProxyStyle, QPushButton, QStyle

from bicentenario.qt_view import palette as p

try:
    import qtawesome
except ModuleNotFoundError:
    qtawesome = None


def _paint_button_label(painter, bounds, text, icon, color, *, centered=False):
    painter.setPen(QColor(color))
    if icon is not None:
        icon_size, gap = 15, 7
        x = bounds.left()
        if centered:
            content_width = icon_size + gap + painter.fontMetrics().horizontalAdvance(text)
            x = round(bounds.center().x() - content_width / 2)
        icon_rect = QRect(round(x), round(bounds.center().y() - icon_size / 2), icon_size, icon_size)
        qtawesome.icon(f"mdi6.{icon}", color=color).paint(painter, icon_rect)
        bounds.setLeft(x + icon_size + gap)
        centered = False
    alignment = Qt.AlignmentFlag.AlignCenter if centered else Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
    painter.drawText(bounds, alignment, text)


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
    def __init__(self, text, *, primary=False, icon=None):
        super().__init__(text)
        self._primary = primary
        self._glyph = icon if qtawesome is not None else None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def sizeHint(self):
        metrics = self.fontMetrics()
        gutter = 44 if self._glyph else 22
        return QSize(max(31, metrics.horizontalAdvance(self.text()) + gutter), max(30, metrics.height() + 12))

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
        painter.setFont(self.font())
        _paint_button_label(painter, rect, self.text(), self._glyph, foreground, centered=True)


def action(label, callback, *, primary=False, icon=None) -> QPushButton:
    button = ActionButton(label, primary=primary, icon=icon)
    button.clicked.connect(callback)
    return button


class NavigationButton(QPushButton):
    def __init__(self, text, icon=None):
        super().__init__(text)
        self._glyph = icon if qtawesome is not None else None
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
        font = self.font()
        font.setBold(selected)
        painter.setFont(font)
        foreground = p.WHITE if selected else p.SAND
        _paint_button_label(painter, bounds.adjusted(13, 0, -8, 0), self.text(), self._glyph, foreground)
