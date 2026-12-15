"""Only explicitly supplied references and in-app images enter the image transport."""
import base64
from pathlib import Path

from pymol.Qt import QtCore, QtGui


def load_reference(path):
    path = Path(path)
    if path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}:
        raise ValueError("Choose a PNG, JPEG, TIFF, WebP or BMP reference.")
    if path.stat().st_size > 60_000_000:
        raise ValueError("Choose a reference smaller than 60 MB.")
    reader = QtGui.QImageReader(str(path))
    reader.setAutoTransform(True)
    size = reader.size()
    if not size.isValid() or size.width() * size.height() > 64_000_000:
        raise ValueError("Choose a readable reference up to 64 megapixels.")
    image = reader.read()
    if image.isNull():
        raise ValueError("Cannot read that image. Try pasting it or using a PNG.")
    return image


def encode_image(image, target):
    if image.isNull():
        raise ValueError("The image is empty. Try a different image or make the viewport visible.")
    if image.hasAlphaChannel():
        if max(image.width(),image.height()) > 1600:
            image = image.scaled(1600, 1600, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        flat = QtGui.QImage(image.size(), QtGui.QImage.Format_RGB32)
        flat.fill(QtCore.Qt.white)
        painter = QtGui.QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    for limit, quality in [(1440, 89), (1200, 80), (900, 74), (640, 68)]:
        if max(image.width(),image.height()) > limit:
            image = image.scaled(limit, limit, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        data = QtCore.QByteArray()
        buffer = QtCore.QBuffer(data)
        buffer.open(QtCore.QIODevice.WriteOnly)
        ok = image.save(buffer, "JPEG", quality)
        buffer.close()
        if not ok:
            raise ValueError("Could not encode the image.")
        encoded = base64.b64encode(bytes(data)).decode("ascii")
        if len(encoded) <= 720_000:
            return "data:image/jpeg;base64," + encoded, {
                "target": target, "width": image.width(), "height": image.height(), "mimeType": "image/jpeg"}
    raise ValueError("The image is too large to inspect.")


def capture_view(window, target):
    widget = window.pymolwidget
    widget.repaint()
    framebuffer = widget.grabFramebuffer() if hasattr(widget, "grabFramebuffer") else widget.grabFrameBuffer()
    if framebuffer.isNull():
        raise ValueError("The molecular viewport could not be captured. Make the PyMOL window visible and retry.")
    if target == "viewport":
        image = framebuffer
    else:
        image = window.grab().toImage()
        painter = QtGui.QPainter(image)
        point = widget.mapTo(window, QtCore.QPoint(0, 0))
        painter.drawImage(QtCore.QRect(point, widget.size()), framebuffer)
        painter.end()
    return encode_image(image, target)
