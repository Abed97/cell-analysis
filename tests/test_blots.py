"""Western blot densitometry on synthetic blots with known band amounts."""
import json

import numpy as np
import pytest

from pipfucci import blots


def spec_for(path, meta, **kw):
    s = blots.default_spec(str(path))
    s["lanes"] = meta["lanes"]
    s["rows"][0]["rect"] = meta["rects"]["target"]
    s["rows"][1]["rect"] = meta["rects"]["loading"]
    s.update(kw)
    return s


AMOUNTS = (1.0, 0.5, 2.0, 1.5, 0.25, 1.0)


def rel(res):
    return np.array([x["relative"] for x in res["results"][0]["lanes"]])


@pytest.mark.parametrize("light", [False, True])
def test_normalised_amounts_are_recovered(tmp_path, light):
    p = tmp_path / "blot.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS, light_background=light)
    res = blots.analyze(spec_for(p, meta))
    assert res["images"][0]["inverted"] is light
    assert np.allclose(rel(res), np.array(AMOUNTS) / AMOUNTS[0], rtol=0.04), rel(res)
    # volumes themselves track the true band sums (background removed)
    vol = np.array([x["target"] for x in res["results"][0]["lanes"]])
    assert np.allclose(vol, meta["truth"]["target"], rtol=0.06)
    assert not [w for w in res["warnings"] if "saturated" in w]


def test_background_methods_agree_and_none_does_not(tmp_path):
    p = tmp_path / "blot.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS)
    truth = np.array(AMOUNTS) / AMOUNTS[0]
    assert np.allclose(rel(blots.analyze(spec_for(p, meta, background="edges"))), truth, rtol=0.05)
    # without background subtraction the uneven background squashes the differences
    flat = rel(blots.analyze(spec_for(p, meta, background="none")))
    assert abs(flat[2] - 2.0) > 0.3


def test_tilted_blot_measured_after_straightening(tmp_path):
    p = tmp_path / "tilted.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS, rotation=2.0)
    s = spec_for(p, meta)
    s["images"][0]["rotation"] = -2.0
    assert np.allclose(rel(blots.analyze(s)), np.array(AMOUNTS) / AMOUNTS[0], rtol=0.06)


def test_saturation_and_8bit_jpeg_warnings(tmp_path):
    p = tmp_path / "burnt.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS, peak=45000)  # lanes 3 and 4 clip at 65,535
    res = blots.analyze(spec_for(p, meta))
    sat = [w for w in res["warnings"] if "saturated" in w]
    assert sat and "lane 3, 4." in sat[0]
    j = tmp_path / "blot.jpg"
    meta = blots.synthetic(str(j), amounts=AMOUNTS, bits=8)
    res = blots.analyze(spec_for(j, meta))
    assert any("JPEG" in w for w in res["warnings"]) and any("8-bit" in w for w in res["warnings"])
    assert np.allclose(rel(res), np.array(AMOUNTS) / AMOUNTS[0], rtol=0.12)


def test_band_cut_by_the_box_is_flagged(tmp_path):
    p = tmp_path / "blot.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS)
    s = spec_for(p, meta)
    x0, y0, x1, y1 = s["rows"][0]["rect"]
    s["rows"][0]["rect"] = [x0, y0, x1, 132]  # the box ends at the band's middle
    assert any("touches" in w for w in blots.analyze(s)["warnings"])


def test_separate_loading_control_image_and_reference_lane(tmp_path):
    p = tmp_path / "blot.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS)
    q = tmp_path / "actin.tif"
    blots.synthetic(str(q), amounts=AMOUNTS)
    s = spec_for(p, meta, reference=2)
    s["images"].append({"path": str(q), "rotation": 0, "invert": "auto"})
    s["rows"][1]["image"] = 1
    r = rel(blots.analyze(s))
    assert np.allclose(r, np.array(AMOUNTS) / AMOUNTS[2], rtol=0.04) and abs(r[2] - 1) < 1e-9


def test_no_loading_control_and_saved_spec_round_trip(tmp_path):
    p = tmp_path / "blot.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS)
    s = spec_for(p, meta)
    s["rows"][1]["rect"] = None
    res = blots.analyze(s)
    assert any("not normalised" in w for w in res["warnings"]) and res["results"][0]["normalised"] is False
    blots.save_spec(res["spec"])
    again = blots.open_spec(str(p))
    assert again["rows"][0]["rect"] == res["spec"]["rows"][0]["rect"]
    csvp = blots.export_csv(blots.analyze(spec_for(p, meta)))
    text = csvp.read_text()
    assert "relative to lane 1" in text and "Target protein volume" in text
    json.dumps(res, allow_nan=False)


def test_proprietary_format_explains_how_to_export(tmp_path):
    p = tmp_path / "blot.scn"
    p.write_bytes(b"x")
    with pytest.raises(ValueError, match="Export for Analysis"):
        blots.open_spec(str(p))


def test_preview_is_reduced_by_a_whole_factor(tmp_path):
    p = tmp_path / "big.tif"
    import tifffile
    tifffile.imwrite(str(p), (np.random.default_rng(0).random((3000, 2000)) * 60000).astype(np.uint16))
    png, f = blots.preview_png(str(p), 0)
    from PIL import Image
    import io
    im = Image.open(io.BytesIO(png))
    assert f == 3 and im.size == (667, 1000)


def test_page_endpoints_open_measure_save(tmp_path):
    from pipfucci import server

    p = tmp_path / "blot.tif"
    meta = blots.synthetic(str(p), amounts=AMOUNTS)
    r = server.blot_post("blot_open", {"path": str(p)})
    assert r["ok"] and r["results"] == [] and r["images"][0]["factor"] == 1
    spec = r["spec"]
    spec["rows"][0]["rect"], spec["rows"][1]["rect"] = meta["rects"]["target"], meta["rects"]["loading"]
    r = server.blot_post("blot_measure", {"spec": spec})
    assert abs(r["results"][0]["lanes"][2]["relative"] - 2.0) < 0.05
    assert (tmp_path / "blot blot analysis" / "blot.json").exists()
    again = server.blot_post("blot_open", {"path": str(p)})  # opening it again brings the boxes back
    assert again["results"][0]["lanes"][2]["relative"] == r["results"][0]["lanes"][2]["relative"]
    assert server.blot_post("blot_export", {"spec": spec})["path"].endswith("band intensities.csv")
    svg = '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"></svg>'
    out = server.blot_post("blot_save_figure", {"name": "Target per lane", "svg": svg})
    assert out["path"].endswith("Target per lane.svg")
