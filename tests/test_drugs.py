"""Drug ideas: parsing and ranking, on small files in the real PRISM 19Q4 / DepMap 24Q4 formats."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipfucci import drugs as D  # noqa: E402

DRUGS = [  # column_name, name, moa, target
    ("BRD-1::2.5::HTS", "palbociclib", "CDK inhibitor", "CDK4, CDK6"),
    ("BRD-2::2.5::HTS", "paclitaxel", "tubulin polymerization inhibitor", "BCL2, MAP2, MAP4, TUBB"),
    ("BRD-3::2.5::HTS", "hydroxyurea", "ribonucleotide reductase inhibitor", "RRM1, RRM2"),
    ("BRD-4::2.5::HTS", "barasertib", "Aurora kinase inhibitor", "AURKB"),
    ("BRD-5::2.5::HTS", "aspirin", "cyclooxygenase inhibitor", "PTGS1, PTGS2"),
    ("BRD-6::2.5::HTS", "etoposide", "topoisomerase inhibitor", "TOP2A, TOP2B"),
]


def make_data(d: Path):
    d.mkdir(parents=True, exist_ok=True)
    lines = ["ACH-000001", "ACH-000002", "ACH-000681"]
    rng = np.random.default_rng(0)
    lfc = rng.normal(0, 0.3, (3, len(DRUGS)))
    lfc[2, 1] = -3.0  # A549 very sensitive to paclitaxel
    lfc[2, 0] = -1.0
    lfc[0, 4] = np.nan
    with open(d / D.FILES["prism_lfc"][1], "w") as fh:
        fh.write("," + ",".join(c for c, *_ in DRUGS) + "\n")
        for ln, row in zip(lines, lfc):
            fh.write(ln + "," + ",".join("NA" if not np.isfinite(v) else f"{v:.4f}" for v in row) + "\n")
    with open(d / D.FILES["prism_drugs"][1], "w") as fh:
        fh.write("column_name,broad_id,name,dose,screen_id,moa,target,disease.area,indication,smiles,phase\n")
        for c, n, m, t in DRUGS:
            fh.write(f'{c},{c.split("::")[0]},{n},2.5,HTS,{m},"{t}",NA,NA,CCO,Launched\n')
    with open(d / D.FILES["prism_lines"][1], "w") as fh:
        fh.write("row_name,depmap_id,ccle_name,primary_tissue\n")
        for ln in lines:
            fh.write(f"{ln},{ln},X_LUNG,lung\n")
    with open(d / D.FILES["models"][1], "w") as fh:
        fh.write("ModelID,PatientID,CellLineName,StrippedCellLineName,DepmapModelType,OncotreeLineage,OncotreePrimaryDisease\n")
        fh.write("ACH-000001,P1,NIH:OVCAR-3,NIHOVCAR3,HGSOC,Ovary/Fallopian Tube,Ovarian Epithelial Tumor\n")
        fh.write("ACH-000002,P2,HL-60,HL60,AML,Myeloid,Acute Myeloid Leukemia\n")
        fh.write("ACH-000681,P3,A549,A549,LUAD,Lung,Non-Small Cell Lung Cancer\n")
        fh.write("ACH-001086,P4,HeLa,HELA,CAD,Cervix,Cervical Adenocarcinoma\n")


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("PIPFUCCI_SUPPORT_DIR", str(tmp_path / "support"))
    D._CACHE.clear()
    make_data(D.data_dir())
    yield D
    D._CACHE.clear()


def test_expected_phase():
    assert D.expected_phase("CDK4, CDK6", "CDK inhibitor")[0] == "G1"
    assert D.expected_phase("BCL2, MAP2, TUBB", "tubulin polymerization inhibitor")[0] == "G2/M"
    assert D.expected_phase("RRM1, RRM2", "ribonucleotide reductase inhibitor")[0] == "S"
    assert D.expected_phase("TOP2A", "topoisomerase inhibitor")[0] == "G2/M"
    assert D.expected_phase("", "tubulin inhibitor")[0] == "G2/M"
    assert D.expected_phase("PTGS1", "cyclooxygenase inhibitor")[0] is None
    ph, why = D.expected_phase("CDK1, CDK2, CDK5, CDK9", "CDK inhibitor")  # dinaciclib: pan-CDK
    assert ph is None and "several phases" in why


def test_models_and_rank(data):
    m = D.models()
    assert set(m["id"]) == {"ACH-000001", "ACH-000002", "ACH-000681", "ACH-001086"}
    assert m.set_index("id").loc["ACH-000681", "prism"] and not m.set_index("id").loc["ACH-001086", "prism"]
    r = D.rank("ACH-000681", "stop")
    assert r["line"] == "A549" and r["rows"][0]["name"] == "paclitaxel"
    assert r["rows"][0]["left_pct"] == pytest.approx(12.5) and r["rows"][0]["phase"] == "G2/M"
    json.dumps(r, allow_nan=False)  # no NaN reaches the page
    assert [x["name"] for x in D.rank("ACH-000681", "G1")["rows"]] == ["palbociclib"]
    assert {x["name"] for x in D.rank("ACH-000681", "G2/M")["rows"]} == {"paclitaxel", "barasertib", "etoposide"}
    assert len(D.rank("ACH-000681", "G1", only_phase=False)["rows"]) == len(DRUGS)
    with pytest.raises(ValueError, match="did not measure"):
        D.rank("ACH-001086", "stop")


def test_export(data, tmp_path):
    r = D.rank("ACH-000681", "stop")
    r["rows"][0]["pred"] = {"g1s": -0.4, "g2m": 0.6, "call": "towards G2/M"}
    p = D.export_csv(r, tmp_path / "out")
    text = p.read_text()
    assert "paclitaxel" in text and "towards G2/M" in text and "PRISM" in text


def test_cellgemma_scoring():
    from pipfucci import cellgemma as CG

    assert CG.score({g: 0.3 for g in CG.G2M_GENES})["call"].startswith("towards G2/M")
    both = CG.score({**{g: -0.2 for g in CG.S_GENES}, **{g: -0.2 for g in CG.G2M_GENES}})
    assert both["call"].startswith("slows the cycle") and CG.fit(both, "G1") > 0 > CG.fit(both, "S") - 1
    assert CG.score({})["call"].startswith("little change")
    b = CG.baseline({"MCM5": 5.0, "ZERO": 0.0})
    assert "ZERO" not in b and abs(b["MCM5"] - np.log1p(31 / 100)) < 1e-9


def test_numpy_decoder_matches_the_card(tmp_path):
    """The numpy ExpressionDecoder computes the model card's forward pass (BatchNorm, MLP, ELU-like)."""
    sys.path.insert(0, str(Path(D.__file__).parent / "addon_workers"))
    pytest.importorskip("safetensors")
    from safetensors.numpy import save_file

    import cellgemma_worker as W

    rng = np.random.default_rng(1)
    bn = {"weight": rng.random(13).astype(np.float32) + 0.5, "bias": rng.random(13).astype(np.float32),
          "running_mean": rng.random(13).astype(np.float32), "running_var": rng.random(13).astype(np.float32) + 0.5,
          "num_batches_tracked": np.array(3, dtype=np.int64)}
    w = {f"bn0.{k}": v for k, v in bn.items()} | {f"mlp.0.{k}": v for k, v in bn.items()}
    dims = [13, 32, 32, 32, 1]
    for n, (a, b) in enumerate(zip(dims[:-1], dims[1:])):
        w[f"mlp.{1 + 2 * n}.weight"] = rng.normal(0, 0.3, (b, a)).astype(np.float32)
        w[f"mlp.{1 + 2 * n}.bias"] = rng.normal(0, 0.1, b).astype(np.float32)
    save_file(w, str(tmp_path / "model.safetensors"))
    (tmp_path / "mean_delta_global.json").write_text('{"a": 0.1}')
    (tmp_path / "genes.json").write_text('["A"]')
    dec = W.Decoder(str(tmp_path))
    feats = rng.random((5, 12))
    ctrl = rng.random(5) + 0.1
    x = np.concatenate([feats, ctrl[:, None]], axis=1)
    x = (x - bn["running_mean"]) / np.sqrt(bn["running_var"] + 1e-5) * bn["weight"] + bn["bias"]
    for n in range(4):
        x = x @ w[f"mlp.{1 + 2 * n}.weight"].T + w[f"mlp.{1 + 2 * n}.bias"]
        if n < 3:
            x = np.maximum(x, 0)
    c = ctrl[:, None] - np.where(x >= 0, 1e-6, -1e-6)
    want = (np.where(x > 0, x, c * (np.exp(np.minimum(x / c, 88)) - 1)) + 1e-6).ravel()
    np.testing.assert_allclose(dec(feats, ctrl), want, rtol=1e-6)


