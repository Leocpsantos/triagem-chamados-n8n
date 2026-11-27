import csv
import json
from pathlib import Path

from scripts.enviar_amostras import send_all, write_csv

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted((ROOT / "workflows").glob("*.json"))


class FakeResponse:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_send_all_merges_input_and_classification():
    def post(url, json, timeout):
        return FakeResponse(200, {"tipo": "manutencao", "urgencia": "alta", "setor": "Financeiro",
                                  "plaqueta": "000123", "resumo": "Notebook não liga"})
    rows = send_all("http://x", [{"nome": "Ana", "setor": "financeiro", "descricao": "notebook não liga"}], post=post)
    assert rows[0]["nome"] == "Ana"
    assert rows[0]["tipo"] == "manutencao"
    assert rows[0]["erro"] == ""


def test_send_all_records_failures_without_crashing():
    def post(url, json, timeout):
        return FakeResponse(500, {})
    rows = send_all("http://x", [{"nome": "Ana", "setor": "RH", "descricao": "x"}], post=post)
    assert rows[0]["erro"] == "HTTP 500"
    assert rows[0]["tipo"] == ""


def test_write_csv_keeps_accents_for_excel(tmp_path):
    path = tmp_path / "r.csv"
    write_csv([{"nome": "Lucélia", "tipo": "manutencao"}], path)
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM so Excel shows accents
    with path.open(encoding="utf-8-sig", newline="") as f:
        assert next(csv.DictReader(f))["nome"] == "Lucélia"


def test_samples_are_valid():
    items = json.loads((ROOT / "samples" / "chamados.json").read_text(encoding="utf-8"))
    assert len(items) == 15
    assert all({"nome", "setor", "descricao"} <= set(i) for i in items)


def test_workflows_have_no_secrets_and_expected_webhook():
    assert len(WORKFLOWS) == 3
    for wf in WORKFLOWS:
        text = wf.read_text(encoding="utf-8")
        data = json.loads(text)
        assert "AIza" not in text and "apiKey" not in text
        assert all("credentials" not in n for n in data["nodes"])
    triage = json.loads((ROOT / "workflows" / "01-triagem-chamados.json").read_text(encoding="utf-8"))
    hooks = [n for n in triage["nodes"] if n["type"] == "n8n-nodes-base.webhook"]
    assert hooks[0]["parameters"]["path"] == "triagem"
