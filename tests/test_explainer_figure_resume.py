import json
import subprocess
import sys
from pathlib import Path

import verified_daily
from tools import agent_explainers


PID = "2604.20615v3"
OPTIONAL_PID = "2601.00001v1"
SOURCE = '<html><head><style></style></head><body><section id="limits">Limits</section></body></html>'


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def test_daily_and_agent_resume_figures_without_model_and_preserve_page_on_failure(tmp_path, monkeypatch):
    agent = agent_explainers
    figures = tmp_path / "data" / "figures"
    pages = tmp_path / "explainers"
    pages.mkdir()
    preview = figures / "previews" / f"{PID}_1.jpg"
    preview.parent.mkdir(parents=True)
    preview.write_bytes(b"fixture")
    write_json(figures / f"{PID}_analysis.json", {"0": {"relevant": True, "caption": "123456789012"}})
    papers = tmp_path / "papers.json"
    write_json(papers, {"database": [
        {"arxiv_id": PID, "relevance": "passed"},
        {"arxiv_id": OPTIONAL_PID, "relevance": "passed"},
    ]})
    manifest = tmp_path / "manifest.json"
    write_json(manifest, {"entries": {PID: {"generator": "agent"}}, "failures": {}})
    page = pages / f"{PID}.html"
    page.write_text(SOURCE, encoding="utf-8")
    (pages / f"{OPTIONAL_PID}.html").write_text(SOURCE, encoding="utf-8")
    draft = tmp_path / f"{PID}.src.html"
    draft.write_text(SOURCE, encoding="utf-8")

    monkeypatch.setattr(agent.B, "PAPERS", papers)
    monkeypatch.setattr(agent.B, "MANIFEST", manifest)
    monkeypatch.setattr(agent.B, "EXPLAINERS", pages)
    monkeypatch.setattr(agent.B, "load_translations_with_audit", lambda: ({}, []))
    monkeypatch.setattr(agent.B, "persist_cleared_translations", lambda _: None)
    monkeypatch.setattr(agent.B, "result_index", lambda: {})
    monkeypatch.setattr(agent, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(agent, "LOCK_PATH", tmp_path / ".agent.lock")
    monkeypatch.setattr(agent.F, "FIGURES", figures)
    monkeypatch.setattr(agent.F, "EXPLAINERS", pages)
    monkeypatch.setattr(agent.F, "source_path", lambda _: draft)
    monkeypatch.setattr(sys, "argv", ["agent_explainers", "--missing", "--limit", "1"])

    def unexpected_model():
        raise AssertionError("Figure-only recovery must not initialize the model")

    monkeypatch.setattr(agent, "_prepare_agent_runtime", unexpected_model)
    monkeypatch.setattr(agent.F.subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess(a, 1))
    assert verified_daily.missing_explainer_ids(tmp_path) == [PID]
    assert agent.main() == 1
    assert page.read_text(encoding="utf-8") == SOURCE
    assert draft.read_text(encoding="utf-8") == SOURCE
    assert verified_daily.missing_explainer_ids(tmp_path) == [PID]
    assert PID in json.loads(manifest.read_text(encoding="utf-8"))["failures"]

    def successful_render(args, **kwargs):
        draft_path, output_path = args[2], args[4]
        output = draft.read_text(encoding="utf-8")
        assert str(draft) == draft_path
        Path(output_path).write_text(output, encoding="utf-8")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(agent.F.subprocess, "run", successful_render)
    assert agent.main() == 0
    assert f"https://arxiv.org/abs/{PID}" in page.read_text(encoding="utf-8")
    assert verified_daily.missing_explainer_ids(tmp_path) == []
    assert PID not in json.loads(manifest.read_text(encoding="utf-8"))["failures"]

    # Output was lost after the draft had already received its figure block.
    page.write_text(SOURCE, encoding="utf-8")
    assert agent.main() == 0
    assert page.read_text(encoding="utf-8").count('id="figures"') == 1
