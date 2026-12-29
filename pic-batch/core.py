"""Image processing with no UI dependency: decode, edit geometry, export."""
from __future__ import annotations

import math
import os
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable

import pillow_heif
from PIL import Image, ImageOps

pillow_heif.register_heif_opener()
# Photos come from the user's own disk, so allow large panoramas.
Image.MAX_IMAGE_PIXELS = 400_000_000

SUPPORTED = {
    ".heic", ".heif", ".hif", ".jpg", ".jpeg", ".jfif", ".png",
    ".webp", ".tif", ".tiff", ".bmp", ".gif", ".avif",
}
FORMATS = {"heic": "HEIF", "jpg": "JPEG", "png": "PNG"}
MAX_SIDE = 30_000
MAX_OUTPUT_PIXELS = 200_000_000
DEFAULT_PPI = 72.0

Rect = tuple[float, float, float, float]  # left, top, right, bottom, each 0..1
FULL: Rect = (0.0, 0.0, 1.0, 1.0)

EXIF_ORIENTATION = 0x0112
EXIF_IFD = 0x8769
EXIF_WIDTH, EXIF_HEIGHT = 0xA002, 0xA003
EXIF_X_RESOLUTION, EXIF_Y_RESOLUTION, EXIF_RESOLUTION_UNIT = 0x011A, 0x011B, 0x0128
# TIFF tags that describe how the source file is laid out, not the photo.
EXIF_LAYOUT_TAGS = (
    254, 255, 256, 257, 258, 259, 262, 266, 273, 277, 278, 279, 284, 317, 320, 322, 323,
    324, 325, 330, 338, 339, 347, 700, 33723, 34377, 34675,
)


@dataclass(frozen=True)
class Color:
    """Colour sliders. 0 means unchanged; hue is in degrees, the rest -100 to 100."""

    brightness: int = 0
    contrast: int = 0
    saturation: int = 0
    hue: int = 0

    def apply(self, image: Image.Image) -> Image.Image:
        if self == Color():
            return image
        info = image.info
        alpha = image.getchannel("A") if image.mode == "RGBA" else None
        if alpha is not None:
            image = image.convert("RGB")
        if self.brightness or self.contrast:
            image = image.point(self._curve() * len(image.getbands()))
        if image.mode == "RGB" and (self.saturation or self.hue):
            image = image.convert("RGB", self._matrix())
        if alpha is not None:
            image.putalpha(alpha)
        image.info = info
        return image

    def _curve(self) -> list[int]:
        # A curve rather than a plain gain, so highlights are not blown out.
        power = 2 ** (-self.brightness / 100)
        slope = 1 + self.contrast / 100 * (1.0 if self.contrast > 0 else 0.8)
        return [
            min(255, max(0, round((255 * (v / 255) ** power - 127.5) * slope + 127.5)))
            for v in range(256)
        ]

    def _matrix(self) -> tuple[float, ...]:
        """Saturation then hue rotation, both keeping luminance."""
        lum = (0.2126, 0.7152, 0.0722)
        amount = 1 + self.saturation / 100
        saturate = [[lum[c] * (1 - amount) + (amount if r == c else 0) for c in range(3)] for r in range(3)]
        cos, sin = math.cos(math.radians(self.hue)), math.sin(math.radians(self.hue))
        by_sin = ((-0.2126, -0.7152, 0.9278), (0.143, 0.140, -0.283), (-0.7874, 0.7152, 0.0722))
        rotate = [
            [lum[c] + cos * ((r == c) - lum[c]) + sin * by_sin[r][c] for c in range(3)]
            for r in range(3)
        ]
        both = [[sum(rotate[r][k] * saturate[k][c] for k in range(3)) for c in range(3)] for r in range(3)]
        return tuple(v for row in both for v in (*row, 0.0))


@dataclass(frozen=True)
class Edit:
    """Per-photo edit.

    The photo is rotated `turns` quarter turns clockwise, then mirrored left to
    right if `flipped`. That form covers every mix of rotations and flips.
    `crop` is relative to the photo before rotation, so it stays on the same
    part of the picture when the photo is turned afterwards. `scale` is the
    photo's own resize along its width and height before rotation; being
    relative, it stays right when the crop changes. `ppi` None keeps the
    file's own value.
    """

    turns: int = 0
    flipped: bool = False
    crop: Rect = FULL
    scale: tuple[float, float] = (1.0, 1.0)
    ppi: float | None = None
    color: Color = Color()

    def rotated(self, turns: int) -> "Edit":
        step = -turns if self.flipped else turns
        return replace(self, turns=(self.turns + step) % 4)

    def flipped_horizontal(self) -> "Edit":
        return replace(self, flipped=not self.flipped)

    def flipped_vertical(self) -> "Edit":
        return replace(self, turns=(self.turns + 2) % 4, flipped=not self.flipped)

    def with_display_crop(self, rect: Rect) -> "Edit":
        """Set the crop from a rectangle on the photo as currently displayed."""

        def to_source(x: float, y: float) -> tuple[float, float]:
            if self.flipped:
                x = 1 - x
            for _ in range(self.turns):
                x, y = y, 1 - x
            return x, y

        return replace(self, crop=_map_rect(rect, to_source))

    def display_crop(self) -> Rect:
        def to_display(x: float, y: float) -> tuple[float, float]:
            for _ in range(self.turns):
                x, y = 1 - y, x
            if self.flipped:
                x = 1 - x
            return x, y

        return _map_rect(self.crop, to_display)

    def without_crop(self) -> "Edit":
        return replace(self, crop=FULL)

    def without_rotation(self) -> "Edit":
        return replace(self, turns=0, flipped=False)

    @property
    def is_cropped(self) -> bool:
        return self.crop != FULL

    @property
    def is_resized(self) -> bool:
        return self.scale != (1.0, 1.0)

    def display_scale(self) -> tuple[float, float]:
        return self.scale[::-1] if self.turns % 2 else self.scale

    def with_display_scale(self, x: float, y: float) -> "Edit":
        scale = tuple(1.0 if abs(v - 1) < 1e-6 else v for v in (x, y))
        return replace(self, scale=scale[::-1] if self.turns % 2 else scale)


