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