def test_predictions_through_the_add_on(data, tmp_path, monkeypatch):
    from pipfucci import addons
    from pipfucci import cellgemma as CG

    d = addons.env_dir("cellgemma")
    (d / "env" / "bin").mkdir(parents=True)
    (d / "env" / "bin" / "python").symlink_to(sys.executable)
    (d / "installed.json").write_text('{"addon": "cellgemma"}')
    monkeypatch.setitem(addons.ADDONS["cellgemma"], "worker", str(Path(__file__).parent / "fake_cellgemma_worker.py"))
    monkeypatch.setenv("PIPFUCCI_WORKERS", str(addons.WORKERS))
    (D.data_dir() / "expression").mkdir()
    (D.data_dir() / "expression" / "ACH-000681.json").write_text(json.dumps({"MCM5": 6.0, "CDK1": 5.0}))
    (D.data_dir() / "expression" / "ACH-001086.json").write_text(json.dumps({"MCM5": 6.0, "CDK1": 5.0}))
    res = D.rank("ACH-000681", "stop")
    out = CG.predict_job(res, "ACH-000681", "stop", 3, lambda **kw: None, None)
    pac = next(r for r in out["rows"] if r["name"] == "paclitaxel")
    assert pac["pred"]["call"].startswith("towards G2/M") and pac["left_pct"] == pytest.approx(12.5)
    # HeLa is not in the screen: the drugs known to act in G2/M are predicted and ranked by fit
    out = CG.predict_job(None, "ACH-001086", "G2/M", 5, lambda **kw: None, None)
    assert out["predicted_only"] and out["rows"][0]["name"] == "paclitaxel"
    assert all(r["left_pct"] is None for r in out["rows"])
    json.dumps(out, allow_nan=False)


