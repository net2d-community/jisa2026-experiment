"""Monta a tabela de execuções das duas campanhas (uma linha por execução).

Entrada: data/extracted/onprem-v2/ (rodar 00_extract.py antes) e data/cloud-wiarc/.
Saídas:
  - data/derived/runs.csv: metadados, CLI, votos por slot, origem do erro, classe da execução
  - analyzer/scenarios/<cenario>.json: DSM e device de cada cenário, extraídos dos request.json
    (fonte de verdade: é exatamente o que cada modelo recebeu)

Regras (CLAUDE.md, seção 5), iguais nas duas campanhas:
  - sem CLI por falha do tradutor -> translator_failure (fica no denominador)
  - sem CLI por falha de infraestrutura (provider_error) -> excluded_infra
  - com CLI: maioria entre votos válidos (>=2 a favor ou >=2 contra) decide;
    sem maioria -> excluded_no_majority; voto com erro -> judge_fault registrado
"""
import csv
import hashlib
import json
import re

from common import (CLOUD_JUDGES, CLOUD_RAW, CLOUD_TRANSLATORS, DERIVED, EXTRACTED, ONPREM_MODELS,
                    SCENARIOS, TAG_TO_SHORT, VALID_BATCHES, classify, error_origin)

COLS = ["campaign", "batch_id", "run_name", "translator", "judge", "is_self", "scenario", "vendor", "uc",
        "round", "repetition", "translator_status", "has_cli", "n_lines", "cli_sha256", "cli_json",
        "translator_output_sha256", "translator_prompt_sha256", "pipeline_error_type", "error_origin",
        "j1_model", "j1_verdict", "j1_error", "j2_model", "j2_verdict", "j2_error",
        "j3_model", "j3_verdict", "j3_error", "n_valid_votes", "n_fav_valid", "judge_fault",
        "panel_verdict", "run_class", "published_outcome"]


def cli_sha(cli):
    return hashlib.sha256("\n".join(cli).encode("utf-8")).hexdigest() if cli else ""


def finish(row, cli, votes, scen_store, sid, device, dsm):
    """votes: lista de 3 (modelo, veredito, erro)."""
    key = json.dumps({"device": device, "dsm": dsm}, sort_keys=True)
    prev = scen_store.setdefault(sid, key)
    assert prev == key, f"DSM diferente para o mesmo cenário: {sid}"
    vendor, uc = sid.split("_")
    has_cli = bool(cli)
    origin = error_origin(row["pipeline_error_type"])
    if has_cli:
        assert origin in ("", "judge"), f"{row['run_name']}: CLI presente com erro {origin}"
    else:
        assert origin in ("translator", "infra"), f"{row['run_name']}: sem CLI e erro '{origin}'"
    panel, cls = classify(has_cli, origin, [(v, e) for _, v, e in votes])
    row.update(scenario=sid, vendor=vendor, uc=uc, has_cli=int(has_cli), n_lines=len(cli),
               cli_sha256=cli_sha(cli), cli_json=json.dumps(cli, ensure_ascii=False) if cli else "",
               error_origin=origin, panel_verdict=panel, run_class=cls,
               n_valid_votes=sum(1 for _, _, e in votes if not e) if has_cli else 0,
               n_fav_valid=sum(1 for _, v, e in votes if v == "correct" and not e),
               judge_fault=int(any(e for _, _, e in votes)))
    for i, (m, v, e) in enumerate(votes, start=1):
        row[f"j{i}_model"], row[f"j{i}_verdict"], row[f"j{i}_error"] = m, v, (int(e) if m else "")
    return row


