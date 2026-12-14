"""Western blot experiments on synthetic blots with known band amounts."""
import io
import json

import numpy as np
import pytest
from PIL import Image

from pipfucci import blots

AMOUNTS = [1.0, 0.5, 2.0, 1.5, 0.25, 1.0]
LOADING = [1.0, 0.8, 1.2, 1.0, 0.9, 1.1]


@pytest.fixture(autouse=True)
def blot_root(tmp_path, monkeypatch):
    monkeypatch.setenv("PIPFUCCI_BLOTS_DIR", str(tmp_path / "blots"))


def build(tmp_path, reps=3, light=False, rotation=0.0, bits=16, peak=20000, noise=None, name="Test"):
    """An experiment: one target and a loading control, each its own image, in every replicate."""
    e = blots.new_experiment(name)
    e["proteins"] = [{"id": "p1", "name": "Target", "role": "target"}, {"id": "p2", "name": "Actin", "role": "loading"}]
    e = blots.save_exp(e)
    ext = ".tif" if bits == 16 else ".jpg"
    truth = []
    for r in range(reps):
        z = noise[r] if noise else [1] * 6
        amts = [a * l * k for a, l, k in zip(AMOUNTS, LOADING, z)]
        m1 = blots.synthetic_image(str(tmp_path / f"t{r}{ext}"), amts, 37, seed=r, light_background=light,
                                   rotation=rotation, bits=bits, peak=peak)
        m2 = blots.synthetic_image(str(tmp_path / f"a{r}{ext}"), LOADING, 42, seed=50 + r, light_background=light,
                                   rotation=rotation, bits=bits)
        e = blots.add_image(e, r, "p1", "chemi", str(tmp_path / f"t{r}{ext}"))
        e = blots.add_image(e, r, "p2", "chemi", str(tmp_path / f"a{r}{ext}"))
        for pid, m in (("p1", m1), ("p2", m2)):
            ent = e["data"][str(r)][pid]
            ent["rect"], ent["rotation"] = m["rect"], -rotation
        truth.append(np.array([a * k for a, k in zip(AMOUNTS, z)]) / (AMOUNTS[0] * z[0]))
    return blots.save_exp(e), truth


def rel(an, r=0, t=0):
    return np.array([x["relative"] for x in an["replicates"][r]["results"][t]["lanes"]])


@pytest.mark.parametrize("light", [False, True])
def test_each_replicate_recovers_the_amounts(tmp_path, light):
    e, truth = build(tmp_path, light=light)
    an = blots.analyze(e)
    for r in range(3):
        assert np.allclose(rel(an, r), truth[r], rtol=0.02), rel(an, r)
        assert an["replicates"][r]["rows"]["p1"]["inverted"] is light
    assert not any("saturated" in w for rep in an["replicates"] for w in rep["warnings"])


def test_average_sd_and_test_across_replicates(tmp_path):
    noise = [[1, 1.1, 0.9, 1.05, 0.95, 1], [1, 0.9, 1.1, 0.95, 1.05, 1], [1, 1.0, 1.0, 1.0, 1.0, 1]]
    e, truth = build(tmp_path, noise=noise)
    an = blots.analyze(e)
    lanes = an["summary"][0]["lanes"]
    want = np.mean(truth, axis=0)
    assert np.allclose([x["mean"] for x in lanes], want, rtol=0.02)
    assert lanes[0]["mean"] == pytest.approx(1.0) and lanes[0]["p"] is None and lanes[0]["n"] == 3
    assert abs(lanes[2]["sd"] - np.std([t[2] for t in truth], ddof=1)) < 0.03
    assert lanes[2]["p"] < 0.05 and lanes[5]["p"] is None or lanes[5]["p"] > 0.05  # 2-fold vs unchanged


def test_tilted_blots_straightened(tmp_path):
    e, truth = build(tmp_path, reps=1, rotation=2.0)
    assert np.allclose(rel(blots.analyze(e)), truth[0], rtol=0.03)


def test_saturation_and_jpeg_warnings(tmp_path):
    e, _ = build(tmp_path, reps=1, peak=45000)
    w = blots.analyze(e)["replicates"][0]["warnings"]
    assert any("saturated pixels in lane 3, 4;" in x for x in w)
    e, truth = build(tmp_path, reps=1, bits=8, name="Jpeg")
    an = blots.analyze(e)
    assert any("JPEG" in x for x in an["replicates"][0]["warnings"])
    assert np.allclose(rel(an), truth[0], rtol=0.1)


