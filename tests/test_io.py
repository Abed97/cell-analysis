"""Reading exports laid out like a real Incucyte export (names, LZW compression, 30 min frames)."""

import numpy as np
import tifffile

from pipfucci import io_incucyte as io


def write_export(folder, frames=4):
    rng = np.random.default_rng(1)
    for f in range(frames):
        mins = f * 30
        stamp = f"{mins // 1440:02d}d{(mins % 1440) // 60:02d}h{mins % 60:02d}m"
        for prefix in ("No HGF_No Osi", "Green No HGF_No Osi", "Red No HGF_No Osi"):
            img = (rng.random((104, 140)) * 3000).astype(np.uint16)
            tifffile.imwrite(folder / f"{prefix}_A1_1_{stamp}.tif", img, compression="lzw")


def test_export_like_hers(tmp_path):
    write_export(tmp_path)
    idx = io.scan_folder(tmp_path)
    assert idx["wells"] == ["A1"] and idx["n_frames"] == 4
    assert idx["suggested_interval_min"] == 30
    cmap = io.default_channel_map(idx)
    assert sorted(cmap.values()) == ["green", "phase", "red"]
    assert cmap["No HGF_No Osi"] == "phase"  # no channel word in the name -> phase
    mf = io.MovieFiles(idx, cmap)
    img = io.read_channel(mf.path(("A1", 1), 0, "red"))
    assert img.shape == (104, 140) and img.max() > 0


def test_lzw_falls_back_to_pillow_without_imagecodecs(tmp_path, monkeypatch):
    write_export(tmp_path, frames=1)
    path = next(tmp_path.glob("Red*.tif"))
    expected = tifffile.imread(path)

    def no_codec(*a, **k):
        raise ValueError("<COMPRESSION.LZW: 5> requires the 'imagecodecs' package")

    monkeypatch.setattr(tifffile, "imread", no_codec)
    got = io.read_channel(str(path))
    assert np.array_equal(got, expected.astype(np.float32))


def _png(path, arr):
    from PIL import Image

    Image.fromarray(arr).save(path)


def _stamp(f):
    mins = f * 30
    return f"{mins // 1440:02d}d{(mins % 1440) // 60:02d}h{mins % 60:02d}m"


def test_png_16bit_raw_export(tmp_path):
    rng = np.random.default_rng(2)
    imgs = {}
    for f in range(3):
        for prefix in ("Plate", "Green Plate", "Red Plate"):
            img = (rng.random((60, 80)) * 4000).astype(np.uint16)
            _png(tmp_path / f"{prefix}_B2_1_{_stamp(f)}.png", img)
            imgs[(prefix, f)] = img
    idx = io.scan_folder(tmp_path)
    assert idx["n_files"] == 9 and idx["n_frames"] == 3 and idx["image"]["formats"] == ["PNG"]
    assert idx["image"]["dtype"] == "uint16" and not idx["image"]["rgb"] and not idx["issues"]
    cmap = io.default_channel_map(idx)
    assert sorted(cmap.values()) == ["green", "phase", "red"]
    mf = io.MovieFiles(idx, cmap)
    np.testing.assert_array_equal(io.read_channel(mf.path(("B2", 1), 2, "green")), imgs[("Green Plate", 2)])


def test_png_tinted_display_export_reads_one_channel(tmp_path):
    """8-bit display PNGs: phase in grey, green and red tinted, with a white time stamp burnt in."""
    rng = np.random.default_rng(3)
    v = (rng.random((80, 100)) ** 3 * 255).astype(np.uint8)
    tints = {"Phase": (1, 1, 1), "Green": (0.25, 1, 0.1), "Red": (1, 0.15, 0.3)}
    for name, c in tints.items():
        rgb = np.stack([np.round(v * k) for k in c], axis=-1).astype(np.uint8)
        rgb[2:6, 2:30] = 255  # time stamp
        (tmp_path / name).mkdir()
        _png(tmp_path / name / f"Exp_C3_2_{_stamp(0)}.png", rgb)
    idx = io.scan_folder(tmp_path)
    assert idx["image"]["colour"] == "tinted" and not idx["image"]["rgb"]
    assert not any("merged" in t for t in idx["issues"]) and any("8-bit display" in t for t in idx["issues"])
    cmap = io.default_channel_map(idx)
    assert {k.split("/")[0]: c for k, c in cmap.items()} == {"Phase": "phase", "Green": "green", "Red": "red"}
    mf = io.MovieFiles(idx, cmap)
    g = io.read_channel(mf.path(("C3", 2), 0, "green"))
    assert g.shape == (80, 100)
    np.testing.assert_array_equal(g[10:], v[10:])  # the brightest of R, G, B is the channel itself


def test_png_merged_colour_export(tmp_path):
    rng = np.random.default_rng(4)
    phase = (rng.random((80, 100)) * 120).astype(np.float64)
    rgb = np.stack([phase, phase, phase], axis=-1)
    rgb[10:40, 10:40, 1] += 130  # green nuclei
    rgb[50:75, 50:90, 0] += 130  # red nuclei
    _png(tmp_path / f"Merge_A1_1_{_stamp(0)}.png", np.clip(rgb, 0, 255).astype(np.uint8))
    idx = io.scan_folder(tmp_path)
    assert idx["image"]["colour"] == "merged" and idx["image"]["rgb"]
    assert list(io.default_channel_map(idx).values()) == ["rgb"]


def test_png_next_to_tiff_uses_the_tiff(tmp_path):
    write_export(tmp_path, frames=2)
    for p in list(tmp_path.glob("*.tif")):
        _png(p.with_suffix(".png"), np.zeros((104, 140), np.uint16))
    idx = io.scan_folder(tmp_path)
    assert idx["n_files"] == 6 and all(r["path"].endswith(".tif") for r in idx["records"])
    assert any("6 PNG files have a TIFF copy" in t for t in idx["issues"])


def test_png_odd_modes(tmp_path):
    from PIL import Image

    v = (np.arange(48 * 64) % 251).astype(np.uint8).reshape(48, 64)
    Image.fromarray(v).convert("LA").save(tmp_path / "la.png")
    Image.fromarray(v).convert("P").save(tmp_path / "pal.png")
    np.testing.assert_array_equal(io.read_channel(str(tmp_path / "la.png")), v)
    assert io.read_channel(str(tmp_path / "pal.png")).shape == (48, 64)
