"""Componentes visuales del panel hechos con widgets y pintura de Qt."""

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import QFrame, QLabel, QPushButton

from bicentenario.view import palette as p


class Surface(QFrame):
    """Superficie de un panel, con fondo y bordes dibujados desde Python."""

    def __init__(self, *, background=p.WHITE, border=p.BORDER, radius=9):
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
            background = p.HOVER_DARK if self.underMouse() or self.isDown() else p.PRIMARY
            foreground, border = p.WHITE, background
        else:
            background = p.WASH if self.isDown() else p.HOVER if self.underMouse() else p.WHITE
            foreground, border = p.INK, p.BORDER
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(QPen(QColor(p.SAPPHIRE if self.hasFocus() else border)))
        painter.setBrush(QColor(background))
        painter.drawRoundedRect(rect, 6, 6)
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
            painter.setBrush(QColor(p.PRIMARY if selected else "#1D394D"))
            painter.drawRoundedRect(bounds, 7, 7)
        if self.hasFocus():
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(p.SKY), 1, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(bounds.adjusted(2, 2, -2, -2), 5, 5)
        painter.setPen(QColor(p.WHITE if selected else p.HEADER_MUTED))
        font = self.font()
        font.setBold(selected)
        painter.setFont(font)
        painter.drawText(bounds.adjusted(13, 0, -8, 0),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
