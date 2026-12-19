"""Imports that have to work on Python 3.11 through 3.14, without ngspice."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from testgen.api import create_app
from testgen.llm import llm_settings, make_llm_client
from testgen.pdfdoc import write_text_pdf


def test_health_endpoint():
    client = TestClient(create_app())
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_llm_client_uses_the_environment(monkeypatch):
    monkeypatch.setenv("LLM_BASE_URL", "http://127.0.0.1:8000/v1")
    monkeypatch.setenv("LLM_API_KEY", "factory-key")
    monkeypatch.setenv("LLM_MODEL", "local-model")
    settings = llm_settings()
    assert settings["base_url"] == "http://127.0.0.1:8000/v1"
    assert settings["model"] == "local-model"
    client = make_llm_client()
    assert str(client.base_url).rstrip("/") == "http://127.0.0.1:8000/v1"


def test_pdf_helper_writes_a_file(tmp_path: Path):
    destination = tmp_path / "note.pdf"
    write_text_pdf(destination, "Reference board", ["NET_5V_RAIL is 4.85 to 5.15 V."])
    payload = destination.read_bytes()
    assert payload.startswith(b"%PDF")


def test_pyspice_package_imports_without_loading_ngspice():
    import PySpice

    assert PySpice.__file__
