"""Check fidelity on synthetic screens without accessing the real desktop."""

from io import BytesIO
from struct import unpack
from unittest import TestCase
from unittest.mock import patch

from PIL import Image, ImageChops, ImageDraw

from relay_protocol import MEDIA_LIMIT
from screen_capture import ScreenFrames


class DetailTest(TestCase):
    def setUp(self):
        self.frames = ScreenFrames()
        self.addCleanup(self.frames.reset)
        self.image = Image.new("RGB", (3840, 2160), "#112244")
        self.addCleanup(self.image.close)
        draw = ImageDraw.Draw(self.image)
        for y in range(0, self.image.height, 61):
            draw.line((0, y, 3839, y + 31), "#ff0000")
            draw.text((30, y), "1 px | desktop | abcdef", fill="#88ff33")

    def capture(self, **options):
        with patch("screen_capture.ImageGrab.grab", side_effect=lambda **kw: self.image.copy()):
            size, payload = self.frames.capture(lambda: True, public=True, patches=True, **options)
        self.assertEqual(size, self.image.size)
        if payload:
            self.assertLess(len(payload), MEDIA_LIMIT)
        return payload

    def apply_patch(self, output, data):
        tag, x, y = unpack(">4sHH", data[:8])
        self.assertEqual(tag, b"PP01")
        with Image.open(BytesIO(data[8:])) as region:
            self.assertEqual(region.format, "PNG")
            output.paste(region, (x, y))

    def test_native_4k_and_interrupt(self):
        with Image.open(BytesIO(self.capture(lossless=True))) as output:
            self.assertEqual(output.size, (3840, 2160))
            self.assertIsNotNone(ImageChops.difference(output, self.image).getbbox())
            self.frames.refine_at = 1
            self.apply_patch(output, self.capture(lossless=True))
            self.image.putpixel((1, 1), (22, 255, 77))
            self.apply_patch(output, self.capture(lossless=True))
            for _ in range(12):
                data = self.capture(lossless=True)
                if not data:
                    break
                self.apply_patch(output, data)
            self.assertIsNone(ImageChops.difference(output, self.image).getbbox())
            self.assertIsNone(self.capture(lossless=True))
            self.image.putpixel((3839, 2159), (255, 0, 1))
            self.apply_patch(output, self.capture(lossless=True, slow=True))
            self.assertIsNone(ImageChops.difference(output, self.image).getbbox())

    def test_motion_and_legacy(self):
        with Image.open(BytesIO(self.capture())) as legacy:
            self.assertEqual(legacy.size, (2560, 1440))
        self.capture(lossless=True)
        self.image.paste((10, 15, 25), (0, 0, 3840, 2160))
        with Image.open(BytesIO(self.capture(lossless=True, slow=True))) as moving:
            self.assertEqual(moving.format, "JPEG")
            self.assertEqual(moving.size, self.image.size)