def test_state_predictions_through_the_add_on(data, tmp_path, monkeypatch):
    from pipfucci import addons
    from pipfucci import statepred

    d = addons.env_dir("state")
    (d / "env" / "bin").mkdir(parents=True)
    (d / "env" / "bin" / "python").symlink_to(sys.executable)
    (d / "installed.json").write_text('{"addon": "state"}')
    monkeypatch.setitem(addons.ADDONS["state"], "worker", str(Path(__file__).parent / "fake_state_worker.py"))
    monkeypatch.setenv("PIPFUCCI_WORKERS", str(addons.WORKERS))
    h5 = tmp_path / "cells.h5ad"
    h5.write_bytes(b"not read by the fake worker")
    res = D.rank("ACH-000681", "stop")
    out = statepred.predict_job(res, "ACH-000681", "stop", h5ad=str(h5), n=4, report=lambda **kw: None, cancel=None)
    pac = next(r for r in out["rows"] if r["name"] == "paclitaxel")
    assert pac["pred_state"]["call"].startswith("towards G2/M") and pac["pred_state"]["n_genes"] > 50
    palbo = next(r for r in out["rows"] if r["name"] == "palbociclib")
    assert palbo["pred_state"]["call"].startswith("slows the cycle")
    assert "hydroxyurea" not in {r["name"] for r in out["rows"] if r.get("pred_state")}  # not in Tahoe
    assert "of your cells" in out["state_note"]
    json.dumps(out, allow_nan=False)
