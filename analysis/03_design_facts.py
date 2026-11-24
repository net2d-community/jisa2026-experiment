"""Fatos de desenho e configuração da campanha on-premises v2, extraídos dos logs.

Entrada: data/extracted/onprem-v2/ (00_extract.py) e data/derived/runs.csv (01_build_runs.py).
Saídas:
  - paper/Tables/macros_design.tex: macros \\newcommand usados no texto das seções 3.5 e 3.6
  - paper/Tables/tab_local_models.tex: tabela dos seis modelos locais

Também confere que a configuração é idêntica em todos os lotes (falha se não for).
"""
import csv
import datetime as dt
import json
from collections import Counter, defaultdict

from common import CLOUD_RAW, DERIVED, EXTRACTED, ONPREM_MODELS, TABLES

ORDER = list(ONPREM_MODELS.values())  # (curto, tag)


def fmt_int(n):
    return f"{n:,}"


def main():
    TABLES.mkdir(parents=True, exist_ok=True)
    params = Counter()
    manif = Counter()
    orders = set()
    info = defaultdict(set)
    vram = defaultdict(int)
    think = Counter()
    calls = Counter()
    offload = Counter()
    instances, versions = set(), set()
    max_prompt = Counter()
    length_cut = Counter()
    max_latency_ms = 0
    spans = []

    for b in sorted(EXTRACTED.iterdir()):
        m = json.loads((b / "manifest.json").read_text())
        mm = m["manifest"]
        manif[json.dumps({k: mm[k] for k in ("model_seed", "seed", "repetitions", "randomize_within_round",
                                              "timeout_seconds", "param_overrides")}, sort_keys=True)] += 1
        orders.add(tuple((it["round_index"], it["scenario_id"]) for it in m["items"]))
        starts, ends = [], []
        for rd in (b / "raw").iterdir():
            meta = json.loads((rd / "meta.json").read_text())
            starts.append(meta["started_at"])
            ends.append(meta["finished_at"])
            req = json.loads((rd / "request.json").read_text())
            params[("translator", json.dumps({k: v for k, v in req["translator"]["params"].items() if k != "seed"},
                                             sort_keys=True))] += 1
            for j in req["judges"]:
                params[("judge", json.dumps({k: v for k, v in j["params"].items() if k != "seed"}, sort_keys=True))] += 1
            resp = json.loads((rd / "response.json").read_text())
            prov = resp["provenance"]
            instances.add(prov.get("instance_id"))
            versions.add(prov.get("ollama_version"))
            tm = resp.get("timing_ms") or {}
            max_latency_ms = max([max_latency_ms, tm.get("translator") or 0]
                                 + [v or 0 for v in (tm.get("judges") or {}).values()])
            for c in prov["models"]:
                role = "translator" if c["where"] == "translator" else "judge"
                tag = c["requested_tag"]
                info[tag].add((c["family"], c["parameter_size"], c["quantization"], c["resolved_digest"]))
                vram[tag] = max(vram[tag], c.get("runtime_size_vram_bytes") or 0)
                offload[c["gpu_offload"]] += 1
                og = c.get("observed_generation") or {}
                calls[(tag, role)] += 1
                think[(tag, role)] += bool(og.get("thinking_returned"))
                max_prompt[role] = max(max_prompt[role], og.get("prompt_tokens") or 0)
                if og.get("done_reason") == "length":
                    length_cut[role] += 1
        spans.append((dt.datetime.fromisoformat(min(starts)), dt.datetime.fromisoformat(max(ends))))

    # período da campanha da nuvem (meta.json das 750 execuções)
    cstarts, cends = [], []
    for mf in CLOUD_RAW.glob("*/meta.json"):
        cm = json.loads(mf.read_text())
        cstarts.append(cm["started_at"])
        cends.append(cm["finished_at"])
    assert len(cstarts) == 750

    # configuração idêntica em todos os lotes
    assert len(manif) == 1 and len(orders) == 1, "manifests ou ordem de execução diferentes entre lotes"
    tparams = [json.loads(k) for r, k in params if r == "translator"]
    jparams = [json.loads(k) for r, k in params if r == "judge"]
    assert len(tparams) == 1 and len(jparams) == 1, "parâmetros de amostragem diferentes entre chamadas"
    tp, jp = tparams[0], jparams[0]
    mcfg = json.loads(next(iter(manif)))
    assert set(offload) == {"full_gpu"} and len(instances) == 1 and len(versions) == 1
    assert all(len(v) == 1 for v in info.values()), "mais de um digest/quantização por tag"
    spans.sort()
    assert all(spans[i + 1][0] >= spans[i][1] for i in range(len(spans) - 1)), "lotes sobrepostos no tempo"
    run_hours = sum((e - s).total_seconds() for s, e in spans) / 3600

    def fmt_date(d):
        return f"{d.day} {d.strftime('%B')} {d.year}"
    cloud_start = dt.datetime.fromisoformat(min(cstarts))
    cloud_end = dt.datetime.fromisoformat(max(cends))

    # traduções iguais entre lotes (por translator_output_sha256)
    cells = defaultdict(dict)
    with open(DERIVED / "runs.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if r["campaign"] == "onprem":
                cells[(r["translator"], r["scenario"], r["repetition"])][r["judge"]] = r
    n_cells = len(cells)
    cross_identical = self_diverge = self_cli_diverge = 0
    for (tr, _, _), by_judge in cells.items():
        assert len(by_judge) == 6
        cross = [r for j, r in by_judge.items() if j != tr]
        if len({r["translator_output_sha256"] for r in cross}) == 1:
            cross_identical += 1
        if by_judge[tr]["translator_output_sha256"] != cross[0]["translator_output_sha256"]:
            self_diverge += 1
            if by_judge[tr]["cli_sha256"] != cross[0]["cli_sha256"]:
                self_cli_diverge += 1

    reasoning = {}
    for short, tag in ORDER:
        rates = [think[(tag, role)] / calls[(tag, role)] for role in ("translator", "judge")]
        assert all(x in (0.0, 1.0) for x in rates), f"{tag}: raciocínio em parte das chamadas"
        reasoning[short] = rates[0] == 1.0
    n_reason = sum(reasoning.values())

    macros = {
        "OnpremOllamaVersion": next(iter(versions)),
        "OnpremTempTranslator": f"{tp['temperature']:.1f}",
        "OnpremTempJudge": f"{jp['temperature']:.1f}",
        "OnpremNumCtx": fmt_int(tp["num_ctx"]),
        "OnpremNumPredict": fmt_int(tp["num_predict"]),
        "OnpremPromptReserve": fmt_int(tp["num_ctx"] - tp["num_predict"]),
        "OnpremMaxPromptTokens": fmt_int(max(max_prompt.values())),
        "OnpremLengthCutCalls": fmt_int(sum(length_cut.values())),
        "OnpremLengthCutJudge": fmt_int(length_cut["judge"]),
        "OnpremLengthCutTranslator": fmt_int(length_cut["translator"]),
        "OnpremModelCalls": fmt_int(sum(calls.values())),
        "OnpremSeed": str(mcfg["model_seed"]),
        "OnpremRepetitions": str(mcfg["repetitions"]),
        "OnpremTimeoutS": str(mcfg["timeout_seconds"]),
        "OnpremMaxCallLatencyS": str(round(max_latency_ms / 1000)),
        "OnpremAttempts": str(tp["retry_max_attempts"]),
        "OnpremRunHours": f"{run_hours:.1f}",
        "OnpremStartDate": fmt_date(spans[0][0]),
        "OnpremEndDate": fmt_date(spans[-1][1]),
        "CloudStartDate": fmt_date(cloud_start),
        "CloudEndDate": fmt_date(cloud_end),
        "OnpremCells": fmt_int(n_cells),
        "OnpremCellsCrossIdentical": fmt_int(cross_identical),
        "OnpremCellsSelfDiverge": fmt_int(self_diverge),
        "OnpremCellsSelfCliDiverge": fmt_int(self_cli_diverge),
        "OnpremReasoningModels": str(n_reason),
        "OnpremMaxVramGB": f"{max(vram.values()) / 1e9:.1f}",
    }
    num_words = {2: "two", 4: "four"}
    macros["OnpremReasoningModelsWord"] = num_words.get(n_reason, str(n_reason))
    macros["OnpremNonReasoningModelsWord"] = num_words.get(6 - n_reason, str(6 - n_reason))

    with open(TABLES / "macros_design.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/03_design_facts.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")

    with open(TABLES / "tab_local_models.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/03_design_facts.py. Não editar à mão.\n")
        # uma coluna (corte de páginas): sem a coluna da família, que o texto já explica
        fh.write("\\begin{table}[!htp]\n\\centering\n\\small\n")
        fh.write("\\caption{Open-weight models of the on-premises campaign, as reported by the serving runtime. "
                 "VRAM: resident size of the loaded model with the configured context window. Reas.: whether "
                 "the runtime returned reasoning content in the model's calls. Digest: first 12 hexadecimal characters of "
                 "the model digest resolved by the runtime, identical in every call.}\n")
        fh.write("\\label{tab:local_models}\n\\setlength{\\tabcolsep}{3pt}\n\\adjustbox{max width=\\linewidth}{\n")
        fh.write("\\begin{tabular}{llrlrcl}\n\\toprule\n")
        fh.write("\\textbf{Model} & \\textbf{Ollama tag} & \\textbf{Params} & "
                 "\\textbf{Quant.} & \\textbf{VRAM} & \\textbf{Reas.} & \\textbf{Digest} \\\\\n & & & & \\textbf{(GB)} & & \\\\\n"
                 "\\midrule\n")
        for short, tag in ORDER:
            fam, size, quant, digest = next(iter(info[tag]))
            digest = digest.split(":")[-1][:12]
            fh.write(f"\\texttt{{{short}}} & \\texttt{{{tag}}} & {size} & "
                     f"{quant.replace('_', chr(92) + '_')} & {vram[tag] / 1e9:.1f} & "
                     f"{'yes' if reasoning[short] else 'no'} & \\texttt{{{digest}}} \\\\\n")
        fh.write("\\bottomrule\n\\end{tabular}\n}\n\\end{table}\n")

    for k, v in macros.items():
        print(f"{k:28s} {v}")
    print(f"-> {TABLES / 'macros_design.tex'}\n-> {TABLES / 'tab_local_models.tex'}")


if __name__ == "__main__":
    main()
