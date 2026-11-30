"""M9: every number in the report comes from the evaluation outputs; nothing simulated or
augmented is presented as a BAKO result; the committed documents are up to date."""

from __future__ import annotations

import re
import shutil

import pytest

from ml.pipeline import report

from .conftest import ROOT

# a number that is not part of an identifier such as ML-A1, Q13, R4 or ci95
NUM = re.compile(r"(?<![A-Za-z\-_\d.])\d+(?:\.\d+)?(?![A-Za-z_\d])")


@pytest.fixture(scope="module")
def outputs():
    o = report.load_outputs()
    needed = {"ML-A1", "ML-A1-sensitivity", "ML-A2", "ML-B1", "ML-B2", "ML-C", "ML-D", "Sentences"}
    missing = needed - set(o)
    assert not missing, f"run python -m ml.pipeline.report --run first: missing {missing}"
    return o


def output_numbers() -> set[str]:
    raw = " ".join(p.read_text(encoding="utf-8") for p in report.EVAL.glob("*.json"))
    return set(re.findall(r"\d+(?:\.\d+)?", raw))


@pytest.mark.parametrize("doc", ["validation", "report"])
def test_every_number_comes_from_evaluation_outputs(outputs, doc):
    text = report.validation_md(outputs) if doc == "validation" else report.report_md(outputs)
    allowed = output_numbers()
    for n in NUM.findall(text):
        assert n in allowed, f"{n} in {doc} is not in any evaluation output"


def test_nothing_simulated_or_augmented_is_a_bako_result(outputs):
    for module, data, _measured, decision in report.measured_rows(outputs):
        text = f"{module} {data}".lower()
        if "synthetic" in text or "simulated" in text:
            assert "never a bako result" in decision.lower()
        if "augmented" in text and "real test" not in text:
            assert any(w in decision.lower() for w in ("sensitivity", "advisor", "not promotable", "not a field"))
    md = report.report_md(outputs)
    assert "says nothing about prediction quality at BAKO" in md
    assert "What was not shown" in md


def test_committed_documents_are_up_to_date(outputs):
    assert (ROOT / "docs" / "ml" / "VALIDATION.md").read_text(encoding="utf-8") == report.validation_md(outputs)
    assert (ROOT / "docs" / "ml" / "REPORT.md").read_text(encoding="utf-8") == report.report_md(outputs)
    prop = (ROOT / "docs" / "ml" / "PROPOSAL.md").read_text(encoding="utf-8")
    assert prop.count(report.START) == 1 and report.measured_table(outputs) in prop


def test_proposal_block_is_idempotent(outputs, tmp_path):
    shutil.copy(ROOT / "docs" / "ml" / "PROPOSAL.md", tmp_path / "PROPOSAL.md")
    report.write_docs(outputs, tmp_path)
    once = (tmp_path / "PROPOSAL.md").read_text(encoding="utf-8")
    report.write_docs(outputs, tmp_path)
    assert (tmp_path / "PROPOSAL.md").read_text(encoding="utf-8") == once
    assert once.count(report.START) == 1


def test_demo_replay_never_posts():
    from ml.demo import replay

    out = replay(capture="iss-capture")
    assert out["windows"] == 59
    assert all(f["transport"] == "replay" and not f["would_post"] for f in out["findings"])
