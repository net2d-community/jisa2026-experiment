"""
Aplica o verificador determinístico a um diretório de execuções do dsm2cli.

Aceita os dois formatos conhecidos:
  - WIARC 2026 (schema 2.0): response.json com translation.cli_lines e judging.votes;
  - experimento local (JISA): response.json com translation.cli e votes na raiz,
    ou o JSON "envelope" com as chaves artifacts/item.

Uso:
  python avaliar_execucoes.py <dir_cenarios> <dir_execucoes> <saida.csv>

Cada subdiretório (ou arquivo .json envelope) é uma execução. O cenário é lido de
meta.json (scenario_id); se ausente, é inferido comparando o DSM do request com os cenários.
"""
import csv
import hashlib
import json
import os
import sys

from dsm2cli_verifier import POLICIES, platform_of, verify


def load_scenarios(d):
    out = {}
    for f in sorted(os.listdir(d)):
        if f.endswith(".json"):
            x = json.load(open(os.path.join(d, f)))
            out[x.get("scenario_id", f[:-5])] = x
    return out


def infer_scenario(dsm, scenarios):
    for sid, s in scenarios.items():
        if s.get("dsm") == dsm:
            return sid
    return None


def extract(resp, meta, req):
    """Normaliza os campos de interesse dos dois schemas."""
    tr = resp.get("translation") or {}
    cli = tr.get("cli_lines") or tr.get("cli") or []
    # votos
    votes = (resp.get("judging") or {}).get("votes") or resp.get("votes") or []
    parsed = []
    for v in votes:
        parsed.append({
            "judge": v.get("judge_model") or (v.get("provenance") or {}).get("requested_tag") or v.get("judge_role"),
            "verdict": v.get("verdict"),
            "error": bool(v.get("error")),
        })
    # veredito final
    fv = (resp.get("summary") or {}).get("final_verdict")
    summ = resp.get("summary") or {}
    if fv is None and summ.get("correct"):
        c = summ["correct"].get("count", 0)
        n = c + (summ.get("incorrect") or {}).get("count", 0)
        thr = (resp.get("policy") or {}).get("majority_threshold", (n // 2) + 1)
        fv = "correct" if c >= thr else "incorrect"
    translator = ((resp.get("run") or {}).get("translator_model")
                  or ((req or {}).get("translator") or {}).get("model")
                  or ((resp.get("input") or {}).get("translator") or {}).get("model"))
    sid = (meta or {}).get("scenario_id")
    dsm = (req or {}).get("dsm") or (resp.get("input") or {}).get("dsm")
    item = (meta or {}).get("_item") or {}
    status = tr.get("status")
    perr = item.get("pipeline_error_type") or ((tr.get("error") or {}).get("type"))
    return cli, parsed, fv, translator, sid, dsm, (meta or {}).get("profile_id"), status, perr


def iter_runs(root):
    for name in sorted(os.listdir(root)):
        p = os.path.join(root, name)
        if os.path.isdir(p) and os.path.exists(os.path.join(p, "response.json")):
            rd = lambda f: json.load(open(os.path.join(p, f))) if os.path.exists(os.path.join(p, f)) else None
            yield name, rd("response.json"), rd("meta.json"), rd("request.json")
        elif name.endswith(".json") and os.path.isfile(p):
            env = json.load(open(p))
            art = env.get("artifacts") or {}
            if "response" in art:
                meta = dict(art.get("meta") or {})
                meta.setdefault("scenario_id", (env.get("item") or {}).get("scenario_id"))
                meta["_item"] = env.get("item") or {}
                yield name, art["response"], meta, art.get("request")


def main():
    scen_dir, runs_dir, out_csv = sys.argv[1], sys.argv[2], sys.argv[3]
    scenarios = load_scenarios(scen_dir)
    cache = {}
    rows = 0
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["execucao", "perfil", "cenario", "plataforma", "tradutor", "sha_cli", "n_linhas",
                    "juizes", "votos_favoraveis", "votos_com_erro", "juri_final",
                    "status_traducao", "erro_pipeline"]
                   + [f"verif_{pn}" for pn in POLICIES]
                   + [f"cobertura_{pn}" for pn in POLICIES]
                   + [f"categorias_{pn}" for pn in POLICIES]
                   + ["achados_recomendada"])
        for name, resp, meta, req in iter_runs(runs_dir):
            cli, votes, fv, trans, sid, dsm, prof, tstatus, perr = extract(resp, meta, req)
            if sid not in scenarios and dsm is not None:
                sid = infer_scenario(dsm, scenarios)
            if sid not in scenarios:
                print(f"[aviso] cenário não identificado em {name}", file=sys.stderr)
                continue
            p = platform_of(scenarios[sid]["device"]["manufacturer"])
            sha = hashlib.sha256("\n".join(cli).encode()).hexdigest()[:16] if cli else ""
            res = {}
            if cli:
                key = (sid, sha)
                if key not in cache:
                    cache[key] = {pn: verify(scenarios[sid]["dsm"], p, cli, pol) for pn, pol in POLICIES.items()}
                res = cache[key]
            fav = sum(1 for v in votes if v["verdict"] == "correct" and not v["error"])
            err = sum(1 for v in votes if v["error"])
            w.writerow([name, prof, sid, p, trans, sha, len(cli),
                        "|".join(str(v["judge"]) for v in votes), fav, err, fv, tstatus, perr]
                       + [res[pn].correct if res else "" for pn in POLICIES]
                       + [f"{res[pn].coverage:.3f}" if res else "" for pn in POLICIES]
                       + ["|".join(res[pn].categories) if res else "" for pn in POLICIES]
                       + ["; ".join(f.detail for f in res["recomendada"].findings) if res else "pipeline_error"])
            rows += 1
    print(f"{rows} execuções avaliadas; {len(cache)} CLIs distintas. Saída: {out_csv}")


if __name__ == "__main__":
    main()
