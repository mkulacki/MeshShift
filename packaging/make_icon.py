"""Write packaging/meshshift.ico from the app's toolbar icon (qtawesome)."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPixmap  # noqa: E402


def main() -> None:
    app = QGuiApplication(sys.argv)  # noqa: F841 (needed for painting)
    import qtawesome as qta

    size = 256
    pixmap = QPixmap(size, size)
    pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setBrush(QColor("#1a1d23"))
    painter.setPen(QColor("#5b8cff"))
    painter.drawRoundedRect(8, 8, size - 16, size - 16, 48, 48)
    qta.icon("mdi6.cube-send", color="#5b8cff").paint(painter, 40, 40, size - 80, size - 80)
    painter.end()
    out = Path(__file__).with_name("meshshift.ico")
    if not pixmap.save(str(out), "ICO"):
        raise SystemExit("could not write the icon")
    print(out)


if __name__ == "__main__":
    main()
