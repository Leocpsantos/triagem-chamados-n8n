"""Sends the sample requests in samples/chamados.json to the n8n triage webhook
and saves what the AI decided to samples/results.csv.

Usage (n8n running, workflow 01 active):
    python scripts/enviar_amostras.py
    python scripts/enviar_amostras.py --url http://localhost:5678/webhook-test/triagem
"""
import argparse
import csv
import json
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_URL = "http://localhost:5678/webhook/triagem"
RESULT_FIELDS = ["tipo", "urgencia", "setor", "plaqueta", "resumo"]


def send_all(url: str, items: list[dict], post=requests.post, pause: float = 0.0) -> list[dict]:
    rows = []
    for item in items:
        row = {"nome": item.get("nome", ""), "setor_informado": item.get("setor", ""),
               "plaqueta_informada": item.get("plaqueta", ""), "descricao": item.get("descricao", "")}
        try:
            resp = post(url, json=item, timeout=60)
            resp.raise_for_status()
            result = resp.json()
            row.update({k: result.get(k) or "" for k in RESULT_FIELDS})
            row["erro"] = ""
        except Exception as exc:  # one bad request must not stop the batch
            row.update({k: "" for k in RESULT_FIELDS})
            row["erro"] = str(exc)
        rows.append(row)
        if pause:
            time.sleep(pause)  # stay under the Gemini free-tier rate limit
    return rows


def write_csv(rows: list[dict], path: Path) -> None:
    path = Path(path)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default=DEFAULT_URL)
    parser.add_argument("--pause", type=float, default=7.0, help="seconds between requests")
    args = parser.parse_args()

    items = json.loads((ROOT / "samples" / "chamados.json").read_text(encoding="utf-8"))
    rows = send_all(args.url, items, pause=args.pause)
    write_csv(rows, ROOT / "samples" / "results.csv")
    ok = sum(1 for r in rows if not r["erro"])
    print(f"{ok}/{len(rows)} classified -> samples/results.csv")


if __name__ == "__main__":
    main()
