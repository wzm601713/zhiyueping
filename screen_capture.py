from io import BytesIO
from struct import pack
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageGrab


class ScreenFrames:
    MAX_SIZE = (2560, 1600)
    FRAME_INTERVAL = 1 / 30

    def __init__(self):
        self.reset()
        self.next_frame = 0

    def capture(self, allowed, *, patches=False, slow=False, public=False):
        delay = self.next_frame - monotonic()
        if delay > 0:
            sleep(delay)
        if not allowed():
            return None, None
        self.next_frame = monotonic() + self.FRAME_INTERVAL
        image = ImageGrab.grab(include_layered_windows=True)
        try:
            geometry = image.size
            image.thumbnail(self.MAX_SIZE if patches else (1920, 1200), Image.Resampling.LANCZOS)
            same_size = self.previous is not None and geometry == self.geometry and image.size == self.previous.size
            if same_size:
                with ImageChops.difference(image, self.previous) as diff:
                    box = diff.getbbox()
                if not box:
                    if not self.refine_at or monotonic() < self.refine_at:
                        return geometry, None
                    self.refine_at = 0
                    return geometry, self.encode(image)
            else:
                box = None

            if patches and box and self.small_change(image, box):
                # Align JPEG blocks with the full image to avoid seams around text.
                left, top, right, bottom = box
                x, y = left & ~7, top & ~7
                right = min(image.width, (right + 7) & ~7)
                bottom = min(image.height, (bottom + 7) & ~7)
                with image.crop((x, y, right, bottom)) as region:
                    payload = pack(">4sHH", b"PP01", x, y) + self.encode(region)
            elif patches and (same_size or public):
                # On the relay, make the desktop interactive before the detail pass.
                quality = 81 if same_size else 72
                payload = self.encode(image, quality=66 if slow else quality)
                self.refine_at = monotonic() + 0.16
            else:
                payload = self.encode(image)
                self.refine_at = 0

            if self.previous is not None:
                self.previous.close()
            self.previous = image
            self.geometry = geometry
            return geometry, payload
        finally:
            if image is not self.previous:
                image.close()

    @staticmethod
    def small_change(image, box):
        left, top, right, bottom = box
        return (right - left) * (bottom - top) < image.width * image.height * 0.35

    @staticmethod
    def encode(image, quality=92):
        with BytesIO() as out:
            image.save(out, format="JPEG", quality=quality, subsampling=0 if quality >= 90 else 2)
            if out.tell() >= 8 * 1024 * 1024 - 8:
                # Leave space for the region header within the relay's message limit.
                out.seek(0)
                out.truncate()
                image.save(out, format="JPEG", quality=80, subsampling=2)
            return out.getvalue()

    def reset(self):
        self.geometry = None
        self.previous = None
        self.refine_at = 0