def onprem_rows(scen_store):
    pat = re.compile(r"jisa_exp_v1_(.+?)-(.+?)_3judges__([0-9a-f]{8})$")
    for bdir in sorted(EXTRACTED.iterdir()):
        m = pat.search(bdir.name)
        tr, jg, suf = ONPREM_MODELS[m.group(1)][0], ONPREM_MODELS[m.group(2)][0], m.group(3)
        assert VALID_BATCHES[(tr, jg)] == suf
        with open(bdir / "summary.csv", encoding="utf-8") as fh:
            summ = {r["run_name"]: r for r in csv.DictReader(fh)}
        assert len(summ) == 150
        for rd in sorted((bdir / "raw").iterdir()):
            meta = json.loads((rd / "meta.json").read_text())
            req = json.loads((rd / "request.json").read_text())
            resp = json.loads((rd / "response.json").read_text())
            s = summ[meta["run_name"]]
            assert TAG_TO_SHORT[req["translator"]["model"]] == tr
            t = resp["translation"]
            cli = t.get("cli") or [] if t.get("status") == "ok" else []
            votes = []
            for v in sorted(resp.get("votes") or [], key=lambda x: x["judge_role"]):
                model = TAG_TO_SHORT[v["provenance"]["requested_tag"]]
                assert model == jg
                err = bool(v.get("error"))
                votes.append((model, "error" if err else v.get("verdict"), err))
            if cli:
                assert len(votes) == 3, f"{rd}: {len(votes)} votos"
            votes += [("", "", False)] * (3 - len(votes))
            art = t.get("artifacts") or {}
            row = dict(campaign="onprem", batch_id=suf, run_name=meta["run_name"], translator=tr, judge=jg,
                       is_self=int(tr == jg), round=meta["round"], repetition=meta["repetition"],
                       translator_status=t.get("status"),
                       translator_output_sha256=art.get("translator_output_sha256") or "",
                       translator_prompt_sha256=art.get("translator_prompt_sha256") or "",
                       pipeline_error_type=s.get("pipeline_error_type") or "",
                       published_outcome=s.get("final_outcome"))
            yield finish(row, cli, votes, scen_store, meta["scenario_id"], req["device"], req["dsm"])


def cloud_rows(scen_store):
    for rd in sorted(p for p in CLOUD_RAW.iterdir() if p.is_dir()):
        meta = json.loads((rd / "meta.json").read_text())
        req = json.loads((rd / "request.json").read_text())
        resp = json.loads((rd / "response.json").read_text())
        assert [j["model"] for j in req["judges"]] == CLOUD_JUDGES
        tr = CLOUD_TRANSLATORS[meta["profile_id"]]
        t = resp["translation"]
        s = resp.get("summary") or {}
        cli = t.get("cli_lines") or [] if t.get("status") == "success" else []
        bym = {}
        for v in (resp.get("judging") or {}).get("votes") or []:
            err = bool(v.get("error"))
            bym[v["judge_model"]] = (v["judge_model"], "error" if err else v.get("verdict"), err)
        votes = [bym.get(j, ("", "", False)) for j in CLOUD_JUDGES]
        if cli:
            assert len(bym) == 3
        row = dict(campaign="cloud", batch_id="wiarc", run_name=meta["run_name"], translator=tr, judge="panel",
                   is_self=0, round=meta["round"], repetition=meta["repetition"],
                   translator_status=t.get("status"), translator_output_sha256="", translator_prompt_sha256="",
                   pipeline_error_type=s.get("pipeline_error_type") or "",
                   published_outcome=s.get("final_outcome"))
        yield finish(row, cli, votes, scen_store, meta["scenario_id"], req["device"], req["dsm"])


def main():
    DERIVED.mkdir(parents=True, exist_ok=True)
    SCENARIOS.mkdir(parents=True, exist_ok=True)
    scen = {}
    rows = list(onprem_rows(scen)) + list(cloud_rows(scen))
    n_on = sum(r["campaign"] == "onprem" for r in rows)
    n_cl = sum(r["campaign"] == "cloud" for r in rows)
    assert (n_on, n_cl) == (5400, 750), (n_on, n_cl)
    assert len(scen) == 15
    with open(DERIVED / "runs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    for sid, key in sorted(scen.items()):
        d = json.loads(key)
        out = {"scenario_id": sid, "device": d["device"], "dsm": d["dsm"]}
        (SCENARIOS / f"{sid}.json").write_text(json.dumps(out, indent=2, ensure_ascii=False, sort_keys=True) + "\n")

    from collections import Counter
    for camp in ("onprem", "cloud"):
        c = Counter(r["run_class"] for r in rows if r["campaign"] == camp)
        jf = Counter((r["run_class"]) for r in rows if r["campaign"] == camp and r["judge_fault"])
        print(f"{camp}: {dict(sorted(c.items()))} | com judge fault: {dict(sorted(jf.items()))}")
    print(f"{len(rows)} execuções -> {DERIVED / 'runs.csv'}; {len(scen)} cenários -> {SCENARIOS}")


if __name__ == "__main__":
    main()
