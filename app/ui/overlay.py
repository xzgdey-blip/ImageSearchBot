from __future__ import annotations

from PyQt5.QtCore import Qt, QRect, QPoint, pyqtSignal
from PyQt5.QtGui import QColor, QPainter, QPen, QFont
from PyQt5.QtWidgets import QWidget, QApplication


class RegionSelector(QWidget):
    """Fullscreen translucent overlay to select a screen region."""

    region_selected = pyqtSignal(int, int, int, int)  # x1,y1,x2,y2 in global/screen coords
    cancelled = pyqtSignal()

    def __init__(self):
        super().__init__(None)
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setWindowState(Qt.WindowFullScreen)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setCursor(Qt.CrossCursor)
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        # cover virtual desktop
        geo = QRect()
        for screen in QApplication.screens():
            geo = geo.united(screen.geometry())
        self.setGeometry(geo)
        self._offset = geo.topLeft()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(0, 0, 0, 90))
        if self._origin and self._current:
            r = QRect(self._origin, self._current).normalized()
            # clear selection area
            p.setCompositionMode(QPainter.CompositionMode_Clear)
            p.fillRect(r, QColor(0, 0, 0, 0))
            p.setCompositionMode(QPainter.CompositionMode_SourceOver)
            p.setPen(QPen(QColor(0, 200, 255), 2))
            p.drawRect(r)
            # label
            p.setPen(QColor(255, 255, 255))
            p.setFont(QFont("Consolas", 10))
            x1 = r.left() + self._offset.x()
            y1 = r.top() + self._offset.y()
            x2 = r.right() + self._offset.x()
            y2 = r.bottom() + self._offset.y()
            p.drawText(r.left() + 4, max(14, r.top() - 6), f"({x1}, {y1}) - ({x2}, {y2})  {r.width()}x{r.height()}")
        else:
            p.setPen(QColor(255, 255, 255))
            p.setFont(QFont("Segoe UI", 14))
            p.drawText(self.rect(), Qt.AlignCenter, "Зажмите ЛКМ и выделите область. Esc — отмена.")
        p.end()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._origin = event.pos()
            self._current = event.pos()
            self.update()

    def mouseMoveEvent(self, event):
        if self._origin is not None:
            self._current = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._origin and self._current:
            r = QRect(self._origin, self._current).normalized()
            self.hide()
            x1 = r.left() + self._offset.x()
            y1 = r.top() + self._offset.y()
            x2 = r.right() + self._offset.x()
            y2 = r.bottom() + self._offset.y()
            # ensure min size
            if abs(x2 - x1) < 5 or abs(y2 - y1) < 5:
                self.cancelled.emit()
            else:
                self.region_selected.emit(int(x1), int(y1), int(x2), int(y2))
            self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.hide()
            self.cancelled.emit()
            self.close()
