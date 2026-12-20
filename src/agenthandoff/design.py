"""Compact vector artwork and a shared color system. No remote assets."""

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QIcon,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame

PATHS = {
    "plus": "M5 12h14M12 5v14",
    "next": "M4 12h16m-6-6 6 6-6 6",
    "back": "M5 10l7 7 7-7",
    "globe": "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M2 12h20M12 2C6 7 6 17 12 22 18 17 18 7 12 2Z",
    "sun": "M17 12a5 5 0 1 1-10 0 5 5 0 0 1 10 0M12 1v2m0 18v2M1 12h2m18 0h2M4 4l2 2m12 12 2 2M4 20l2-2M18 6l2-2",
    "moon": "M21 14a9.6 9.6 0 0 1-11-11A9.6 9.6 0 1 0 21 14Z",
    "settings": "M3 6h4m4 0h10M3 18h10m4 0h4M7 6a2 2 0 1 0 4 0 2 2 0 0 0-4 0M13 18a2 2 0 1 0 4 0 2 2 0 0 0-4 0",
    "folder": "M2 6Q2 4 4 4H9L11 7H20Q22 7 22 9V18Q22 20 20 20H4Q2 20 2 18ZM2 10H22",
    "clock": "M3 11a9 9 0 1 1 2 7M3 5v6h5M12 7v6l4 2",
    "sync": "M20.5 10a8.5 8.5 0 0 0-14-4l-3 3m0-5v5h5m-5 5a8.5 8.5 0 0 0 14 4l3-3m0 5v-5h-5",
    "book": "M12 6C10 4 5 3 2 5v14c3-2 8-1 10 1 2-2 7-3 10-1V5c-3-2-8-1-10 1v14",
    "code": "M7 6l-6 6 6 6M17 6l6 6-6 6M14 4l-4 16",
    "cloud": "M7 18h11a4 4 0 0 0 0-8 6.5 6.5 0 0 0-12.5-.5A4.3 4.3 0 0 0 7 18Z",
    "upload": "M4 16v4h16v-4M12 16V3m-5 5 5-5 5 5",
    "spark": "M12 2v20M2 12h20M5 5l14 14M19 5 5 19M8 3l8 18M3 8l18 8M3 16 21 8M16 3 8 21",
    "copy": "M8 8h13v13H8ZM4 15H2V2h13v2",
    "file": "M5 3h9l5 5v13H5ZM13 3v6h6M9 13h6m-6 4h4",
    "check": "M4 12l5 5L20 6",
    "link": "M9 15l6-6m-8 1-3 3a5 5 0 1 0 7 7l3-3m3-3 3-3a5 5 0 0 0-7-7l-3 3",
    "stop": "M6 6h12v12H6Z",
}


def icon(key, color="#626683", size=18):
    data = (
        f'<svg viewBox="0 0 24 24" width="24" height="24" xmlns="http://www.w3.org/2000/svg">'
        f'<path d="{PATHS[key]}" fill="none" stroke="{color}" stroke-width="1.85" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>'
    )
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    QSvgRenderer(QByteArray(data.encode())).render(p)
    p.end()
    pm.setDevicePixelRatio(2)
    return QIcon(pm)


def logo(size=64):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 64, size / 64)
    gradient = QLinearGradient(4, 0, 60, 64)
    gradient.setColorAt(0, QColor("#9485ff"))
    gradient.setColorAt(1, QColor("#4b3de5"))
    p.setBrush(gradient)
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(1, 1, 62, 62), 17, 17)
    for color in ("#ffffff", "#d3ffef"):
        p.setPen(QPen(QColor(color), 5.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(15, 25), QPointF(44, 25), QPointF(35, 16)]))
        p.translate(64, 64)
        p.rotate(180)
    p.end()
    return pm


