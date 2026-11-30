"""M8: synthetic fleet, Module C models, local LLM rewording.

Done when: the synthetic models recover the generator's stated rules; no synthetic value can
reach the publisher."""

from __future__ import annotations

import ast
import json
from pathlib import Path

import httpx
import pytest

from ml import config
from ml.data import synth_fleet
from ml.explain.narrator import build_prompt, faithful, reword
from ml.explain.templates import render
from ml.io.synthdb import SynthDB
from ml.models.base import Finding
from ml.pipeline.eval_module_c import evaluate_module_c, to_markdown

ML = Path(__file__).resolve().parents[1]


# ---- synthetic fleet -------------------------------------------------------------------------

def test_fleet_written_to_its_own_db(tmp_path):
    db = SynthDB(tmp_path / "ml_synth.db")
    out = synth_fleet.write(db, n=50, seed=1)
    assert out == {"builds": 50, "events": 50 * 17}
    assert db.meta("rules") == synth_fleet.RULES
    assert {r["data_source"] for r in db.all("SELECT data_source FROM synthetic_events")} == {"synthetic"}
    assert "user" not in {c[1] for c in db.conn.execute("PRAGMA table_info(synthetic_events)")}
    db.close()


def test_fleet_follows_its_rules():
    builds, events = synth_fleet.generate(400, 42)
    import pandas as pd

    b, e = pd.DataFrame(builds), pd.DataFrame(events)
    assert 0.33 <= (b["variant"] == "B-Van").mean() <= 0.47                      # R2 share 40 %
    assert ((e["result"] == "not_ok") == (e["rework_min"] > 0)).all()             # R4
    assert e["rework_min"][e["rework_min"] > 0].between(10, 20).all()
    assert 9 <= e["wait_min"].mean() <= 11                                         # R5


# ---- Module C recovers the stated rules ----------------------------------------------------------

@pytest.fixture(scope="module")
def module_c():
    return evaluate_module_c(n=400, seed=42)


def test_c1_recovers_bvan_rule_and_calibrated_interval(module_c):
    c1 = module_c["ML-C1"]
    r2 = c1["rule_R2_bvan_extra_min"]
    assert r2["stated"] == 65.0
    assert r2["learned"] > 0 and abs(r2["learned"] - r2["stated"]) <= 0.25 * r2["stated"]   # within 25 %
    assert 0.74 <= c1["coverage_80"] <= 0.90                                                # 80 % interval
    assert c1["mae_h"] < c1["baseline_mae_h"]


def test_c2_recovers_harness_rule(module_c):
    c2 = module_c["ML-C2"]
    r3 = c2["rule_R3_cont_not_ok"]
    assert abs(r3["learned"]["normal_route"] - 0.08) <= 0.03
    assert abs(r3["learned"]["slow_route"] - 0.30) <= 0.08
    assert r3["learned"]["slow_route"] > 2 * r3["learned"]["normal_route"]
    assert c2["auc"] > 0.55


def test_report_says_simulated(module_c):
    md = to_markdown(module_c)
    assert "Simulated data: no figure here is a BAKO result" in md
    assert module_c["counts"]["data_source"] == "synthetic" and "never promoted" in module_c["blocked"]


# ---- no synthetic value can reach the publisher ---------------------------------------------------

def _imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            out.add(node.module or "")
            out |= {a.name for a in node.names}
        elif isinstance(node, ast.Import):
            out |= {a.name for a in node.names}
    return out


@pytest.mark.parametrize("module", ["service/publisher.py", "service/runner.py", "io/backend_client.py"])
def test_write_path_never_touches_synthetic_store(module):
    src = (ML / module).read_text(encoding="utf-8")
    assert not any("synth" in name for name in _imports(ML / module))
    assert "synth_db" not in src and "ml_synth" not in src


def test_synthetic_findings_are_refused_by_publisher(tmp_path):
    from ml.io.mldb import MLDB
    from ml.service.publisher import Publisher

    posted = []

    def handler(request):
        posted.append(request)
        if request.url.path == "/api/config":
            return httpx.Response(200, json={"users": [{"id": "ml-service"}]})
        return httpx.Response(201, json={"anomaly_id": 1})

    from ml.io.backend_client import BackendClient

    cfg = config.load(ml_db=str(tmp_path / "ml.db"))
    cfg.data["publish"] = True
    pub = Publisher(cfg, MLDB(tmp_path / "ml.db"), BackendClient("http://stub", transport=httpx.MockTransport(handler)),
                    state=None, promoted=lambda m: True)
    for kind, module in (("ml_rework_risk", "ML-C2"), ("ml_remaining_time", "ML-C1"),
                         ("ml_can_link_termination", "ML-A1"), ("ml_battery_cell_outlier", "ML-B1")):
        f = Finding(module=module, kind=kind, session_id=1, chassis_id="SYN", window_start="t", window_end="t",
                    score=0.9, label="x", severity="anomaly", decided_by="model", data_source="synthetic")
        assert pub.decide(f) in ("not_real", "advisory")
    assert [r for r in posted if r.url.path == "/api/events"] == []


# ---- narrator -------------------------------------------------------------------------------------

F = Finding(module="ML-B1", kind="ml_battery_cell_outlier", session_id=1, chassis_id="BK26-0146",
            window_start="2026-11-23T09:41:07+00:00", window_end="t", score=-4.1, label="7", severity="anomaly",
            decided_by="rule", extra={"dev_mv": -38.0, "robust_z": -4.1},
            shap_top=[("dev_mv", -38.0, 1.2), ("drift_slope_mv_s", -0.4, 0.3)])
TEMPLATE = render(F)


def ollama(text=None, fail=False):
    def handler(request):
        if fail:
            raise httpx.ConnectError("no ollama", request=request)
        body = json.loads(request.content)
        assert body["stream"] is False and "raw" not in body
        return httpx.Response(200, json={"response": text})
    return httpx.MockTransport(handler)


def cfg_llm(provider="ollama"):
    c = config.load()
    c.data["llm"] = {"provider": provider, "model": "llama3.2:3b"}
    return c


def test_default_provider_uses_template():
    assert reword(F, TEMPLATE, "en", config.load()) == (TEMPLATE, "template", None)


def test_faithful_rewording_is_used():
    text = "Cell 7 reads 38 mV below the pack median, 4.1 robust deviations."
    assert reword(F, TEMPLATE, "en", cfg_llm(), transport=ollama(text)) == (text, "llm", True)


@pytest.mark.parametrize("bad,why", [
    ("Cell 7 is 45 mV below the median.", "numbers"),
    ("Cell 7 is 38 mV low, probably a loose connector.", "cause"),
    ("Cell 7 is 38 mV low; the temperature spread is high.", "feature"),
    ("", "empty")])
def test_unfaithful_rewording_falls_back(bad, why):
    ok, reason = faithful(F, TEMPLATE, bad, "en")
    assert not ok and why in reason
    assert reword(F, TEMPLATE, "en", cfg_llm(), transport=ollama(bad)) == (TEMPLATE, "template", False)


def test_unreachable_llm_falls_back():
    assert reword(F, TEMPLATE, "en", cfg_llm(), transport=ollama(fail=True)) == (TEMPLATE, "template", None)


def test_external_provider_refused_without_permission():
    assert reword(F, TEMPLATE, "en", cfg_llm("external")) == (TEMPLATE, "template", None)


def test_prompt_holds_no_raw_data():
    p = build_prompt(F, TEMPLATE, "en")
    assert TEMPLATE in p and "deviation from median = -38.0" in p
    assert "BK26-0146" not in p and "session" not in p.lower()