def _map_rect(rect: Rect, fn) -> Rect:
    x1, y1 = fn(rect[0], rect[1])
    x2, y2 = fn(rect[2], rect[3])
    return min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)


@dataclass(frozen=True)
class Resize:
    """mode is one of none, width, height, long, short."""

    mode: str = "none"
    pixels: int = 1920
    allow_enlarge: bool = False

    def apply(self, size: tuple[int, int]) -> tuple[int, int]:
        w, h = size
        if self.mode == "none":
            return size
        base = {"width": w, "height": h, "long": max(w, h), "short": min(w, h)}[self.mode]
        if self.pixels >= base and not self.allow_enlarge:
            return size
        return (
            max(1, round(w * self.pixels / base)),
            max(1, round(h * self.pixels / base)),
        )


@dataclass(frozen=True)
class ExportOptions:
    directory: Path
    fmt: str = "jpg"  # a key of FORMATS
    quality: int = 92
    resize: Resize = Resize()
    keep_metadata: bool = True


def crop_box(size: tuple[int, int], crop: Rect) -> tuple[int, int, int, int]:
    w, h = size
    left = min(max(0, round(crop[0] * w)), w - 1)
    top = min(max(0, round(crop[1] * h)), h - 1)
    right = max(left + 1, min(w, round(crop[2] * w)))
    bottom = max(top + 1, min(h, round(crop[3] * h)))
    return left, top, right, bottom


def edited_size(source: tuple[int, int], edit: Edit) -> tuple[int, int]:
    """Size as displayed after crop and rotation, before any resize."""
    left, top, right, bottom = crop_box(source, edit.crop)
    size = (right - left, bottom - top)
    return size[::-1] if edit.turns % 2 else size


def output_size(source: tuple[int, int], edit: Edit, resize: Resize) -> tuple[int, int]:
    """Final size. A photo's own resize wins over the batch resize."""
    w, h = edited_size(source, edit)
    if edit.is_resized:
        x, y = edit.display_scale()
        return max(1, round(w * x)), max(1, round(h * y))
    return resize.apply((w, h))


def orient(image: Image.Image, edit: Edit) -> Image.Image:
    # Pillow's ROTATE_* constants are counter-clockwise.
    op = {
        1: Image.Transpose.ROTATE_270,
        2: Image.Transpose.ROTATE_180,
        3: Image.Transpose.ROTATE_90,
    }.get(edit.turns)
    if op is not None:
        image = image.transpose(op)
    if edit.flipped:
        image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    return image


def apply_edit(image: Image.Image, edit: Edit) -> Image.Image:
    if edit.is_cropped:
        image = image.crop(crop_box(image.size, edit.crop))
    return orient(image, edit)


def open_upright(path: Path) -> Image.Image:
    """Decode a photo and apply the camera's own orientation flag."""
    with Image.open(path) as image:
        image.load()
        # The HEIF plugin already does this for HEIC; this covers JPG and PNG.
        return ImageOps.exif_transpose(image)


def source_ppi(image: Image.Image) -> float | None:
    """Resolution stored in the file, in pixels per inch."""
    try:
        value = image.info.get("dpi")
        if value:
            ppi = float(value[0])
        else:
            exif = image.getexif()
            ppi = float(exif.get(EXIF_X_RESOLUTION, 0))
            if exif.get(EXIF_RESOLUTION_UNIT) == 3:  # per centimetre
                ppi *= 2.54
        return round(ppi, 2) if 1 < ppi < 100_000 else None
    except Exception:
        return None


