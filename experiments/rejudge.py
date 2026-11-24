#!/usr/bin/env python3
"""Rejulgamento de CLIs já armazenadas por juízes LLM (ablação do prompt do juiz e rejulgamento da nuvem).

Não depende do dsm2cli instalado: reproduz o que o juiz do dsm2cli faz na campanha on-premises v2 (cópia local
do código, mesmo prompt 2d43801c):
  - prompt de sistema "You are DSM2CLI-JUDGE." e prompt do usuário = template com {{JUDGE_ROLE}}, {{DEVICE_SPEC}}
    (DeviceSpec.model_dump), {{DSM_JSON}} (json.dumps indent=2, sort_keys) e {{CLI_LINES_NUMBERED}} ("i: linha");
  - Ollama: POST /api/chat com stream=false, format="json", options {temperature, seed, num_ctx, num_predict} e
    sem "think" (padrão do modelo); uma tentativa, timeout de 300 s;
  - leitura do JSON como o dsm2cli (objeto direto ou primeiro {...} balanceado) e validação pelo schema Vote do
    dsm2cli (experiments/vendor/dsm2cli_schemas.py); veredito "incorrect" sem incorrect_types é falha do juiz.
Uma chamada que falha (HTTP, raciocínio sem conteúdo, JSON inválido, schema) é registrada com o tipo do erro e
NÃO vira voto desfavorável: a análise aplica a regra de falha de juiz do artigo.

Subcomandos:
  build-sets   monta os conjuntos de entrada (experiments/sets/):
                 cloud_distinct.jsonl  as 179 CLIs distintas da nuvem, com rótulos do verificador e da execução
                                       e o número de execuções de cada uma (peso)
                 validation_<modelo>.jsonl  execuções on-premises já julgadas pelo modelo, com os votos e os
                                       tokens de prompt registrados, para validar a montagem da chamada
  check        mostra a versão do Ollama e o digest do modelo (comparar com a Tabela 2 do artigo)
  run          julga um conjunto com um modelo e uma variante do prompt; grava JSONL e retoma de onde parou
  batch-submit / batch-collect   o mesmo pela Message Batches API da Anthropic (metade do preço)

Exemplos:
  python experiments/rejudge.py build-sets
  python experiments/rejudge.py check --model gpt-oss:20b
  python experiments/rejudge.py run --backend ollama --model gpt-oss:20b --set validation_gpt-oss --variant A
  python experiments/rejudge.py run --backend ollama --model qwen3:14b --set cloud_distinct --variant B
  python experiments/rejudge.py run --backend anthropic --model claude-opus-5-5 --set cloud_distinct --variant C \
      --slots 1 --effort high
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import sys
import time
import zlib
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE / "vendor"))

SETS = HERE / "sets"
OUT = HERE / "results"
PROMPTS = HERE / "prompts"
SYSTEM = "You are DSM2CLI-JUDGE."
VARIANTS = {"A": "judge_A_original.txt", "B": "judge_B_instruction.txt", "C": "judge_C_reference.txt",
            "W": "judge_W_cloud.txt"}  # W: prompt do juiz da campanha em nuvem (dsm2cli@1d57a5e, 28c1004e)
LOCAL_OPTIONS = {"temperature": 0.0, "num_ctx": 16384, "num_predict": 12288}  # iguais aos da campanha
TIMEOUT_S = 300
ANTHROPIC_MAX_TOKENS = 16000
# preço do Opus 5.5 (US$ por milhão de tokens: entrada, saída); o Batch API cobra a metade
OPUS_PRICE = (4.0, 20.0)
MODEL_SHORT = {"gpt-oss:20b": "gpt-oss", "qwen3:14b": "qwen3", "deepseek-r1:14b": "deepseek-r1",
               "gemma4:e4b": "gemma4", "ministral-3:14b": "ministral3", "cogito:14b": "cogito"}


# ----------------------------------------------------------------------------- montagem do prompt (dsm2cli)
def json_pretty(obj) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False)


def render(template: str, role: str, device: dict, dsm: dict, cli: list[str]) -> str:
    from dsm2cli_schemas import DeviceSpec
    numbered = "\n".join(f"{i}: {line}" for i, line in enumerate(cli, start=1))
    out = template.replace("{{JUDGE_ROLE}}", role)
    out = out.replace("{{DEVICE_SPEC}}", json_pretty(DeviceSpec.model_validate(device).model_dump()))
    out = out.replace("{{DSM_JSON}}", json_pretty(dsm))
    return out.replace("{{CLI_LINES_NUMBERED}}", numbered)


def first_json_object(text: str):
    start = text.find("{")
    if start == -1:
        return None
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def parse_vote(content: str, role: str):
    """devolve (veredito, tipos, erro); erro != None quando o dsm2cli registraria falha do juiz."""
    from pydantic import ValidationError
    from dsm2cli_schemas import Vote
    text = (content or "").strip()
    data = None
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        cand = first_json_object(text)
        if cand:
            try:
                data = json.loads(cand)
            except json.JSONDecodeError:
                data = None
    if not isinstance(data, dict):
        return None, None, "json_invalid"
    data["judge_role"] = role
    try:
        vote = Vote.model_validate(data)
    except ValidationError:
        return None, None, "schema_invalid"
    if vote.verdict == "incorrect" and not vote.incorrect_types:
        return None, None, "contract_missing_types"
    return vote.verdict, list(vote.incorrect_types or []), None


def seed_for(model: str, variant: str, item_id: str, slot: int) -> int:
    return zlib.crc32(f"2026|{model}|{variant}|{item_id}|{slot}".encode()) & 0x7FFFFFFF


# ----------------------------------------------------------------------------- conjuntos de entrada
def build_sets(args):
    SETS.mkdir(exist_ok=True)
    scen = {p.stem: json.loads(p.read_text()) for p in (ROOT / "analyzer" / "scenarios").glob("*.json")}
    vc = {(r["scenario"], r["cli_sha256"]): r for r in csv.DictReader(open(ROOT / "data/derived/verifier_clis.csv"))}
    lab = {}
    lab_csv = ROOT / "results" / "lab_execution.csv"
    if lab_csv.exists():
        lab = {(r["scenario"], r["cli_sha256"]): r for r in csv.DictReader(open(lab_csv))}
    runs = list(csv.DictReader(open(ROOT / "results" / "analyzer_runs.csv")))
    groups = defaultdict(list)
    for r in runs:
        if r["campaign"] == "cloud" and r["cli_sha256"]:
            groups[(r["scenario"], r["cli_sha256"])].append(r)
    n = 0
    with open(SETS / "cloud_distinct.jsonl", "w", encoding="utf-8") as fh:
        for (sc, sha), rs in sorted(groups.items()):
            v = vc[(sc, sha)]
            rec, len_ = v["correct_recomendada"] == "1", v["correct_lenient"] == "1"
            if rec:
                kind = "correct"
            elif len_:
                vendor = sc.split("_")[0]
                kind = "platform_feature" if vendor == "cisco" else (
                    "platform_vrp_ipv6" if "pré-requisito" in v["findings_recomendada"] else "platform_vrp_name")
            else:
                kind = "content"
            ex = lab.get((sc, sha))
            item = dict(id=f"{sc}_{sha[:12]}", scenario=sc, cli_sha256=sha, cli=json.loads(v["cli_json"]),
                        device=scen[sc]["device"], dsm=scen[sc]["dsm"], weight=len(rs),
                        translators=sorted({r["translator"] for r in rs}),
                        verifier_recomendada=int(rec), verifier_lenient=int(len_),
                        verifier_strict=int(v["correct_strict"] == "1"), error_kind=kind,
                        exec_ok=(int(ex["exec_ok"]) if ex else None),
                        cloud_jury=[r["panel_verdict"] for r in rs])
            fh.write(json.dumps(item, ensure_ascii=False) + "\n")
            n += 1
    print(f"cloud_distinct.jsonl: {n} CLIs distintas")

    # validação: execuções on-premises cruzadas já julgadas pelos modelos pedidos
    ext = ROOT / "data" / "extracted" / "onprem-v2"
    bdir = {d.name.rsplit("__", 1)[-1]: d for d in ext.iterdir() if d.is_dir()}
    for model in args.validation_models:
        short = MODEL_SHORT[model]
        cand = [r for r in runs if r["campaign"] == "onprem" and r["is_self"] == "0" and r["judge"] == short
                and r["cli_sha256"]]
        # estratos: veredito do painel; inclui as execuções com votos divergentes entre os slots
        split = [r for r in cand if len({r["j1_verdict"], r["j2_verdict"], r["j3_verdict"]}) > 1]
        rest = [r for r in cand if r not in split]
        rest.sort(key=lambda r: hashlib.sha256(r["run_name"].encode()).hexdigest())
        ok = [r for r in rest if r["panel_verdict"] == "correct"][: args.validation_n // 2]
        bad = [r for r in rest if r["panel_verdict"] == "incorrect"][: args.validation_n // 2]
        chosen = ok + bad + split[: args.validation_split]
        with open(SETS / f"validation_{short}.jsonl", "w", encoding="utf-8") as fh:
            for r in chosen:
                rd = bdir[r["batch_id"]] / "raw" / r["run_name"].lower().replace("__", "_")  # nome do diretório no zip
                resp = json.loads((rd / "response.json").read_text())
                slots = []
                for v in sorted(resp["votes"], key=lambda x: x["judge_role"]):
                    role = v["judge_role"]
                    prov = next(m for m in resp["provenance"]["models"] if m["where"] == f"judge:{role}")
                    jspec = next(j for j in resp["input"]["judges"] if j["role"] == role)
                    og = prov.get("observed_generation") or {}
                    slots.append(dict(role=role, seed=jspec["params"]["seed"], verdict=v["verdict"],
                                      error=bool(v.get("error")), prompt_tokens=og.get("prompt_tokens"),
                                      completion_tokens=og.get("completion_tokens"),
                                      done_reason=og.get("done_reason")))
                item = dict(id=r["run_name"], scenario=r["scenario"], cli_sha256=r["cli_sha256"],
                            cli=resp["translation"]["cli"], device=resp["input"]["device"],
                            dsm=resp["input"]["dsm"], logged_slots=slots, logged_panel=r["panel_verdict"],
                            verifier_recomendada=int(r["analyzer_recomendada"] == "correct"))
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
        print(f"validation_{short}.jsonl: {len(chosen)} execuções ({len(ok)} aprovadas, {len(bad)} reprovadas, "
              f"{min(len(split), args.validation_split)} com votos divergentes)")


def build_onprem_sample(args):
    """Amostra de CLIs distintas da campanha local (lotes cruzados) para o teste do deepseek-r1 sem prompt de sistema:
    metade com erro de conteúdo (reprovadas também pela lenient) e metade corretas (recomendada), em ordem
    determinística (hash) e intercalando os cenários. Guarda o veredito registrado do deepseek-r1 como juiz."""
    scen = {p.stem: json.loads(p.read_text()) for p in (ROOT / "analyzer" / "scenarios").glob("*.json")}
    vc = {(r["scenario"], r["cli_sha256"]): r for r in csv.DictReader(open(ROOT / "data/derived/verifier_clis.csv"))}
    runs = [r for r in csv.DictReader(open(ROOT / "results" / "analyzer_runs.csv"))
            if r["campaign"] == "onprem" and r["is_self"] == "0" and r["cli_sha256"]]
    groups = defaultdict(list)
    for r in runs:
        groups[(r["scenario"], r["cli_sha256"])].append(r)
    strata = {"content": [], "correct": []}
    for (sc, sha), rs in groups.items():
        v = vc[(sc, sha)]
        if v["correct_recomendada"] == "1":
            strata["correct"].append((sc, sha, rs))
        elif v["correct_lenient"] == "0":
            strata["content"].append((sc, sha, rs))
    out = []
    for kind, lst in strata.items():
        by_sc = defaultdict(list)
        for x in sorted(lst, key=lambda x: hashlib.sha256(x[1].encode()).hexdigest()):
            by_sc[x[0]].append(x)
        chosen, k = [], 0
        while len(chosen) < args.n // 2 and any(by_sc.values()):  # um por cenário a cada volta
            for sc in sorted(by_sc):
                if by_sc[sc] and len(chosen) < args.n // 2:
                    chosen.append(by_sc[sc].pop(0))
            k += 1
        for sc, sha, rs in chosen:
            v = vc[(sc, sha)]
            ds = [r["panel_verdict"] for r in rs if r["judge"] == "deepseek-r1"]
            out.append(dict(id=f"{sc}_{sha[:12]}", scenario=sc, cli_sha256=sha, cli=json.loads(v["cli_json"]),
                            device=scen[sc]["device"], dsm=scen[sc]["dsm"], weight=1,
                            translators=sorted({r["translator"] for r in rs}),
                            verifier_recomendada=int(v["correct_recomendada"] == "1"),
                            verifier_lenient=int(v["correct_lenient"] == "1"),
                            verifier_strict=int(v["correct_strict"] == "1"), error_kind=kind, exec_ok=None,
                            logged_deepseek=ds))
    with open(SETS / "onprem_sample.jsonl", "w", encoding="utf-8") as fh:
        for it in out:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    print(f"onprem_sample.jsonl: {len(out)} CLIs ({sum(i['error_kind'] == 'content' for i in out)} com erro de "
          f"conteúdo); disponíveis: {len(strata['content'])} com erro, {len(strata['correct'])} corretas")


def build_uc2_sample(args):
    """Amostra de CLIs distintas da campanha local (lotes cruzados) para o teste do prompt calibrado da nuvem (W):
    todas as corretas de UC2 (recomendada), N com erro de UC2 e controles dos outros casos de uso (metade corretas,
    metade com erro), em ordem determinística (hash), intercalando os cenários. Guarda os vereditos registrados."""
    scen = {p.stem: json.loads(p.read_text()) for p in (ROOT / "analyzer" / "scenarios").glob("*.json")}
    vc = {(r["scenario"], r["cli_sha256"]): r for r in csv.DictReader(open(ROOT / "data/derived/verifier_clis.csv"))}
    runs = [r for r in csv.DictReader(open(ROOT / "results" / "analyzer_runs.csv"))
            if r["campaign"] == "onprem" and r["is_self"] == "0" and r["cli_sha256"]]
    groups = defaultdict(list)
    for r in runs:
        groups[(r["scenario"], r["cli_sha256"])].append(r)

    def pick(pred, n):
        by_sc = defaultdict(list)
        for k in sorted((k for k in groups if pred(k)), key=lambda k: hashlib.sha256(k[1].encode()).hexdigest()):
            by_sc[k[0]].append(k)
        chosen = []
        while len(chosen) < n and any(by_sc.values()):
            for sc in sorted(by_sc):
                if by_sc[sc] and len(chosen) < n:
                    chosen.append(by_sc[sc].pop(0))
        return chosen

    def ok(k):
        return vc[k]["correct_recomendada"] == "1"

    def uc2(k):
        return k[0].endswith("_uc2")

    strata = [("uc2_correct", pick(lambda k: uc2(k) and ok(k), 10 ** 6)),
              ("uc2_incorrect", pick(lambda k: uc2(k) and not ok(k), args.n_uc2_incorrect)),
              ("other_correct", pick(lambda k: not uc2(k) and ok(k), args.n_other // 2)),
              ("other_incorrect", pick(lambda k: not uc2(k) and not ok(k), args.n_other // 2))]
    n = 0
    with open(SETS / "onprem_uc2.jsonl", "w", encoding="utf-8") as fh:
        for kind, keys in strata:
            for sc, sha in keys:
                v, rs = vc[(sc, sha)], groups[(sc, sha)]
                item = dict(id=f"{sc}_{sha[:12]}", scenario=sc, cli_sha256=sha, cli=json.loads(v["cli_json"]),
                            device=scen[sc]["device"], dsm=scen[sc]["dsm"], weight=1, stratum=kind,
                            translators=sorted({r["translator"] for r in rs}),
                            verifier_recomendada=int(v["correct_recomendada"] == "1"),
                            verifier_lenient=int(v["correct_lenient"] == "1"),
                            verifier_strict=int(v["correct_strict"] == "1"), exec_ok=None,
                            logged_panels={j: [r["panel_verdict"] for r in rs if r["judge"] == j]
                                           for j in ("gpt-oss", "qwen3")})
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")
                n += 1
            print(f"  {kind}: {len(keys)}")
    print(f"onprem_uc2.jsonl: {n} CLIs")


def load_set(name: str) -> list[dict]:
    path = SETS / f"{name}.jsonl"
    return [json.loads(line) for line in open(path, encoding="utf-8")]


# ----------------------------------------------------------------------------- Ollama
def ollama_base(args) -> str:
    return (args.base_url or os.environ.get("OLLAMA_BASE_URL") or "http://localhost:11434").rstrip("/")


def ollama_info(base: str, model: str) -> dict:
    import httpx
    ver = httpx.get(f"{base}/api/version", timeout=10).json().get("version")
    tags = httpx.get(f"{base}/api/tags", timeout=10).json().get("models", [])
    m = next((t for t in tags if t["name"] == model or t["model"] == model), None)
    return dict(ollama_version=ver, digest=(m or {}).get("digest"))


def ollama_call(base: str, model: str, system: str, user: str, seed: int) -> dict:
    import httpx
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": user}]
    payload = {"model": model, "messages": msgs,
               "stream": False, "format": "json", "options": dict(LOCAL_OPTIONS, seed=seed)}
    t0 = time.time()
    try:
        r = httpx.post(f"{base}/api/chat", json=payload, timeout=TIMEOUT_S)
    except httpx.HTTPError as e:
        return dict(error="transport", detail=str(e)[:300], latency_s=time.time() - t0)
    lat = time.time() - t0
    if r.status_code // 100 != 2:
        return dict(error=f"http_{r.status_code}", detail=r.text[:300], latency_s=lat)
    resp = r.json()
    msg = resp.get("message") or {}
    content = msg.get("content") or ""
    out = dict(content=content, thinking_chars=len(msg.get("thinking") or msg.get("reasoning") or ""),
               prompt_tokens=resp.get("prompt_eval_count"), completion_tokens=resp.get("eval_count"),
               done_reason=resp.get("done_reason"), latency_s=lat, total_duration_ns=resp.get("total_duration"),
               load_duration_ns=resp.get("load_duration"))
    if not content.strip() and (msg.get("thinking") or msg.get("reasoning")):
        out["error"] = "reasoning_without_content"
    return out


# ----------------------------------------------------------------------------- Anthropic
def anthropic_client(**kw):
    """Ponto único de criação do cliente (os testes offline trocam o transporte HTTP por um simulado)."""
    import anthropic
    return anthropic.Anthropic(**kw)


def anthropic_params(model: str, system: str, user: str, effort: str) -> dict:
    # Claude Opus 5.5: sem temperature (400) e com raciocínio adaptativo sempre ligado; o único controle é o effort.
    # Sem "fallbacks": numa medição, trocar de modelo após uma recusa mudaria o juiz sem aviso.
    return dict(model=model, max_tokens=ANTHROPIC_MAX_TOKENS, system=system,
                messages=[{"role": "user", "content": user}], output_config={"effort": effort})


def anthropic_record(msg) -> dict:
    text = "".join(b.text for b in msg.content if b.type == "text")
    u = msg.usage
    det = getattr(u, "output_tokens_details", None)
    out = dict(content=text, stop_reason=msg.stop_reason, prompt_tokens=u.input_tokens,
               completion_tokens=u.output_tokens, thinking_tokens=getattr(det, "thinking_tokens", None),
               model_returned=msg.model)
    if msg.stop_reason == "refusal":
        sd = getattr(msg, "stop_details", None)
        out["error"] = "refusal"
        out["detail"] = getattr(sd, "category", None) if sd else None
    elif msg.stop_reason == "max_tokens":
        out["error"] = "max_tokens"
    return out


# ----------------------------------------------------------------------------- execução
def out_path(args) -> Path:
    OUT.mkdir(exist_ok=True)
    tag = args.model.replace(":", "_").replace("/", "_")
    extra = f"_{args.effort}" if args.backend == "anthropic" else ""
    extra += "_nosys" if getattr(args, "no_system", False) else ""
    return OUT / f"{args.set}__{tag}{extra}__{args.variant}.jsonl"


def done_keys(path: Path) -> set:
    if not path.exists():
        return set()
    return {(r["item_id"], r["slot"]) for r in map(json.loads, open(path, encoding="utf-8"))}


def run(args):
    items = load_set(args.set)
    if args.limit:
        items = items[: args.limit]
    template = (PROMPTS / VARIANTS[args.variant]).read_text(encoding="utf-8")
    prompt_sha = hashlib.sha256(template.encode()).hexdigest()[:16]
    path = out_path(args)
    done = done_keys(path)
    system = "" if getattr(args, "no_system", False) else SYSTEM
    meta = dict(model=args.model, backend=args.backend, variant=args.variant, prompt_sha16=prompt_sha,
                set=args.set, host=os.uname().nodename, system_prompt=bool(system))
    if args.backend == "ollama":
        base = ollama_base(args)
        meta.update(ollama_info(base, args.model))
        print(f"Ollama {meta['ollama_version']} | {args.model} | digest {str(meta['digest'])[:12]}")
    else:
        client = anthropic_client(max_retries=4)
        meta["effort"] = args.effort
    validating = args.set.startswith("validation_")
    todo = [(it, s) for it in items for s in range(1, args.slots + 1) if (it["id"], s) not in done]
    print(f"{len(todo)} chamadas a fazer ({len(done)} já feitas) -> {path}")
    with open(path, "a", encoding="utf-8") as fh:
        for k, (it, slot) in enumerate(todo, start=1):
            if validating:  # mesmo papel e semente registrados na campanha
                ls = it["logged_slots"][slot - 1]
                role, seed = ls["role"], ls["seed"]
            else:
                role = f"judge_{args.backend}_{slot}"
                seed = seed_for(args.model, args.variant, it["id"], slot)
            user = render(template, role, it["device"], it["dsm"], it["cli"])
            if args.backend == "ollama":
                res = ollama_call(base, args.model, system, user, seed)
            else:
                import anthropic
                t0 = time.time()
                try:
                    msg = client.messages.create(**anthropic_params(args.model, system or SYSTEM, user, args.effort))
                    res = anthropic_record(msg)
                except anthropic.BadRequestError as e:
                    res = dict(error="http_400", detail=str(e)[:300])
                except anthropic.APIStatusError as e:
                    res = dict(error=f"http_{e.status_code}", detail=str(e)[:300])
                except anthropic.APIConnectionError as e:
                    res = dict(error="transport", detail=str(e)[:300])
                res["latency_s"] = time.time() - t0
            verdict, types = None, None
            if "error" not in res:
                verdict, types, perr = parse_vote(res.get("content", ""), role)
                if perr:
                    res["error"] = perr
            rec = dict(meta, item_id=it["id"], slot=slot, role=role, seed=(seed if args.backend == "ollama" else None),
                       verdict=verdict, incorrect_types=types, ts=dt.datetime.now(dt.timezone.utc).isoformat(),
                       **{k2: v for k2, v in res.items() if k2 != "content"}, content=res.get("content"))
            if validating:
                ls = it["logged_slots"][slot - 1]
                rec["logged_verdict"], rec["logged_prompt_tokens"] = ls["verdict"], ls["prompt_tokens"]
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            if k % 10 == 0 or k == len(todo):
                print(f"  {k}/{len(todo)}  último: {it['id'][:40]} slot {slot} -> {verdict or res.get('error')}")
    if validating:
        report_validation(path)


def report_validation(path: Path):
    recs = [json.loads(line) for line in open(path, encoding="utf-8")]
    tok = [r for r in recs if r.get("prompt_tokens") is not None and r.get("logged_prompt_tokens") is not None]
    tok_eq = sum(r["prompt_tokens"] == r["logged_prompt_tokens"] for r in tok)
    slot_eq = sum(r["verdict"] == r["logged_verdict"] for r in recs if r["verdict"] and r["logged_verdict"])
    by = defaultdict(list)
    for r in recs:
        by[r["item_id"]].append(r)
    items = {it["id"]: it for it in load_set(path.name.split("__")[0])}
    pan_eq = pan_n = 0
    for iid, rs in by.items():
        if len(rs) < 3:
            continue
        fav = sum(r["verdict"] == "correct" for r in rs)
        unf = sum(r["verdict"] == "incorrect" for r in rs)
        panel = "correct" if fav >= 2 else "incorrect" if unf >= 2 else None
        pan_n += 1
        pan_eq += panel == items[iid]["logged_panel"]
    print(f"\nVALIDAÇÃO ({path.name})")
    print(f"  tokens de prompt idênticos ao log: {tok_eq}/{len(tok)}  (esperado: todos)")
    print(f"  veredito por maioria igual ao log: {pan_eq}/{pan_n}")
    print(f"  voto por slot igual ao log:        {slot_eq}/{len(recs)}  (pode divergir pelo cache de prompt)")


def check(args):
    info = ollama_info(ollama_base(args), args.model)
    print(json.dumps(info, indent=1))


# ----------------------------------------------------------------------------- Message Batches (Anthropic)
def batch_requests(args):
    """Monta os pedidos do lote: (lista de pedidos, índice custom_id -> item, hash do prompt)."""
    items = load_set(args.set)[: args.limit or None]
    template = (PROMPTS / VARIANTS[args.variant]).read_text(encoding="utf-8")
    reqs, index = [], {}
    for n, it in enumerate(items):
        for slot in range(1, args.slots + 1):
            cid = f"{args.variant}-{n:04d}-{slot}"
            role = f"judge_anthropic_{slot}"
            index[cid] = dict(item_id=it["id"], slot=slot, role=role)
            reqs.append(dict(custom_id=cid, params=anthropic_params(
                args.model, SYSTEM, render(template, role, it["device"], it["dsm"], it["cli"]), args.effort)))
    return reqs, index, hashlib.sha256(template.encode()).hexdigest()[:16]


def estimate(reqs, out_tokens=(1000, 4000)):
    """Estimativa grosseira de custo (Batch API = metade do preço). Entrada ~ caracteres/3,5."""
    chars = sum(len(r["params"]["system"]) + len(r["params"]["messages"][0]["content"]) for r in reqs)
    tin = chars / 3.5
    pin, pout = OPUS_PRICE[0] / 2e6, OPUS_PRICE[1] / 2e6
    lo, hi = (tin * pin + len(reqs) * o * pout for o in out_tokens)
    return dict(requests=len(reqs), input_tokens_est=round(tin), usd_low=round(lo, 2), usd_high=round(hi, 2),
                assumed_output_tokens=out_tokens)


def batch_submit(args):
    reqs, index, prompt_sha = batch_requests(args)
    est = estimate(reqs)
    print(f"{est['requests']} pedidos, ~{est['input_tokens_est']:,} tokens de entrada; custo estimado "
          f"US$ {est['usd_low']}–{est['usd_high']} (saída de {est['assumed_output_tokens'][0]:,} a "
          f"{est['assumed_output_tokens'][1]:,} tokens por pedido, com raciocínio)")
    if args.dry_run:
        OUT.mkdir(exist_ok=True)
        path = OUT / f"batch_dryrun_{args.set}__{args.variant}.jsonl"
        with open(path, "w", encoding="utf-8") as fh:
            for r in reqs:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"--dry-run: nada enviado; pedidos gravados em {path}")
        return
    batch = anthropic_client().messages.batches.create(requests=reqs)
    info = dict(batch_id=batch.id, set=args.set, model=args.model, variant=args.variant, effort=args.effort,
                prompt_sha16=prompt_sha, index=index,
                submitted=dt.datetime.now(dt.timezone.utc).isoformat())
    OUT.mkdir(exist_ok=True)
    (OUT / f"batch_{batch.id}.json").write_text(json.dumps(info, indent=1))
    print(f"lote {batch.id} enviado com {len(reqs)} pedidos; depois rode: batch-collect --batch-id {batch.id}")


def batch_collect(args):
    client = anthropic_client()
    info = json.loads((OUT / f"batch_{args.batch_id}.json").read_text())
    b = client.messages.batches.retrieve(args.batch_id)
    if b.processing_status != "ended":
        print(f"ainda em processamento: {b.request_counts}")
        return
    ns = argparse.Namespace(set=info["set"], model=info["model"], backend="anthropic", effort=info["effort"],
                            variant=info["variant"])
    path = out_path(ns)
    done = done_keys(path)
    n_new = n_skip = 0
    with open(path, "a", encoding="utf-8") as fh:
        for res in client.messages.batches.results(args.batch_id):
            ix = info["index"][res.custom_id]
            if (ix["item_id"], ix["slot"]) in done:  # coleta repetida: não duplica
                n_skip += 1
                continue
            rec = dict(model=info["model"], backend="anthropic-batch", variant=info["variant"],
                       prompt_sha16=info["prompt_sha16"], set=info["set"], effort=info["effort"],
                       batch_id=args.batch_id, item_id=ix["item_id"], slot=ix["slot"], role=ix["role"],
                       verdict=None, incorrect_types=None)
            if res.result.type == "succeeded":
                r = anthropic_record(res.result.message)
                if "error" not in r:
                    v, t, perr = parse_vote(r["content"], ix["role"])
                    rec.update(verdict=v, incorrect_types=t)
                    if perr:
                        r["error"] = perr
                rec.update(r)
            else:
                rec["error"] = f"batch_{res.result.type}"
                err = getattr(res.result, "error", None)
                if err is not None:
                    rec["detail"] = str(getattr(err, "error", err))[:300]
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            n_new += 1
    print(f"{n_new} resultados gravados em {path} ({n_skip} já existiam)")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build-sets")
    b.add_argument("--validation-models", nargs="+", default=["gpt-oss:20b", "qwen3:14b"])
    b.add_argument("--validation-n", type=int, default=40, help="execuções unânimes (metade aprovadas)")
    b.add_argument("--validation-split", type=int, default=10, help="execuções com votos divergentes")
    c = sub.add_parser("check")
    c.add_argument("--model", required=True)
    c.add_argument("--base-url")
    for name in ("run", "batch-submit"):
        r = sub.add_parser(name)
        r.add_argument("--backend", choices=["ollama", "anthropic"], default="ollama" if name == "run" else "anthropic")
        r.add_argument("--model", required=True)
        r.add_argument("--set", required=True, help="nome do arquivo em experiments/sets/, sem .jsonl")
        r.add_argument("--variant", choices=sorted(VARIANTS), default="A")
        r.add_argument("--slots", type=int, default=3 if name == "run" else 1,
                       help="votos por CLI (campanha local: 3; Opus no lote: 1)")
        r.add_argument("--effort", default="high", help="Anthropic: low|medium|high|xhigh|max")
        r.add_argument("--limit", type=int, default=0)
        r.add_argument("--base-url")
        r.add_argument("--no-system", action="store_true", help="sem prompt de sistema (teste do deepseek-r1)")
        if name == "batch-submit":
            r.add_argument("--dry-run", action="store_true", help="monta e grava os pedidos, sem enviar")
    o = sub.add_parser("build-onprem-sample")
    o.add_argument("--n", type=int, default=60)
    u = sub.add_parser("build-uc2-sample")
    u.add_argument("--n-uc2-incorrect", type=int, default=30)
    u.add_argument("--n-other", type=int, default=30)
    k = sub.add_parser("batch-collect")
    k.add_argument("--batch-id", required=True)
    a = ap.parse_args()
    {"build-sets": build_sets, "build-onprem-sample": build_onprem_sample,
     "build-uc2-sample": build_uc2_sample, "check": check, "run": run, "batch-submit": batch_submit,
     "batch-collect": batch_collect}[a.cmd](a)


if __name__ == "__main__":
    main()
