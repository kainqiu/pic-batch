import math
import threading

import pytest
from PIL import Image

from pic_batch import core
from pic_batch.core import Color, Edit, ExportOptions, Resize


def corners(image):
    w, h = image.size
    return [image.getpixel(p) for p in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))]


@pytest.fixture
def quad():
    image = Image.new("RGB", (4, 2))
    image.putdata([(i * 30, 0, 0) for i in range(8)])
    return image


T = Image.Transpose
OPS = {
    "cw": (lambda e: e.rotated(1), T.ROTATE_270),
    "half": (lambda e: e.rotated(2), T.ROTATE_180),
    "ccw": (lambda e: e.rotated(3), T.ROTATE_90),
    "h": (Edit.flipped_horizontal, T.FLIP_LEFT_RIGHT),
    "v": (Edit.flipped_vertical, T.FLIP_TOP_BOTTOM),
}


@pytest.mark.parametrize("a", OPS)
@pytest.mark.parametrize("b", OPS)
@pytest.mark.parametrize("c", OPS)
def test_sequences_match_doing_each_step(quad, a, b, c):
    edit, expected = Edit(), quad
    for name in (a, b, c):
        edit = OPS[name][0](edit)
        expected = expected.transpose(OPS[name][1])
    result = core.apply_edit(quad, edit)
    assert result.size == expected.size and result.tobytes() == expected.tobytes()


@pytest.mark.parametrize("turns", range(4))
@pytest.mark.parametrize("flipped", [False, True])
def test_crop_drawn_on_display_is_what_you_get(turns, flipped):
    image = Image.effect_noise((40, 20), 80)
    edit = Edit(turns, flipped)
    shown = core.orient(image, edit)
    rect = (0.1, 0.2, 0.6, 0.9)
    cropped = edit.with_display_crop(rect)
    assert cropped.display_crop() == pytest.approx(rect)
    expected = shown.crop(core.crop_box(shown.size, rect))
    result = core.apply_edit(image, cropped)
    assert result.size == expected.size and result.tobytes() == expected.tobytes()
    assert core.output_size(image.size, cropped, Resize()) == expected.size


def test_resize():
    assert Resize("width", 1000).apply((4000, 3000)) == (1000, 750)
    assert Resize("height", 1000).apply((4000, 3000)) == (1333, 1000)
    assert Resize("long", 1000).apply((3000, 4000)) == (750, 1000)
    assert Resize("short", 1000).apply((3000, 4000)) == (1000, 1333)
    assert Resize("width", 1000).apply((400, 300)) == (400, 300)
    assert Resize("width", 1000, True).apply((400, 300)) == (1000, 750)


def make_heic(path, size=(400, 300)):
    exif = Image.Exif()
    exif[0x010F] = "Apple"
    Image.linear_gradient("L").resize(size).convert("RGB").save(path, exif=exif, quality=80)


@pytest.mark.parametrize("fmt", ["jpg", "png", "heic"])
def test_export_edits_metadata_and_never_overwrites(tmp_path, fmt):
    source = tmp_path / "照片 1.heic"
    make_heic(source)
    out = tmp_path / "导出"
    out.mkdir()
    options = ExportOptions(out, fmt, resize=Resize("width", 150))
    first = core.export_one(source, Edit().rotated(1), options)
    before = first.read_bytes()
    second = core.export_one(source, Edit(), options)
    assert [first.name, second.name] == [f"照片 1.{fmt}", f"照片 1 (1).{fmt}"]
    assert first.read_bytes() == before
    with Image.open(first) as image:
        assert image.size == (150, 200)
        assert image.getexif()[0x010F] == "Apple"
    bare = core.export_one(source, Edit(), ExportOptions(out, fmt, keep_metadata=False))
    assert b"Apple" not in bare.read_bytes()


def test_camera_orientation_is_applied_once(tmp_path):
    source = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (40, 20)).save(source, exif=exif)
    target = core.export_one(source, Edit(), ExportOptions(tmp_path))
    with Image.open(target) as image:
        assert image.size == (20, 40)
        assert image.getexif().get(0x0112, 1) == 1


def test_transparent_png_becomes_white_in_jpg(tmp_path):
    source = tmp_path / "a.png"
    Image.new("RGBA", (8, 8), (0, 0, 0, 0)).save(source)
    with Image.open(core.export_one(source, Edit(), ExportOptions(tmp_path))) as image:
        assert min(image.getpixel((4, 4))) > 250


def test_bad_photo_does_not_stop_the_batch(tmp_path):
    good, bad = tmp_path / "good.heic", tmp_path / "bad.heic"
    make_heic(good)
    bad.write_bytes(b"not a photo")
    out = tmp_path / "out"
    out.mkdir()
    results = {}
    core.export_all([(bad, Edit()), (good, Edit())], ExportOptions(out),
                    lambda s, t, e: results.update({s.name: (t, e)}), threading.Event())
    assert results["good.heic"][1] is None and results["bad.heic"][1]
    assert [p.name for p in out.iterdir()] == ["good.jpg"]