class Banner(QFrame):
    """An isometric stack of transferable memory cards."""

    def __init__(self, dark):
        super().__init__()
        self.dark = dark
        self.setObjectName("banner")

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        dark = self.dark
        w, h = self.width(), self.height()
        p.translate(w - min(156, w * 0.18), h / 2)
        factor = min(w / 795, h / 210, 1.18)
        p.scale(factor, factor)
        p.setPen(Qt.NoPen)
        for i in range(-12, 10):
            for j in range(-6, 7):
                c = QColor("#a892ff" if dark else "#8875f5")
                c.setAlpha(max(0, int(95 - abs(i) * 7 - abs(j) * 10)))
                p.setBrush(c)
                p.drawEllipse(QPointF(i * 16, j * 16), 1.2, 1.2)
        for y, colors in [
            (36, ("#5343cc", "#8877fe")),
            (3, ("#978aff", "#c8beff")),
            (-30, ("#ebe8ff", "#ffffff")),
        ]:
            p.save()
            p.translate(0, y)
            for shift, color in [(7, ("#4132ac" if y > 0 else "#b4a8ff")), (0, None)]:
                shape = QPainterPath()
                shape.moveTo(-78, shift - 6)
                for x1, y1, x2, y2, x3, y3 in [
                    (-8, -42, 0, -46, 8, -42),
                    (78, -6, 90, 0, 78, 6),
                    (8, 42, 0, 46, -8, 42),
                    (-78, 6, -90, 0, -78, -6),
                ]:
                    shape.lineTo(x1, y1 + shift)
                    shape.quadTo(x2, y2 + shift, x3, y3 + shift)
                grad = QLinearGradient(-82, -30, 82, 22)
                for k in (0, 1):
                    grad.setColorAt(k, QColor(color or colors[k]))
                p.setBrush(grad)
                p.setPen(Qt.NoPen if shift else QPen(QColor("#ffffff"), 1.4))
                p.drawPath(shape)
            p.restore()
        p.translate(0, -30)
        p.scale(1, 0.58)
        p.rotate(-27)
        for c in ("#6252e9", "#8477f8"):
            p.setPen(QPen(QColor(c), 7.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            p.drawPolyline(QPolygonF([QPointF(-28, -10), QPointF(22, -10), QPointF(9, -24)]))
            p.rotate(180)
        p.resetTransform()
        p.end()


def colors(dark):
    return (
        dict(
            bg="#161721",
            card="#20222f",
            line="#343647",
            ink="#f3f4ff",
            sub="#adb1c8",
            tint="#2e2b4b",
            accent="#b2a6ff",
            hover="#37394c",
            ok="#66dbc4",
        )
        if dark
        else dict(
            bg="#f5f6fb",
            card="#ffffff",
            line="#e1e3ef",
            ink="#20223d",
            sub="#656b86",
            tint="#efedff",
            accent="#5745ce",
            hover="#f0f1fa",
            ok="#087f69",
        )
    )


def style(c):
    return """
    QWidget {{ font-size:14px; color:{ink}; }}
    QMainWindow,QDialog,QMessageBox,QMenu {{ background:{bg}; }}
    QToolTip {{ background:{card}; color:{ink}; border:1px solid {line}; padding:5px; }}
    QFrame#card,QFrame#top {{ background:{card}; border-radius:15px; border:1px solid {line}; }}
    QFrame#top {{ border-radius:0; border:0; border-bottom:1px solid {line}; }}
    QFrame#banner {{ border-radius:18px; border:1px solid {line};
       background:qlineargradient(x1:0,y1:0,x2:1,y2:.3, stop:0 {card}, stop:1 {tint}); }}
    QLabel {{ background:transparent; border:0; }}
    QLabel#brand {{ font-size:19px; font-weight:700; }}
    QLabel#title {{ font-size:27px; font-weight:700; }}
    QLabel#metric {{ font-size:22px; font-weight:650; }}
    QLabel#section {{ font-size:16px; font-weight:650; }}
    QLabel#muted {{ color:{sub}; font-size:13px; }}
    QLabel#state {{ color:{accent}; font-size:13px; font-weight:600; }}
    QLabel#ok {{ color:{ok}; font-size:13px; font-weight:600; }}
    QPushButton, QComboBox, QLineEdit, QListWidget, QPlainTextEdit, QTextEdit {{
       border-radius:9px; background:{card}; color:{ink}; border:1px solid {line};
       padding:8px 13px; selection-background-color:#6253df; selection-color:white; }}
    QPushButton {{ font-weight:550; min-height:19px; }}
    QPushButton#flat {{ background:transparent; color:{sub}; border:1px solid transparent; padding:7px; }}
    QPushButton:hover,QComboBox:hover,QPushButton#flat:hover {{ background:{hover}; border-color:{line}; }}
    QPushButton:focus,QComboBox:focus,QLineEdit:focus,QPlainTextEdit:focus {{ border:1px solid {accent}; }}
    QPushButton#primary {{ color:white; background:#6252e9; border:1px solid #6252e9; }}
    QPushButton#primary:hover {{ background:#5243d5; }}
    QPushButton:disabled,QPushButton#primary:disabled {{ background:{bg}; border-color:{line}; color:{sub}; }}
    QPushButton#small {{ background:{tint}; border-color:{tint}; color:{accent}; }}
    QPushButton#small:hover {{ border-color:{accent}; }}
    QComboBox {{ padding-right:22px; }}
    QComboBox::drop-down {{ width:24px; border:none; }}
    QComboBox QAbstractItemView,QListWidget {{ background:{card}; padding:4px; border:1px solid {line}; }}
    QAbstractItemView::item {{ padding:6px; border-radius:5px; }}
    QAbstractItemView::item:selected {{ background:{tint}; color:{accent}; }}
    QPlainTextEdit {{ padding:10px; }}
    QCheckBox {{ padding:4px; spacing:8px; }}
    QProgressBar {{ border:none; border-radius:3px; background:{line}; height:6px; }}
    QProgressBar::chunk {{ border-radius:3px; background:#7664f8; }}
    QFrame#divider {{ background:{line}; }}
    """.format(**c)
