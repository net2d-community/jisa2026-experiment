"""Latência, tokens e custo por tradução correta, nas duas campanhas (item 9).

Métricas do artigo original (seção 4.8), por tradutor: latência média e p95 da execução
(tradutor + juízes), tokens totais por execução, tokens do tradutor (prompt + saída) e fração dos
tokens consumida pelos juízes. O p95 usa percentil por posto (numpy method="inverted_cdf"), que
reproduz o valor publicado (gpt-5: 120,8 s).
Extensão: tempo do tradutor por tradução correta = soma da latência do tradutor / número de
traduções corretas pelo analisador (política recomendada). Na campanha on-premises é tempo de GPU
(uma única GPU) e inclui a carga do modelo, porque nos lotes cruzados o tradutor e o juiz se
revezam na GPU; na nuvem é a latência do provedor.

Base: execuções que não foram excluídas por infraestrutura (regra do CLAUDE.md). On-premises: só os
30 lotes cruzados (as traduções são idênticas nos 5 lotes de cada tradutor; a autoavaliação fica fora
porque o modelo já está carregado e as saídas diferem). Falha do tradutor conta como tradução incorreta.

Entrada: data/derived/runs.csv, results/analyzer_runs.csv, data/extracted/onprem-v2/, data/cloud-wiarc/.
Saídas: paper/Tables/tab_latency_cost.tex, paper/Tables/macros_latency.tex,
        data/derived/latency_cost.csv, data/derived/latency_judges.csv
"""
import csv
import json
import statistics as st
from collections import defaultdict

import numpy as np

from common import (CLOUD_ORDER, CLOUD_RAW, DERIVED, EXTRACTED, ONPREM_ORDER, RESULTS, TABLES)


def p95(xs):
    return float(np.percentile(xs, 95, method="inverted_cdf"))


def load_telemetry():
    tel = {}
    for rd in CLOUD_RAW.iterdir():
        if not rd.is_dir():
            continue
        m = json.loads((rd / "meta.json").read_text())
        t = json.loads((rd / "response.json").read_text()).get("telemetry") or {}
        tok = t.get("tokens") or {}
        tel[m["run_name"]] = dict(
            tr_ms=t.get("translator_latency_ms") or 0, total_ms=t.get("total_latency_ms") or 0,
            tr_tok=(tok.get("translator") or {}).get("total_tokens") or 0,
            j_tok=sum((v or {}).get("total_tokens") or 0 for v in (tok.get("judges") or {}).values()),
            judges_ms={})
    for f in EXTRACTED.glob("*/raw/*/response.json"):
        m = json.loads((f.parent / "meta.json").read_text())
        r = json.loads(f.read_text())
        tm = r.get("timing_ms") or {}
        tu = r.get("tokens_usage") or {}
        jt = sum((v or {}).get("total_tokens") or 0 for v in (tu.get("judges") or {}).values())
        tel[m["run_name"]] = dict(
            tr_ms=tm.get("translator") or 0,
            total_ms=(tm.get("translator") or 0) + (tm.get("total_judging") or 0),
            tr_tok=(tu.get("translator") or {}).get("total_tokens") or 0, j_tok=jt,
            judging_ms=tm.get("total_judging") or 0)
    return tel


