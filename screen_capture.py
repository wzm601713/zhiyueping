from io import BytesIO
from time import monotonic, sleep

from PIL import Image, ImageGrab


class ScreenFrames:
    MAX_SIZE = (1920, 1200)
    FRAME_INTERVAL = 1 / 15

    def __init__(self):
        self.pixels = None
        self.geometry = None
        self.next_frame = 0

    def capture(self, allowed):
        delay = self.next_frame - monotonic()
        if delay > 0:
            sleep(delay)
        if not allowed():
            return None, None
        self.next_frame = monotonic() + self.FRAME_INTERVAL
        with ImageGrab.grab(include_layered_windows=True) as image:
            geometry = image.size
            image.thumbnail(self.MAX_SIZE, Image.Resampling.BILINEAR)
            pixels = image.tobytes()
            if geometry == self.geometry and pixels == self.pixels:
                return geometry, None
            with BytesIO() as out:
                image.save(out, format="JPEG", quality=73)
                self.geometry = geometry
                self.pixels = pixels
                return geometry, out.getvalue()

    def reset(self):
        self.geometry = None
        self.pixels = None
