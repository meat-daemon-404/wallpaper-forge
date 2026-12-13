from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QGridLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from core.annotate import ImageOpError
from gui.styles import ACCENT, BG, BORDER


class CropDialog(QDialog):
    """Rubber-band crop on a scaled image preview."""

    def __init__(self, image_path: Path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("裁剪")
        self.resize(720, 520)
        self.image_path = Path(image_path)
        self._pix = QPixmap(str(self.image_path))
        if self._pix.isNull():
            raise ImageOpError(f"无法预览图片: {self.image_path.name}")
        # A user image named *@2x.png is not a high-DPI UI asset.
        self._pix.setDevicePixelRatio(1.0)
        self._origin: tuple[int, int] | None = None
        self._current: tuple[int, int] | None = None
        self.box: tuple[int, int, int, int] | None = None

        layout = QVBoxLayout(self)
        self.canvas = QLabel()
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas.setMinimumSize(400, 300)
        self.canvas.setStyleSheet(f"background: {BG}; border: 1px solid {BORDER};")
        layout.addWidget(self.canvas, 1)

        self.info = QLabel("在图片上按住鼠标左键拖拽选择区域")
        self.info.setObjectName("mutedText")
        layout.addWidget(self.info)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._scaled_cache: QPixmap | None = None
        self._scaled_key: tuple[int, int] | None = None
        self.canvas.installEventFilter(self)
        self._redraw()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.canvas and event.type() == QEvent.Type.Resize:
            self._redraw()
        return super().eventFilter(watched, event)

    def mousePressEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        self.box = None
        self._origin = (pos.x(), pos.y())
        self._current = self._origin
        self._redraw()

    def mouseMoveEvent(self, event) -> None:
        if self._origin is None:
            return
        pos = event.position().toPoint()
        self._current = (pos.x(), pos.y())
        self._redraw()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._origin is None:
            return
        pos = event.position().toPoint()
        self._current = (pos.x(), pos.y())
        self.box = self._to_image_box(self._origin, self._current)
        if self.box:
            left, top, right, bottom = self.box
            self.info.setText(f"已选区域：{right - left} × {bottom - top} 像素")
        else:
            self._origin = None
            self.info.setText("请先框选裁剪区域")
        self._redraw()
        self._origin = self._current = None

    def _label_geometry(self) -> tuple[int, int, QPixmap]:
        area = self.canvas.contentsRect()
        size = area.size().boundedTo(self._pix.size())
        key = (size.width(), size.height())
        if self._scaled_cache is None or self._scaled_key != key:
            self._scaled_cache = self._pix.scaled(
                size,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self._scaled_key = key
        scaled = self._scaled_cache
        ox = area.x() + (area.width() - scaled.width()) // 2
        oy = area.y() + (area.height() - scaled.height()) // 2
        return ox, oy, scaled

    def _canvas_point(self, point: tuple[int, int]) -> tuple[int, int]:
        # QLabel forwards mouse events to the dialog, but we paint in label coordinates.
        pos = self.canvas.mapFrom(self, QPoint(*point))
        return pos.x(), pos.y()

    def _to_image_box(self, a: tuple[int, int], b: tuple[int, int]):
        ox, oy, scaled = self._label_geometry()
        x1, y1 = self._canvas_point(a)
        x2, y2 = self._canvas_point(b)
        width, height = self._pix.width(), self._pix.height()
        left = max(0, (min(x1, x2) - ox) * width // scaled.width())
        top = max(0, (min(y1, y2) - oy) * height // scaled.height())
        right = min(width, (max(x1, x2) - ox) * width // scaled.width())
        bottom = min(height, (max(y1, y2) - oy) * height // scaled.height())
        if right - left < 2 or bottom - top < 2:
            return None
        return (left, top, right, bottom)

    def _redraw(self) -> None:
        ox, oy, scaled = self._label_geometry()
        canvas = QPixmap(self.canvas.size())
        canvas.fill(QColor(BG))
        painter = QPainter(canvas)
        painter.drawPixmap(ox, oy, scaled)
        rect = None
        if self._origin and self._current:
            x1, y1 = self._canvas_point(self._origin)
            x2, y2 = self._canvas_point(self._current)
            rect = (
                min(x1, x2),
                min(y1, y2),
                abs(x2 - x1),
                abs(y2 - y1),
            )
        elif self.box is not None:
            # Reproject the committed source pixels after the preview changes size.
            left, top, right, bottom = self.box
            width, height = self._pix.width(), self._pix.height()
            x1 = ox + round(left * scaled.width() / width)
            y1 = oy + round(top * scaled.height() / height)
            x2 = ox + round(right * scaled.width() / width)
            y2 = oy + round(bottom * scaled.height() / height)
            rect = (x1, y1, x2 - x1, y2 - y1)
        if rect is not None:
            painter.setPen(QColor(ACCENT))
            selection = QColor(ACCENT)
            selection.setAlpha(60)
            painter.setBrush(selection)
            painter.drawRect(*rect)
        painter.end()
        self.canvas.setPixmap(canvas)

    def _accept(self) -> None:
        if self.box is None and self._origin and self._current:
            self.box = self._to_image_box(self._origin, self._current)
        if self.box is None:
            self.info.setText("请先框选裁剪区域")
            return
        self.accept()

    @staticmethod
    def get_box(parent, image_path: Path) -> tuple[int, int, int, int] | None:
        try:
            dlg = CropDialog(image_path, parent)
        except ImageOpError:
            return None
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.box
        return None


class WatermarkDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("水印")
        self.resize(480, 360)
        self.params: dict | None = None
        self.mark_path: Path | None = None

        layout = QVBoxLayout(self)
        tabs = QTabWidget()

        # text tab
        text_tab = QWidget()
        g = QGridLayout(text_tab)
        g.addWidget(QLabel("文字内容"), 0, 0)
        self.text_edit = QLineEdit("我的壁纸")
        g.addWidget(self.text_edit, 0, 1)
        g.addWidget(QLabel("字号"), 1, 0)
        self.font_size = QSpinBox()
        self.font_size.setRange(8, 200)
        self.font_size.setValue(32)
        g.addWidget(self.font_size, 1, 1)
        g.addWidget(QLabel("透明度"), 2, 0)
        self.text_opacity = QSlider(Qt.Orientation.Horizontal)
        self.text_opacity.setRange(10, 100)
        self.text_opacity.setValue(70)
        g.addWidget(self.text_opacity, 2, 1)
        g.addWidget(QLabel("位置"), 3, 0)
        self.text_pos = self._pos_combo()
        g.addWidget(self.text_pos, 3, 1)
        tabs.addTab(text_tab, "文字水印")

        # image tab
        img_tab = QWidget()
        g2 = QGridLayout(img_tab)
        g2.addWidget(QLabel("水印图片"), 0, 0)
        self.mark_edit = QLineEdit()
        self.mark_edit.setReadOnly(True)
        g2.addWidget(self.mark_edit, 0, 1)
        browse = QPushButton("选择…")
        browse.setObjectName("secondary")
        browse.clicked.connect(self._browse_mark)
        g2.addWidget(browse, 0, 2)
        g2.addWidget(QLabel("相对宽度"), 1, 0)
        self.mark_scale = QSlider(Qt.Orientation.Horizontal)
        self.mark_scale.setRange(5, 100)
        self.mark_scale.setValue(20)
        g2.addWidget(self.mark_scale, 1, 1, 1, 2)
        g2.addWidget(QLabel("透明度"), 2, 0)
        self.mark_opacity = QSlider(Qt.Orientation.Horizontal)
        self.mark_opacity.setRange(10, 100)
        self.mark_opacity.setValue(80)
        g2.addWidget(self.mark_opacity, 2, 1, 1, 2)
        g2.addWidget(QLabel("位置"), 3, 0)
        self.mark_pos = self._pos_combo()
        g2.addWidget(self.mark_pos, 3, 1, 1, 2)
        tabs.addTab(img_tab, "图片水印")

        layout.addWidget(tabs)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.tabs = tabs

    @staticmethod
    def _pos_combo() -> QComboBox:
        c = QComboBox()
        for label, val in [
            ("右下", "bottom_right"),
            ("右上", "top_right"),
            ("左下", "bottom_left"),
            ("左上", "top_left"),
            ("居中", "center"),
        ]:
            c.addItem(label, val)
        return c

    def _browse_mark(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "选择水印图片", "", "图片 (*.png *.jpg *.webp *.bmp)"
        )
        if path:
            self.mark_path = Path(path)
            self.mark_edit.setText(path)

    def _accept(self) -> None:
        if self.tabs.currentIndex() == 0:
            text = self.text_edit.text().strip()
            if not text:
                return
            self.params = {
                "op": "text_watermark",
                "text": text,
                "font_size": self.font_size.value(),
                "color": (255, 255, 255, int(self.text_opacity.value() * 2.55)),
                "position": self.text_pos.currentData(),
            }
        else:
            if not self.mark_path or not self.mark_path.is_file():
                return
            self.params = {
                "op": "image_watermark",
                "mark": self.mark_path,
                "scale": self.mark_scale.value() / 100,
                "opacity": self.mark_opacity.value() / 100,
                "position": self.mark_pos.currentData(),
            }
        self.accept()

    @staticmethod
    def get_params(parent) -> dict | None:
        dlg = WatermarkDialog(parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.params
        return None