def test_custom_lane_widths_are_used(tmp_path):
    e, truth = build(tmp_path, reps=1)
    an = blots.analyze(e)
    lanes = an["replicates"][0]["rows"]["p1"]["lanes"]
    # narrow lane 3 to half its width: its band is cut, so its volume drops
    custom = [[ln["x0"], ln["x1"]] for ln in lanes]
    mid = (custom[2][0] + custom[2][1]) / 2
    custom[2] = [mid - 10, mid + 10]
    e["data"]["0"]["p1"]["lanes"] = custom
    an2 = blots.analyze(blots.save_exp(e))
    assert an2["replicates"][0]["rows"]["p1"]["custom"]
    assert an2["replicates"][0]["rows"]["p1"]["lanes"][2]["volume"] < 0.6 * lanes[2]["volume"]
    e["lanes"] = 5  # a different lane count drops the custom lanes
    assert blots.save_exp(e)["data"]["0"]["p1"]["lanes"] is None


def test_checklist_and_figure_picks(tmp_path):
    e, _ = build(tmp_path, reps=2)
    ck = blots.checklist(e)
    # 3 replicates (2 filled) x 2 proteins x 3 items + 2 kDa + loading + target; no colorimetric images yet
    assert ck["total"] == 3 * 2 * 3 + 2 + 2
    assert sum("colorimetric" in m["text"] for m in ck["missing"]) == 6
    assert sum("chemiluminescence" in m["text"] for m in ck["missing"]) == 2  # replicate 3
    assert sum("kDa" in m["text"] for m in ck["missing"]) == 2
    e = blots.add_image(e, 1, "p1", "color", str(tmp_path / "t1.tif"))
    e["data"]["1"]["p1"]["marks"] = [{"y": 120, "kda": 50}, {"y": 200, "kda": 37}]
    e["figure"]["pick"]["p1"] = 1
    e = blots.save_exp(e)
    ck = blots.checklist(e)
    assert ck["kda"]["p1"] and not ck["kda"]["p2"]
    an = blots.analyze(e)
    f = {x["id"]: x for x in an["figure"]}
    assert f["p1"]["replicate"] == 1 and f["p2"]["replicate"] == 0 and len(f["p1"]["centers"]) == 6
    assert f["p1"]["choices"] == [0, 1]
    e["proteins"] = [p for p in e["proteins"] if p["role"] == "target"]
    assert any("loading control" in m["text"] for m in blots.checklist(blots.save_exp(e))["missing"])


def test_images_are_copied_and_replaced(tmp_path):
    e, _ = build(tmp_path, reps=1)
    imgs = blots.folder("Test") / "images"
    first = e["data"]["0"]["p1"]["chemi"]["file"]
    assert (imgs / first).exists()
    e = blots.add_image(e, 0, "p1", "chemi", str(tmp_path / "a0.tif"))  # a new picture for the same slot
    assert e["data"]["0"]["p1"]["rect"] is None and not (imgs / first).exists()
    e = blots.remove_image(e, 0, "p1", "chemi")
    assert "p1" not in e["data"]["0"]
    assert (tmp_path / "t0.tif").exists()  # the original is never touched


def test_previews_and_figure_strip(tmp_path):
    e, _ = build(tmp_path, reps=1)
    ent = e["data"]["0"]["p1"]
    path = blots.image_path(e, ent["chemi"]["file"])
    im = Image.open(io.BytesIO(blots.preview_chemi(path, 0)))
    w, h = im.size
    assert im.mode == "L" and np.asarray(im).mean() > 128  # dark bands on light
    lad = tmp_path / "lad.png"
    blots.synthetic_ladder(str(lad), (w, h))
    assert Image.open(io.BytesIO(blots.preview_color(lad, 1.5, (w, h)))).size == (w, h)
    strip = Image.open(io.BytesIO(blots.crop_png(path, 0, "auto", ent["rect"], 1.0)))
    x0, y0, x1, y1 = ent["rect"]
    assert strip.size == (x1 - x0, y1 - y0)
    darker = Image.open(io.BytesIO(blots.crop_png(path, 0, "auto", ent["rect"], 2.0)))
    assert np.asarray(darker).mean() < np.asarray(strip).mean()
    # the uncropped blot, with the strip's contrast: its part inside the box is the strip, pixel for pixel
    whole = np.asarray(Image.open(io.BytesIO(blots.crop_png(path, 0, "auto", [0, 0, w, h], 1.0, max_w=10_000, levels=ent["rect"]))))
    x0, y0, x1, y1 = blots._clip_rect(ent["rect"], w, h)
    assert whole.shape == (h, w) and np.array_equal(whole[y0:y1, x0:x1], np.asarray(strip))


