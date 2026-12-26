from PySide6.QtGui import QImage
from core.vision import ocr
from core.control import parse
import pytest


def test_windows_ocr():
    image = QImage(400, 200, QImage.Format.Format_ARGB32)
    image.fill(0xFFFFFFFF)
    data, text = ocr(image)
    assert data.startswith("iVBOR") and not text


def test_identity():
    assert parse('restore\n[123,456,"title"]')[2] == 456
    for item in ['kill\n[1,2,"x"]', 'focus\n[true,2,"x"]', "focus\n[]"]:
        with pytest.raises(ValueError):
            parse(item)
