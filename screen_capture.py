from io import BytesIO
from math import sqrt
from struct import pack
from time import monotonic, sleep

from PIL import Image, ImageChops, ImageGrab

from relay_protocol import MEDIA_LIMIT


class ScreenFrames:
    MAX_PIXELS = 4096 * 2160
    FRAME_INTERVAL = 1 / 30

    def __init__(self):
        self.reset()
        self.next_frame = 0

    def capture(self, allowed, *, patches=False, slow=False, public=False, lossless=False):
        delay = self.next_frame - monotonic()
        if delay > 0:
            sleep(delay)
        if not allowed():
            return None, None
        self.next_frame = monotonic() + self.FRAME_INTERVAL
        image = ImageGrab.grab(include_layered_windows=True)
        try:
            geometry = image.size
            lossless = patches and lossless
            if lossless:
                # Preserve native 4K, portrait and ultrawide desktops within the pixel budget.
                scale = min(1, 5120 / max(geometry), sqrt(self.MAX_PIXELS / (image.width * image.height)))
                if scale < 1:
                    image.thumbnail(tuple(max(1, int(edge * scale)) for edge in geometry), Image.Resampling.LANCZOS)
            else:
                image.thumbnail((2560, 1600) if patches else (1920, 1200), Image.Resampling.LANCZOS)
            same_size = self.previous is not None and geometry == self.geometry and image.size == self.previous.size
            if same_size:
                with ImageChops.difference(image, self.previous) as diff:
                    box = diff.getbbox()
                if not box:
                    if not self.refine_at or monotonic() < self.refine_at:
                        return geometry, None
                    if lossless:
                        return geometry, self.refine_band(image, slow)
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
                    if lossless and region.width * region.height <= 180000:
                        data = self.png(region)
                    else:
                        data = self.encode(region, quality=84 if slow and lossless else 92)
                        if lossless:
                            self.schedule_detail((x, y, right, bottom))
                    payload = pack(">4sHH", b"PP01", x, y) + data
            elif lossless:
                # Send a responsive first frame; refine only after large motion stops.
                quality = 75 if slow else (90 if same_size or not public else 84)
                payload = self.encode(image, quality)
                self.pending = None
                self.schedule_detail((0, 0, image.width, image.height))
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

    def schedule_detail(self, box):
        if self.pending:
            x, y, right, bottom = self.pending
            box = (min(x, box[0]), min(y, box[1]), max(right, box[2]), max(bottom, box[3]))
        self.pending = box
        self.refine_at = monotonic() + 0.20

    def refine_band(self, image, slow):
        # One lossless band per request keeps even noisy 4K frames below MEDIA_LIMIT.
        # Each new capture can interrupt the pass immediately if the desktop changes.
        x, y, right, bottom = self.pending or (0, 0, image.width, image.height)
        pixels = 256000 if slow else 1200000
        end = min(bottom, y + max(1, pixels // (right - x)))
        with image.crop((x, y, right, end)) as band:
            payload = pack(">4sHH", b"PP01", x, y) + self.png(band)
        if end == bottom:
            self.pending = None
            self.refine_at = 0
        else:
            self.pending = (x, end, right, bottom)
        return payload

    @staticmethod
    def png(image):
        with BytesIO() as out:
            image.save(out, format="PNG", compress_level=1)
            return out.getvalue()

    @staticmethod
    def small_change(image, box):
        left, top, right, bottom = box
        return (right - left) * (bottom - top) < image.width * image.height * 0.35

    @staticmethod
    def encode(image, quality=92):
        with BytesIO() as out:
            for level in (quality, 76, 55, 32):
                out.seek(0)
                out.truncate()
                image.save(out, format="JPEG", quality=level, subsampling=0 if level >= 90 else 2)
                if out.tell() < MEDIA_LIMIT - 8:
                    return out.getvalue()
            raise OSError("Desktop frame exceeds the relay limit")

    def reset(self):
        if getattr(self, "previous", None) is not None:
            self.previous.close()
        self.geometry = None
        self.previous = None
        self.refine_at = 0
        self.pending = None