def test_example_experiment(tmp_path):
    e = blots.example()
    an = blots.analyze(e)
    ck = an["checklist"]
    assert [m["text"] for m in ck["missing"] if "colorimetric" in m["text"]] == ["Replicate 3 · Cyclin B1: colorimetric (ladder) image"]
    p21 = an["summary"][0]["lanes"]
    assert p21[3]["mean"] > 3 and an["summary"][1]["lanes"][3]["mean"] < 0.4
    assert len(an["figure"]) == 3 and all(f["marks"] for f in an["figure"])
    json.dumps(an, allow_nan=False)
    assert blots.export_csv(an).read_text(encoding="utf-8-sig").count("p21") >= 6


def test_proprietary_format_explains_how_to_export(tmp_path):
    e = blots.new_experiment("X")
    p = tmp_path / "blot.scn"
    p.write_bytes(b"x")
    with pytest.raises(ValueError, match="Export for Analysis"):
        blots.add_image(e, 0, "p1", "chemi", str(p))


def test_page_endpoints(tmp_path):
    from pipfucci import server

    blots.synthetic_image(str(tmp_path / "t.tif"), AMOUNTS, 37)
    an = server.blot_post("blot_new", {"title": "Mine"})
    assert an["exp"]["name"] == "Mine" and an["checklist"]["done"] == 2  # a target and a loading control are set up
    an = server.blot_post("blot_add_image", {"name": "Mine", "rep": 0, "pid": "p1", "kind": "chemi", "path": str(tmp_path / "t.tif")})
    e = an["exp"]
    e["data"]["0"]["p1"]["rect"] = [80, 100, 620, 170]
    e["names"] = ["Ctrl", "A", "B", "C", "D", "E"]
    an = server.blot_post("blot_save", {"exp": e})
    assert an["replicates"][0]["rows"]["p1"]["lanes"] and an["exp"]["names"][0] == "Ctrl"
    assert server.blot_post("blot_list", {})["experiments"][0]["name"] == "Mine"
    png = server.blot_get("blot_image", {"name": "Mine", "rep": "0", "pid": "p1"})
    assert png[:4] == b"\x89PNG"
    png = server.blot_get("blot_crop", {"name": "Mine", "rep": "0", "pid": "p1", "x0": "80", "y0": "100", "x1": "620", "y1": "170"})
    assert png[:4] == b"\x89PNG"
    an = server.blot_post("blot_rename", {"name": "Mine", "title": "Mine 2"})
    assert an["exp"]["name"] == "Mine 2" and (blots.root() / "Mine 2" / "images").is_dir()
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>'
    assert server.blot_post("blot_save_figure", {"name": "Mine 2", "fig": "Final figure", "svg": svg})["path"].endswith("Final figure.svg")
    buf = io.BytesIO()
    Image.new("RGB", (60, 40), "white").save(buf, "PNG")
    import base64
    png = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    r = server.blot_post("blot_save_figure", {"name": "Mine 2", "fig": "Uncropped", "svg": svg, "png": png, "raster": "tif", "dpi": 600})
    with Image.open(r["path"]) as t:
        assert r["path"].endswith("Uncropped.tif") and round(t.info["dpi"][0]) == 600
    e = server.blot_post("blot_load", {"name": "Mine 2"})["exp"]
    assert e["figure"]["dpi"] == 300
    e["figure"]["dpi"] = 600
    assert server.blot_post("blot_save", {"exp": e})["exp"]["figure"]["dpi"] == 600
    levels = {"lx0": "80", "ly0": "100", "lx1": "620", "ly1": "170"}
    assert server.blot_get("blot_crop", {"name": "Mine 2", "rep": "0", "pid": "p1", "x0": "0", "y0": "0", "x1": "700", "y1": "300", **levels})[:4] == b"\x89PNG"
    assert server.blot_post("blot_export", {"name": "Mine 2"})["path"].endswith("band intensities.csv")