@pytest.mark.parametrize("turns", range(4))
def test_own_size_wins_and_follows_rotation(tmp_path, turns):
    source = tmp_path / "a.heic"
    make_heic(source)
    edit = Edit().with_display_scale(0.5, 0.25).rotated(turns)
    expected = (75, 200) if turns % 2 else (200, 75)
    options = ExportOptions(tmp_path, "png", resize=Resize("width", 50))
    assert core.output_size((400, 300), edit, options.resize) == expected
    with Image.open(core.export_one(source, edit, options)) as image:
        assert image.size == expected


def test_scale_is_kept_when_crop_changes():
    edit = Edit().with_display_scale(0.5, 0.5).with_display_crop((0, 0, 0.5, 1))
    assert core.output_size((400, 300), edit, Resize("width", 50)) == (100, 150)


@pytest.mark.parametrize("fmt", ["jpg", "png", "heic"])
@pytest.mark.parametrize("keep", [True, False])
def test_resolution_is_written(tmp_path, fmt, keep):
    source = tmp_path / "a.heic"
    make_heic(source)
    target = core.export_one(source, Edit(ppi=300), ExportOptions(tmp_path, fmt, keep_metadata=keep))
    with Image.open(target) as image:
        image.load()
        assert core.source_ppi(image) == pytest.approx(300, abs=0.1)
        assert image.getexif()[0x011A] == 300
        assert (image.getexif().get(0x010F) == "Apple") == keep


@pytest.mark.parametrize("size", [(401, 299), (65, 31), (15, 9)])
def test_heic_keeps_odd_sizes_and_profile(tmp_path, size):
    from PIL import ImageCms

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    source = tmp_path / "a.png"
    Image.new("RGB", size, (200, 60, 30)).save(source, icc_profile=profile)
    with Image.open(core.export_one(source, Edit(), ExportOptions(tmp_path, "heic"))) as image:
        assert image.size == size
        assert image.info["icc_profile"] == profile
        assert image.getpixel((3, 3)) == pytest.approx((200, 60, 30), abs=6)


def test_transparent_png_stays_transparent_in_heic(tmp_path):
    source = tmp_path / "a.png"
    Image.new("RGBA", (64, 64), (0, 0, 0, 0)).save(source)
    with Image.open(core.export_one(source, Edit(), ExportOptions(tmp_path, "heic"))) as image:
        assert image.mode == "RGBA" and image.getpixel((30, 30))[3] == 0


@pytest.mark.parametrize("suffix", ["jpg", "png", "webp", "tif", "bmp", "gif", "avif"])
@pytest.mark.parametrize("fmt", ["jpg", "png", "heic"])
def test_common_inputs(tmp_path, suffix, fmt):
    source = tmp_path / f"a.{suffix}"
    Image.new("RGB", (80, 40), (200, 60, 30)).save(source)
    assert core.collect_photos([tmp_path]) == [source.resolve()]
    with Image.open(core.export_one(source, Edit(turns=1), ExportOptions(tmp_path, fmt))) as image:
        assert image.size == (40, 80)
        assert image.convert("RGB").getpixel((20, 40)) == pytest.approx((200, 60, 30), abs=10)
        assert 273 not in image.getexif()  # TIFF layout must not leak


@pytest.mark.parametrize("mode", ["1", "L", "LA", "P", "CMYK", "I;16", "RGBA"])
def test_unusual_modes(tmp_path, mode):
    source = tmp_path / "a.tif"
    Image.new(mode, (32, 32)).save(source)
    for fmt in core.FORMATS:
        core.export_one(source, Edit(color=Color(10, 10, 10, 10)), ExportOptions(tmp_path, fmt))


def test_color():
    image = Image.new("RGB", (1, 1), (200, 100, 50))

    def get(**kw):
        return Color(**kw).apply(image).getpixel((0, 0))

    assert get() == (200, 100, 50)
    assert all(a > b for a, b in zip(get(brightness=50), (200, 100, 50)))
    assert get(contrast=50)[0] > 200 and get(contrast=50)[2] < 50
    grey = get(saturation=-100)
    assert max(grey) - min(grey) <= 1
    red, green, blue = get(hue=120)
    assert green > red
    assert get(hue=180) == get(hue=-180)
    assert Color(100).apply(Image.new("RGB", (1, 1), "white")).getpixel((0, 0)) == (255, 255, 255)
    lum = lambda p: sum(a * b for a, b in zip(p, (0.2126, 0.7152, 0.0722)))
    assert math.isclose(lum(get(hue=20)), lum((200, 100, 50)), abs_tol=1.5)


def test_huge_output_is_refused(tmp_path):
    source = tmp_path / "a.png"
    Image.new("RGB", (10, 10)).save(source)
    with pytest.raises(ValueError):
        core.export_one(source, Edit(scale=(5000, 5000)), ExportOptions(tmp_path))
    assert list(tmp_path.iterdir()) == [source]