def _export_exif(image: Image.Image, size: tuple[int, int], ppi: float | None, keep: bool) -> bytes | None:
    try:
        exif = image.getexif() if keep else Image.Exif()
        for tag in (EXIF_ORIENTATION, *EXIF_LAYOUT_TAGS):
            exif.pop(tag, None)
        if ppi:
            exif[EXIF_X_RESOLUTION] = exif[EXIF_Y_RESOLUTION] = ppi
            exif[EXIF_RESOLUTION_UNIT] = 2
        if not exif:
            return None
        details = exif.get_ifd(EXIF_IFD)
        if details:
            details[EXIF_WIDTH], details[EXIF_HEIGHT] = size
        data = exif.tobytes()
        if len(data) < 65000:  # JPEG segment limit
            return data
    except Exception:
        pass  # damaged metadata must not block the photo itself
    return _export_exif(image, size, ppi, False) if keep else None


def _normalise_mode(image: Image.Image) -> tuple[Image.Image, bytes | None]:
    """Return an image JPG/PNG can store, and its colour profile if still valid."""
    icc = image.info.get("icc_profile")
    if image.mode in ("L", "RGB", "RGBA"):
        return image, icc
    if image.mode.startswith("I;16"):
        return image.point(lambda v: v * (1 / 257)).convert("L"), None
    has_alpha = image.mode in ("LA", "PA", "RGBa") or "transparency" in image.info
    same_space = image.mode in ("P", "PA", "RGBa")
    return image.convert("RGBA" if has_alpha else "RGB"), icc if same_space else None


def heic_quality(slider: int) -> int:
    """HEIC needs a lower number than JPG for the same visible quality.

    92 gives files about as large as an iPhone's own; 100 stays the maximum.
    """
    return slider - 20 if slider <= 92 else round(72 + (slider - 92) * 3.5)


def render(source: Image.Image, edit: Edit, options: ExportOptions) -> tuple[Image.Image, dict]:
    ppi = edit.ppi or source_ppi(source)
    image, icc = _normalise_mode(source)
    target = output_size(image.size, edit, options.resize)
    if max(target) > MAX_SIDE or target[0] * target[1] > MAX_OUTPUT_PIXELS:
        raise ValueError(f"导出尺寸太大：{target[0]} × {target[1]}")
    image = apply_edit(image, edit)
    if target != image.size:
        image = image.resize(target, Image.Resampling.LANCZOS)
    image = edit.color.apply(image)
    if options.fmt == "jpg" and image.mode == "RGBA":
        flat = Image.new("RGB", image.size, "white")
        flat.paste(image, mask=image.getchannel("A"))
        image = flat

    params: dict = {"format": FORMATS[options.fmt]}
    if icc:
        params["icc_profile"] = icc
    exif = _export_exif(source, image.size, ppi, options.keep_metadata)
    if exif:
        params["exif"] = exif
    if image is source:
        image = image.copy()
    image.info = {}  # only what is in params may reach the file
    if options.fmt == "heic":
        # The default preset is about ten times slower with little to show for it.
        params.update(quality=heic_quality(options.quality), enc_params={"preset": "ultrafast"})
    elif options.fmt == "jpg":
        params.update(quality=options.quality, subsampling=0 if options.quality >= 90 else 2)
    else:
        params.update(compress_level=4)
    if ppi and options.fmt != "heic":
        params["dpi"] = (ppi, ppi)
    return image, params


def _create_unique(directory: Path, stem: str, suffix: str):
    """Open a new file, adding (1), (2)... rather than ever overwriting one."""
    number = 0
    while True:
        name = f"{stem}{suffix}" if number == 0 else f"{stem} ({number}){suffix}"
        path = directory / name
        try:
            return path, open(path, "xb")
        except FileExistsError:
            number += 1


def export_one(path: Path, edit: Edit, options: ExportOptions) -> Path:
    image, params = render(open_upright(path), edit, options)
    target, handle = _create_unique(options.directory, path.stem, "." + options.fmt)
    try:
        with handle:
            image.save(handle, **params)
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def export_all(
    jobs: Iterable[tuple[Path, Edit]],
    options: ExportOptions,
    on_done: Callable[[Path, Path | None, str | None], None],
    cancel: threading.Event,
) -> None:
    """Export in parallel. One bad photo is reported and the rest continue."""

    def work(path: Path, edit: Edit):
        if cancel.is_set():
            return None
        return export_one(path, edit, options)

    # A decoded 48 MP photo needs about 150 MB, so keep few in memory at once.
    workers = min(4, max(1, (os.cpu_count() or 2) - 1))
    with ThreadPoolExecutor(workers) as pool:
        futures = {pool.submit(work, path, edit): path for path, edit in jobs}
        for future in as_completed(futures):
            path = futures[future]
            try:
                target = future.result()
            except Exception as error:
                on_done(path, None, str(error) or type(error).__name__)
            else:
                if target is not None:
                    on_done(path, target, None)


def collect_photos(paths: Iterable[Path]) -> list[Path]:
    """Expand folders and keep supported photos, in a stable order."""
    found: list[Path] = []
    for path in paths:
        if path.is_dir():
            candidates = sorted(p for p in path.rglob("*") if p.is_file())
        else:
            candidates = [path]
        found += [
            p for p in candidates
            if p.suffix.lower() in SUPPORTED and not p.name.startswith("._")
        ]
    return list(dict.fromkeys(p.resolve() for p in found))
