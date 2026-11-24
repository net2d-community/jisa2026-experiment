"""Teste offline do caminho Anthropic do rejudge.py (sem chave de API e sem rede).

Troca o transporte HTTP do SDK por um servidor simulado (httpx.MockTransport) e exercita:
  - run --backend anthropic (chamada direta): parâmetros enviados, leitura do voto, recusa, max_tokens, HTTP 400;
  - batch-submit + batch-collect: corpo do lote, índice, coleta com sucesso/recusa/erro/expirado e
    coleta repetida sem duplicar.

Uso: experiments/.venv/bin/python experiments/tests/test_anthropic_offline.py
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path

import httpx2 as httpx

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import rejudge  # noqa: E402

MODEL = "claude-opus-5-5"
GOOD = {"judge_role": "x", "verdict": "correct", "evidence_map": []}
BAD = {"judge_role": "x", "verdict": "incorrect", "incorrect_types": ["omission"],
       "findings": [{"type": "omission", "dsm_path": "interface.untagged_vlan.name", "details": "no name"}]}
sent = []  # corpos recebidos pelo servidor simulado


def message(text, stop="end_turn", stop_details=None, thinking=1234):
    return {"id": "msg_x", "type": "message", "role": "assistant", "model": MODEL,
            "content": [{"type": "thinking", "thinking": "...", "signature": "sig"},
                        {"type": "text", "text": text}],
            "stop_reason": stop, "stop_sequence": None, "stop_details": stop_details,
            "usage": {"input_tokens": 1500, "output_tokens": 2000,
                      "output_tokens_details": {"thinking_tokens": thinking}}}


def scripted(n):
    """Resposta simulada para o n-ésimo pedido: cobre os casos que a análise precisa distinguir."""
    k = n % 6
    if k == 0:
        return ("ok", message(json.dumps(GOOD)))
    if k == 1:
        return ("ok", message("```json\n" + json.dumps(BAD) + "\n```"))  # cerca de código
    if k == 2:
        return ("ok", message("", stop="refusal",
                              stop_details={"type": "refusal", "category": "cyber", "explanation": None}))
    if k == 3:
        return ("ok", message('{"verdict": "correct"', stop="max_tokens"))
    if k == 4:
        return ("ok", message(json.dumps({"judge_role": "x", "verdict": "incorrect"})))  # sem tipos
    return ("err", None)


BATCH = {"id": "msgbatch_test", "type": "message_batch", "processing_status": "ended",
         "request_counts": {"processing": 0, "succeeded": 0, "errored": 0, "canceled": 0, "expired": 0},
         "created_at": "2026-11-23T00:00:00Z", "ended_at": "2026-11-23T01:00:00Z",
         "expires_at": "2026-11-24T00:00:00Z", "archived_at": None, "cancel_initiated_at": None,
         "results_url": "https://api.anthropic.com/v1/messages/batches/msgbatch_test/results"}


def handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.method == "POST" and path == "/v1/messages":
        body = json.loads(request.content)
        sent.append(body)
        kind, msg = scripted(len(sent) - 1)
        if kind == "err":
            return httpx.Response(400, json={"type": "error", "error": {"type": "invalid_request_error",
                                                                       "message": "simulado"}})
        return httpx.Response(200, json=msg)
    if request.method == "POST" and path == "/v1/messages/batches":
        body = json.loads(request.content)
        sent.append(body)
        handler.batch_reqs = body["requests"]
        return httpx.Response(200, json=dict(BATCH, processing_status="in_progress"))
    if request.method == "GET" and path == "/v1/messages/batches/msgbatch_test":
        return httpx.Response(200, json=BATCH)
    if request.method == "GET" and path.endswith("/results"):
        lines = []
        for n, r in enumerate(handler.batch_reqs):
            kind, msg = scripted(n)
            if n % 6 == 5:
                res = {"type": "errored", "error": {"type": "error", "error": {"type": "overloaded_error",
                                                                              "message": "simulado"}}}
            elif n % 7 == 6:
                res = {"type": "expired"}
            else:
                res = {"type": "succeeded", "message": msg}
            lines.append(json.dumps({"custom_id": r["custom_id"], "result": res}))
        return httpx.Response(200, content="\n".join(lines).encode(),
                              headers={"content-type": "application/binary"})
    return httpx.Response(404, json={"type": "error", "error": {"type": "not_found_error", "message": path}})


def fake_client(**kw):
    import anthropic
    kw.pop("max_retries", None)
    return anthropic.Anthropic(api_key="sk-test", max_retries=0,
                               http_client=httpx.Client(transport=httpx.MockTransport(handler)))


def check(cond, msg):
    print(("OK   " if cond else "FALHA ") + msg)
    if not cond:
        check.fail += 1


check.fail = 0


def main():
    rejudge.anthropic_client = fake_client
    tmp = Path(tempfile.mkdtemp())
    rejudge.OUT = tmp
    base = dict(model=MODEL, set="cloud_distinct", variant="C", effort="high", limit=6, base_url=None)

    # --- chamada direta
    rejudge.run(argparse.Namespace(backend="anthropic", slots=1, **base))
    recs = [json.loads(x) for x in open(tmp / "cloud_distinct__claude-opus-5-5_high__C.jsonl")]
    body = sent[0]
    check(set(body) == {"model", "max_tokens", "system", "messages", "output_config"},
          f"parâmetros enviados: {sorted(body)}")
    check("temperature" not in body and "thinking" not in body and "fallbacks" not in body,
          "sem temperature, thinking explícito ou fallbacks")
    check(body["output_config"] == {"effort": "high"} and body["system"] == rejudge.SYSTEM, "effort e sistema")
    check("PLATFORM REFERENCE" in body["messages"][0]["content"], "variante C no prompt")
    got = [(r["verdict"], r.get("error")) for r in recs]
    exp = [("correct", None), ("incorrect", None), (None, "refusal"), (None, "max_tokens"),
           (None, "contract_missing_types"), (None, "http_400")]
    check(got == exp, f"vereditos e erros: {got}")
    check(recs[0]["thinking_tokens"] == 1234 and recs[0]["prompt_tokens"] == 1500, "tokens registrados")
    check(recs[2].get("detail") == "cyber", "categoria da recusa registrada")
    check(all(r["seed"] is None for r in recs), "sem seed no backend Anthropic")
    n0 = len(recs)
    rejudge.run(argparse.Namespace(backend="anthropic", slots=1, **base))
    check(sum(1 for _ in open(tmp / "cloud_distinct__claude-opus-5-5_high__C.jsonl")) == n0,
          "execução repetida retoma sem refazer chamadas")

    # --- lote
    sent.clear()
    bargs = dict(base, variant="A", limit=14)
    rejudge.batch_submit(argparse.Namespace(slots=1, dry_run=False, backend="anthropic", **bargs))
    reqs = sent[0]["requests"]
    check(len(reqs) == 14 and all(set(r["params"]) == set(body) for r in reqs), "lote: 14 pedidos, mesmos campos")
    check(len({r["custom_id"] for r in reqs}) == 14, "custom_id únicos")
    info = json.loads((tmp / "batch_msgbatch_test.json").read_text())
    check(info["prompt_sha16"] == "2d43801c64c3c9ee", f"hash do prompt A: {info['prompt_sha16']}")
    rejudge.batch_collect(argparse.Namespace(batch_id="msgbatch_test"))
    out = tmp / "cloud_distinct__claude-opus-5-5_high__A.jsonl"
    recs = [json.loads(x) for x in open(out)]
    check(len(recs) == 14 and len({r["item_id"] for r in recs}) == 14, "coleta: 14 registros, um por CLI")
    errs = sorted({r.get("error") for r in recs if r.get("error")})
    check(errs == ["batch_errored", "batch_expired", "contract_missing_types", "max_tokens", "refusal"],
          f"tipos de erro na coleta: {errs}")
    check(any("overloaded" in (r.get("detail") or "") for r in recs), "detalhe do erro do lote registrado")
    check(sum(r["verdict"] == "correct" for r in recs) >= 2 and sum(r["verdict"] == "incorrect" for r in recs) >= 2,
          "votos válidos lidos (inclusive com cerca de código)")
    rejudge.batch_collect(argparse.Namespace(batch_id="msgbatch_test"))
    check(sum(1 for _ in open(out)) == 14, "coleta repetida não duplica")

    print(f"\n{'TUDO OK' if not check.fail else f'{check.fail} FALHA(S)'}  (arquivos em {tmp})")
    sys.exit(1 if check.fail else 0)


if __name__ == "__main__":
    main()
