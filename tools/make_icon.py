"""Génère assets/pdutil.ico à partir de l'icône dessinée en code."""
import io
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402
from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402

from pdutil.gui.icons import app_pixmap  # noqa: E402

app = QGuiApplication(sys.argv)
buf = QBuffer()
buf.open(QIODevice.WriteOnly)
app_pixmap(256).save(buf, "PNG")
img = Image.open(io.BytesIO(bytes(buf.data())))
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "pdutil.ico")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)
