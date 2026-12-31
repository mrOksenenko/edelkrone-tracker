"""Draws the app icon and packs it into icon.icns: a subject in a tracking frame above a rail with points A and B."""
import subprocess
import tempfile
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPen


def draw(size):
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 1024, size / 1024)
    back = QLinearGradient(0, 100, 0, 924)
    back.setColorAt(0, QColor("#2b2f3a"))
    back.setColorAt(1, QColor("#0d0e12"))
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(back))
    p.drawRoundedRect(QRectF(100, 100, 824, 824), 185, 185)

    amber, white = QColor("#ffb020"), QColor("#f4f4f5")
    p.setPen(QPen(amber, 34, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))      # the four corners of the frame
    for x, y, dx, dy in ((300, 230, 1, 1), (724, 230, -1, 1), (300, 610, 1, -1), (724, 610, -1, -1)):
        p.drawPolyline([QPointF(x, y + 90 * dy), QPointF(x, y), QPointF(x + 90 * dx, y)])
    p.setPen(Qt.NoPen)
    p.setBrush(white)
    p.drawEllipse(QPointF(512, 355), 62, 62)                                # the subject
    p.drawRoundedRect(QRectF(402, 440, 220, 135), 66, 66)

    p.setPen(QPen(QColor("#6b7080"), 26, Qt.SolidLine, Qt.RoundCap))        # the rail
    p.drawLine(QPointF(250, 760), QPointF(774, 760))
    p.setPen(Qt.NoPen)
    p.setBrush(amber)
    for x in (270, 754):                                                    # the two points
        p.drawEllipse(QPointF(x, 760), 36, 36)
    p.setBrush(white)
    p.drawRoundedRect(QRectF(447, 718, 130, 84), 24, 24)                    # the carriage
    p.end()
    return image


if __name__ == "__main__":
    app = QGuiApplication([])
    here = Path(__file__).parent
    with tempfile.TemporaryDirectory() as d:
        iconset = Path(d) / "icon.iconset"
        iconset.mkdir()
        for points in (16, 32, 128, 256, 512):
            draw(points).save(str(iconset / f"icon_{points}x{points}.png"))
            draw(points * 2).save(str(iconset / f"icon_{points}x{points}@2x.png"))
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(here / "icon.icns")], check=True)