def main():
    tel = load_telemetry()
    with open(RESULTS / "analyzer_runs.csv", encoding="utf-8") as fh:
        runs = [r for r in csv.DictReader(fh) if r["run_class"] != "excluded_infra"]

    rows = []
    for camp, order in (("cloud", CLOUD_ORDER), ("onprem", ONPREM_ORDER)):
        for tr in order:
            rs = [r for r in runs if r["campaign"] == camp and r["translator"] == tr
                  and (camp == "cloud" or r["is_self"] == "0")]
            t = [tel[r["run_name"]] for r in rs]
            total_s = [x["total_ms"] / 1000 for x in t]
            tr_s = [x["tr_ms"] / 1000 for x in t]
            tok = [x["tr_tok"] + x["j_tok"] for x in t]
            correct = sum(r["analyzer_recomendada"] == "correct" for r in rs)
            rows.append(dict(
                campaign=camp, translator=tr, runs=len(rs),
                translator_latency_mean_s=st.mean(tr_s), run_latency_mean_s=st.mean(total_s),
                run_latency_p95_s=p95(total_s), tokens_per_run=st.mean(tok),
                translator_tokens=st.mean(x["tr_tok"] for x in t),
                judge_token_share=sum(x["j_tok"] for x in t) / sum(tok),
                analyzer_correct=correct, analyzer_accuracy=correct / len(rs),
                translator_s_per_correct=(sum(tr_s) / correct) if correct else float("inf")))

    # custo dos juízes on-premises (lotes cruzados): tempo e tokens de julgamento por execução
    jrows = []
    for jg in ONPREM_ORDER:
        rs = [r for r in runs if r["campaign"] == "onprem" and r["judge"] == jg and r["is_self"] == "0"
              and r["cli_sha256"]]
        t = [tel[r["run_name"]] for r in rs]
        jrows.append(dict(judge=jg, runs=len(rs), judging_s_mean=st.mean(x["judging_ms"] / 1000 for x in t),
                          judging_s_p95=p95([x["judging_ms"] / 1000 for x in t]),
                          judge_tokens_mean=st.mean(x["j_tok"] for x in t)))

    for name, data in (("latency_cost.csv", rows), ("latency_judges.csv", jrows)):
        with open(DERIVED / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)

    # tabela
    # uma coluna (corte de páginas): sem Runs, Run p95, tokens do tradutor e acerto, que o texto cita por macro
    def fmt_row(r):
        spc = "--" if r["analyzer_correct"] == 0 else f"{r['translator_s_per_correct']:.1f}"
        name = r["translator"].replace("-fast-reasoning", "-fast")
        return (f"\\texttt{{{name}}} & {r['translator_latency_mean_s']:.1f} & "
                f"{r['run_latency_mean_s']:.1f} & {r['tokens_per_run']:,.0f} & "
                f"{100 * r['judge_token_share']:.0f}\\% & {spc} \\\\\n")
    with open(TABLES / "tab_latency_cost.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/06_latency_cost.py. Não editar à mão.\n")
        fh.write("\\begin{table}[!htp]\n\\centering\n\\small\n")
        fh.write("\\caption{Latency, token usage, and translator time per correct translation. Transl.\\ and Run: "
                 "mean latency in seconds of the translator and of a run (translator and three judge calls); "
                 "Tokens: prompt and output per run; Judge: share of the tokens spent by the judges; s/correct: "
                 "total translator time divided by the number of correct translations (recommended policy). Runs lost to infrastructure "
                 "failures are left out. On-premises values use the 30 cross-model combinations, and translator "
                 "time is GPU time, including model loading.}\n")
        fh.write("\\label{tab:latency_cost}\n\\setlength{\\tabcolsep}{3pt}\n\\adjustbox{max width=\\linewidth}{\n")
        fh.write("\\begin{tabular}{lrrrrr}\n\\toprule\n")
        fh.write("\\textbf{Translator} & \\textbf{Transl.} & \\textbf{Run} & \\textbf{Tokens} & "
                 "\\textbf{Judge} & \\textbf{s/correct} \\\\\n\\midrule\n")
        fh.write("\\multicolumn{6}{l}{\\textit{Cloud campaign}} \\\\\n")
        for r in rows:
            if r["campaign"] == "cloud":
                fh.write(fmt_row(r))
        fh.write("\\midrule\n\\multicolumn{6}{l}{\\textit{On-premises campaign}} \\\\\n")
        for r in rows:
            if r["campaign"] == "onprem":
                fh.write(fmt_row(r))
        fh.write("\\bottomrule\n\\end{tabular}\n}\n\\end{table}\n")

    # macros para o texto
    def key(s):
        return "".join(ch for ch in s.title() if ch.isalpha())
    macros = {}
    for r in rows:
        k = ("Cloud" if r["campaign"] == "cloud" else "Onprem") + key(r["translator"])
        macros[f"Lat{k}RunMean"] = f"{r['run_latency_mean_s']:.1f}"
        macros[f"Lat{k}RunPninetyfive"] = f"{r['run_latency_p95_s']:.1f}"
        macros[f"Lat{k}TokensRun"] = f"{r['tokens_per_run']:,.0f}"
        macros[f"Lat{k}TranslatorTokens"] = f"{r['translator_tokens']:,.0f}"
        macros[f"Lat{k}JudgeShare"] = f"{100 * r['judge_token_share']:.0f}\\%"
        macros[f"Lat{k}SecPerCorrect"] = f"{r['translator_s_per_correct']:.1f}"
        macros[f"Lat{k}Accuracy"] = f"{100 * r['analyzer_accuracy']:.1f}\\%"
    for camp in ("cloud", "onprem"):
        sh = [r["judge_token_share"] for r in rows if r["campaign"] == camp]
        k = "Cloud" if camp == "cloud" else "Onprem"
        macros[f"Lat{k}JudgeShareMin"] = f"{100 * min(sh):.0f}"
        macros[f"Lat{k}JudgeShareMax"] = f"{100 * max(sh):.0f}"
    for j in jrows:
        k = key(j["judge"])
        macros[f"LatJudge{k}Mean"] = f"{j['judging_s_mean']:.1f}"
    with open(TABLES / "macros_latency.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/06_latency_cost.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")

    for r in rows:
        print(f"{r['campaign']:6s} {r['translator']:24s} n={r['runs']:3d} tr={r['translator_latency_mean_s']:5.1f}s "
              f"run={r['run_latency_mean_s']:5.1f}s p95={r['run_latency_p95_s']:6.1f} tok={r['tokens_per_run']:6.0f} "
              f"trtok={r['translator_tokens']:5.0f} judge={r['judge_token_share']:.0%} "
              f"acc={r['analyzer_accuracy']:.1%} s/correct={r['translator_s_per_correct']:.1f}")
    for j in jrows:
        print(f"juiz {j['judge']:12s} n={j['runs']} julgamento={j['judging_s_mean']:.1f}s p95={j['judging_s_p95']:.1f} "
              f"tok={j['judge_tokens_mean']:.0f}")


if __name__ == "__main__":
    main()
