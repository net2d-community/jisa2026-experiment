"""Etapa 1 dos resultados: classificação das execuções, correção geral, por tradutor, por fabricante
e por caso de uso, contrastes de H1 e H2, nas duas campanhas (seções 4.1 a 4.4).

Regras (CLAUDE.md, seção 5):
  - Júri, nuvem: end-to-end = corretas / (todas - excluídas sem maioria - excluídas por infraestrutura);
    semântico = corretas / (corretas + incorretas). Também é dada a variante com a queda do provedor
    no denominador, para ligar ao número publicado no artigo original.
  - Júri, on-premises: lotes cruzados; a taxa de um tradutor é a média sobre os cinco juízes cruzados.
  - Analisador: nuvem = todas as execuções menos as de infraestrutura (sem CLI = incorreta);
    on-premises = traduções únicas dos lotes cruzados (150 por tradutor), sem CLI = incorreta.
  - Contrastes: diferença de proporções, IC de 95% de Wald, teste z de duas proporções com variância
    combinada. On-premises, o analisador usa as traduções únicas. O júri local não é testado execução por
    execução (os vereditos de juízes diferentes sobre a mesma tradução não são independentes): cada
    tradução única recebe a fração dos juízes cruzados que a aprovaram, e os grupos são comparados
    pela média dessas notas (teste t de Welch, n = 900 traduções).

Entrada: results/analyzer_runs.csv e data/cloud-wiarc/ (resultado publicado, para a correção do H2).
Saídas: paper/Tables/tab_outcome_summary.tex, tab_overall.tex, tab_translator_results.tex,
        tab_local_translators.tex, tab_vendor.tex (fabricante + H1, nuvem e on-premises em dois
        painéis), tab_usecase.tex (caso de uso + H2, idem), macros_correctness.tex;
        paper/Figures/fig_jury_vs_verifier.pdf, fig_heatmaps.pdf, fig_quality_vs_reliability.pdf
"""
import csv
import json
import math

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from scipy import stats  # noqa: E402

from common import (CLOUD_ORDER, CLOUD_RAW, FIGURES, ONPREM_ORDER, RESULTS, TABLES, UC_ORDER,  # noqa: E402
                    VENDORS, wilson)

POLS = ["strict", "recomendada", "lenient"]
VORDER = ["cisco", "arista", "huawei"]
UC_LABEL = {"uc1": "UC1 L2 access", "uc2": "UC2 L2 trunk", "uc3": "UC3 SVI IPv4",
            "uc4": "UC4 SVI IPv6", "uc5": "UC5 Dual-stack"}
L2, SVI = {"uc1", "uc2"}, {"uc3", "uc4", "uc5"}
GROUP_KEY = {"cisco": "Cisco", "arista": "Arista", "huawei": "Huawei", "uc1": "UcOne", "uc2": "UcTwo",
             "uc3": "UcThree", "uc4": "UcFour", "uc5": "UcFive"}

# paleta (dataviz, referência): júri em neutro escuro; políticas nas três primeiras cores categóricas
C_JURY, C_POL = "#3d3d3a", {"strict": "#2a78d6", "recomendada": "#eb6834", "lenient": "#1baf7a"}
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#dddcd7"

macros = {}


def M(name, value):
    assert name not in macros, name
    macros[name] = value


def pct(x, d=1):
    return "--" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{100 * x:.{d}f}\\%"


def rate(k, n):
    return k / n if n else float("nan")


def ztest(k1, n1, k2, n2):
    p1, p2 = k1 / n1, k2 / n2
    pp = (k1 + k2) / (n1 + n2)
    se0 = math.sqrt(pp * (1 - pp) * (1 / n1 + 1 / n2))
    z = (p1 - p2) / se0 if se0 else 0.0
    p = math.erfc(abs(z) / math.sqrt(2))
    se = math.sqrt(p1 * (1 - p1) / n1 + p2 * (1 - p2) / n2)
    d = p1 - p2
    return d, d - 1.959964 * se, d + 1.959964 * se, p


def fmt_p(p):
    return "$<$0.001" if p < 0.001 else f"{p:.3f}"


def pm(p):
    """p-valor para o texto: '$<$0.001' ou '$=$0.011' (usar como $p$\\PMacro)."""
    return "$<$0.001" if p < 0.001 else f"$=${p:.3f}"


def fmt_d(x):
    return f"$+${100 * x:.1f}" if x >= 0 else f"$-${100 * abs(x):.1f}"


def key(s):
    return "".join(ch for ch in s.title() if ch.isalpha())


# ----------------------------------------------------------------------------------------------
def load():
    with open(RESULTS / "analyzer_runs.csv", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    cloud = [r for r in rows if r["campaign"] == "cloud"]
    cross = [r for r in rows if r["campaign"] == "onprem" and r["is_self"] == "0"]
    onall = [r for r in rows if r["campaign"] == "onprem"]
    uniq = {}
    for r in sorted(cross, key=lambda r: (r["judge"], r["run_name"])):
        uniq.setdefault((r["translator"], r["scenario"], r["repetition"]), r)
    assert len(uniq) == 900
    return cloud, cross, onall, list(uniq.values())


def jury_cloud(rs, with_infra=False):
    den = [r for r in rs if r["run_class"] != "excluded_no_majority"
           and (with_infra or r["run_class"] != "excluded_infra")]
    k = sum(r["run_class"] == "correct" for r in den)
    return k, len(den)


def jury_sem(rs):
    den = [r for r in rs if r["run_class"] in ("correct", "incorrect")]
    return sum(r["run_class"] == "correct" for r in den), len(den)


def analyzer(rs, pol):
    den = [r for r in rs if r["run_class"] != "excluded_infra"]
    return sum(r[f"analyzer_{pol}"] == "correct" for r in den), len(den)


def pass_hat(rs, k=5):
    """pass^k (Yao et al., 2024) pela política recomendada: média, sobre os cenários, de C(c,k)/C(n,k), com n
    execuções no denominador do verificador (sem as de infraestrutura) e c corretas. Mesmo estimador de
    15_reliability_metrics.py (tabela completa de pass@k no repositório)."""
    by = {}
    for r in rs:
        if r["run_class"] != "excluded_infra":
            by.setdefault(r["scenario"], []).append(r["analyzer_recomendada"] == "correct")
    assert all(len(v) >= k for v in by.values())
    return sum(math.comb(sum(v), k) / math.comb(len(v), k) for v in by.values()) / len(by)


def jury_scores(cross):
    """nota do júri por tradução única: fração dos juízes cruzados com veredito favorável
    (falha do tradutor = desfavorável; execução sem maioria fica fora)."""
    acc = {}
    for r in cross:
        if r["run_class"] in ("excluded_no_majority", "excluded_infra"):
            continue
        acc.setdefault((r["translator"], r["scenario"], r["repetition"]), (r["vendor"], r["uc"], []))[2].append(
            r["run_class"] == "correct")
    return [(v, u, sum(x) / len(x)) for v, u, x in acc.values()]


def welch(a, b):
    """diferença de médias, IC de 95% e p de Welch."""
    t = stats.ttest_ind(a, b, equal_var=False)
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    va = sum((x - ma) ** 2 for x in a) / (len(a) - 1)
    vb = sum((x - mb) ** 2 for x in b) / (len(b) - 1)
    se = math.sqrt(va / len(a) + vb / len(b))
    d = ma - mb
    return d, d - 1.959964 * se, d + 1.959964 * se, t.pvalue


def jury_local(rs):
    """média sobre juízes da taxa end-to-end de cada juiz (cada juiz vê o mesmo conjunto de traduções)."""
    by_j = {}
    for r in rs:
        by_j.setdefault(r["judge"], []).append(r)
    rates = []
    for j, rr in by_j.items():
        k, n = jury_cloud(rr)
        rates.append(k / n)
    return sum(rates) / len(rates), min(rates), max(rates)


# ----------------------------------------------------------------------------------------------
def table_outcomes(cloud, onall):
    classes = [("correct", "Correct"), ("incorrect", "Semantically incorrect"),
               ("translator_failure", "Translator failure"),
               ("excluded_no_majority", "Excluded: no valid majority"),
               ("excluded_infra", "Excluded: infrastructure")]
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Execution outcomes under the LLM jury, after attributing pipeline failures to their origin "
           "(Section~\\ref{sec:local_setup}). Judge faults with a valid majority keep their verdict and are "
           "counted in the correct or incorrect rows. Counts are executions; on-premises, a translation is counted "
           "once for each of the six judge combinations of its translator (Table~\\ref{tab:local_translators} counts "
           "translator failures over unique translations).}",
           "\\label{tab:outcome_summary}", "\\setlength{\\tabcolsep}{4pt}",
           "\\begin{tabular}{lrr}", "\\toprule",
           "\\textbf{Outcome} & \\textbf{Cloud} & \\textbf{On-premises} \\\\", "\\midrule"]
    for cls, label in classes:
        a = sum(r["run_class"] == cls for r in cloud)
        b = sum(r["run_class"] == cls for r in onall)
        out.append(f"{label} & {a:,} & {b:,} \\\\")
        M(f"Out{key('cloud ' + cls)}", f"{a:,}")
        M(f"Out{key('onprem ' + cls)}", f"{b:,}")
    jfa = sum(r["judge_fault"] == "1" and r["run_class"] in ("correct", "incorrect") for r in cloud)
    jfb = sum(r["judge_fault"] == "1" and r["run_class"] in ("correct", "incorrect") for r in onall)
    M("OutCloudJudgeFaultValid", f"{jfa:,}")
    M("OutOnpremJudgeFaultValid", f"{jfb:,}")
    out += ["\\midrule", f"\\quad\\textit{{Judge faults (verdict kept)}} & {jfa:,} & {jfb:,} \\\\",
            f"Total & {len(cloud):,} & {len(onall):,} \\\\", "\\bottomrule", "\\end{tabular}", "\\end{table}"]
    (TABLES / "tab_outcome_summary.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    # detalhes das falhas de juiz na nuvem (haiku): 2 votos válidos x 1 voto válido
    split = sum(r["run_class"] == "excluded_no_majority" and sum(r[f"j{i}_verdict"] != "error" for i in (1, 2, 3)) == 2
                for r in cloud)
    single = sum(r["run_class"] == "excluded_no_majority" and sum(r[f"j{i}_verdict"] != "error" for i in (1, 2, 3)) == 1
                 for r in cloud)
    haiku = sum(r["j2_verdict"] == "error" for r in cloud)
    M("OutCloudHaikuFailedRuns", f"{haiku:,}")
    M("OutCloudNoMajSplit", str(split))
    M("OutCloudNoMajSingle", str(single))


def table_overall(cloud, cross, uniq):
    rows = []
    for label, kind, data in [("Cloud", "cloud", cloud),
                              ("Cloud, credit runs counted", "cloud_infra", cloud),
                              ("On-premises", "onprem", None)]:
        if kind == "onprem":
            jk, jn = jury_cloud(cross)
            sk, sn = jury_sem(cross)
            an = {p: (sum(r[f"analyzer_{p}"] == "correct" for r in uniq), len(uniq)) for p in POLS}
            nlabel = f"{len(uniq):,}$^\\dagger$"
        else:
            jk, jn = jury_cloud(data, with_infra=(kind == "cloud_infra"))
            sk, sn = jury_sem(data)
            if kind == "cloud_infra":
                an = {p: (sum(r[f"analyzer_{p}"] == "correct" for r in data), len(data)) for p in POLS}
            else:
                an = {p: analyzer(data, p) for p in POLS}
            nlabel = f"{an['recomendada'][1]:,}"
        rows.append((label, kind, nlabel, jk / jn, sk / sn, {p: k / n for p, (k, n) in an.items()}))
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           f"\\caption{{Overall end-to-end correctness per campaign and evaluator. Runs: executions in the "
           f"verifier's denominator; the cloud jury rates also exclude the executions without a valid majority "
           f"($n={jury_cloud(cloud)[1]}$ and ${jury_cloud(cloud, True)[1]}$). The jury's semantic rate "
           "excludes translator failures. $^\\dagger$Unique translations of the cross-model combinations; the "
           "on-premises jury rate is the mean over the five cross-model judges.}",
           "\\label{tab:overall}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrrrr}", "\\toprule",
           "\\textbf{Campaign} & \\textbf{Runs} & \\textbf{Jury} & \\textbf{Jury (sem.)} & \\textbf{Strict} & "
           "\\textbf{Recom.} & \\textbf{Lenient} \\\\", "\\midrule"]
    for label, kind, n, j, s, a in rows:
        out.append(f"{label} & {n} & {pct(j)} & {pct(s)} & {pct(a['strict'])} & {pct(a['recomendada'])} & "
                   f"{pct(a['lenient'])} \\\\")
        k = {"cloud": "Cloud", "cloud_infra": "CloudInfra", "onprem": "Onprem"}[kind]
        M(f"All{k}Jury", pct(j))
        M(f"All{k}JurySem", pct(s))
        for p in POLS:
            M(f"All{k}{key(p)}", pct(a[p]))
        if kind != "cloud_infra":
            M(f"All{k}GapRec", f"{100 * (j - a['recomendada']):.1f}")
            M(f"All{k}GapLen", f"{100 * (j - a['lenient']):.1f}")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_overall.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    # sensibilidade: júri local sem o deepseek-r1 (aprova toda CLI que avalia)
    jk, jn = jury_cloud([r for r in cross if r["judge"] != "deepseek-r1"])
    dk, dn = jury_cloud([r for r in cross if r["judge"] == "deepseek-r1"])
    rec = sum(r["analyzer_recomendada"] == "correct" for r in uniq) / len(uniq)
    M("AllOnpremJuryNoDeepseek", pct(jk / jn))
    M("AllOnpremGapRecNoDeepseek", f"{100 * (jk / jn - rec):.1f}")
    M("AllOnpremJuryDeepseekOnly", pct(dk / dn))


# ----------------------------------------------------------------------------------------------
def table_translators(cloud, cross, uniq):
    # uma coluna (corte de páginas): sem Corr./Runs, Sem. e JF, que o texto não cita; nome do grok abreviado
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Cloud campaign: end-to-end correctness by translator under the LLM jury and the deterministic "
           "verifier. TF: translator failures. Executions lost to the exhausted API credit are excluded; the footnote "
           "gives the rate with them counted. pass$^5$: share of scenarios in which five repetitions are all correct "
           "under the recommended policy (unbiased estimator). \\texttt{grok-4-1-fast}: "
           "\\texttt{grok-4-1-fast-reasoning}. Sorted by the recommended policy.}",
           "\\label{tab:translator_results}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrrrr}", "\\toprule",
           " & \\multicolumn{2}{c}{\\textbf{LLM jury}} & \\multicolumn{4}{c}{\\textbf{Verifier}} \\\\",
           "\\cmidrule(lr){2-3}\\cmidrule(lr){4-7}",
           "\\textbf{Translator} & \\textbf{Rate} & \\textbf{TF} & \\textbf{Strict} & \\textbf{Rec. (95\\% CI)} & "
           "\\textbf{pass$^5$} & \\textbf{Len.} \\\\", "\\midrule"]
    data = {}
    for t in CLOUD_ORDER:
        rs = [r for r in cloud if r["translator"] == t]
        jk, jn = jury_cloud(rs)
        sk, sn = jury_sem(rs)
        an = {p: analyzer(rs, p) for p in POLS}
        tf = sum(r["run_class"] == "translator_failure" for r in rs)
        jf = sum(r["judge_fault"] == "1" and r["run_class"] in ("correct", "incorrect") for r in rs)
        data[t] = (jk, jn, sk, sn, an, tf, jf, rs)
    for t in sorted(CLOUD_ORDER, key=lambda t: -data[t][4]["recomendada"][0] / data[t][4]["recomendada"][1]):
        jk, jn, sk, sn, an, tf, jf, rs = data[t]
        rk, rn = an["recomendada"]
        lo, hi = wilson(rk, rn)
        star = "$^*$" if any(r["run_class"] == "excluded_infra" for r in rs) else ""
        tname = t.replace("-reasoning", "")
        out.append(f"\\texttt{{{tname}}}{star} & {pct(jk / jn)} & {tf} & "
                   f"{pct(an['strict'][0] / an['strict'][1])} & {pct(rk / rn)} ({100 * lo:.1f}--{100 * hi:.1f}) & "
                   f"{pct(pass_hat(rs))} & {pct(an['lenient'][0] / an['lenient'][1])} \\\\")
        k = key(t)
        M(f"Tr{k}Jury", pct(jk / jn))
        M(f"Tr{k}JurySem", pct(sk / sn))
        for p in POLS:
            M(f"Tr{k}{key(p)}", pct(an[p][0] / an[p][1]))
        M(f"Tr{k}RecLo", f"{100 * lo:.1f}")
        M(f"Tr{k}RecHi", f"{100 * hi:.1f}")
    opus = [r for r in cloud if r["translator"] == "claude-opus-4-6"]
    ok, on = jury_cloud(opus, with_infra=True)
    M("TrClaudeOpusJuryInfra", pct(ok / on))
    M("TrClaudeOpusRecInfra", pct(sum(r["analyzer_recomendada"] == "correct" for r in opus) / len(opus)))
    out += ["\\bottomrule", "\\end{tabular}", "}",
            f"\\par\\smallskip{{\\footnotesize $^*$With the {sum(r['run_class'] == 'excluded_infra' for r in opus)} "
            f"runs lost to the exhausted credit counted as failures: jury {pct(ok / on)}, recommended "
            f"{macros['TrClaudeOpusRecInfra']}.\\par}}",
            "\\end{table}"]
    (TABLES / "tab_translator_results.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    # on-premises
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{On-premises campaign: correctness by translator. Jury: mean end-to-end rate over the five "
           "cross-model judges (range in parentheses; $n=750$ executions per translator). Verifier: unique "
           "translations ($n=150$ per translator), with translator failures (TF, counted over the unique "
           "translations) counted as incorrect. pass$^5$: as in Table~\\ref{tab:translator_results}. Sorted "
           "by the recommended policy.}",
           "\\label{tab:local_translators}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrrrr}", "\\toprule",
           "\\textbf{Translator} & \\textbf{Jury (range)} & \\textbf{TF} & "
           "\\textbf{Strict} & \\textbf{Rec. (95\\% CI)} & \\textbf{pass$^5$} & \\textbf{Len.} \\\\", "\\midrule"]
    ldata = {}
    for t in ONPREM_ORDER:
        rs = [r for r in cross if r["translator"] == t]
        us = [r for r in uniq if r["translator"] == t]
        jm, jlo, jhi = jury_local(rs)
        sk, sn = jury_sem(rs)
        an = {p: (sum(r[f"analyzer_{p}"] == "correct" for r in us), len(us)) for p in POLS}
        tf = sum(r["run_class"] == "translator_failure" for r in us)
        ldata[t] = (jm, jlo, jhi, sk / sn, an, tf)
    for t in sorted(ONPREM_ORDER, key=lambda t: -ldata[t][4]["recomendada"][0]):
        jm, jlo, jhi, sem, an, tf = ldata[t]
        rk, rn = an["recomendada"]
        lo, hi = wilson(rk, rn)
        out.append(f"\\texttt{{{t}}} & {pct(jm)} ({100 * jlo:.0f}--{100 * jhi:.0f}) & {tf} & "
                   f"{pct(an['strict'][0] / rn)} & {pct(rk / rn)} ({100 * lo:.1f}--{100 * hi:.1f}) & "
                   f"{pct(pass_hat([r for r in uniq if r['translator'] == t]))} & {pct(an['lenient'][0] / rn)} \\\\")
        k = key(t)
        M(f"Lt{k}Jury", pct(jm))
        M(f"Lt{k}JuryLo", f"{100 * jlo:.0f}")
        M(f"Lt{k}JuryHi", f"{100 * jhi:.0f}")
        for p in POLS:
            M(f"Lt{k}{key(p)}", pct(an[p][0] / rn))
        M(f"Lt{k}RecLo", f"{100 * lo:.1f}")
        M(f"Lt{k}RecHi", f"{100 * hi:.1f}")
        M(f"Lt{k}TF", str(tf))
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_local_translators.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    # gpt-oss x qwen3 e melhor local x pior nuvem
    a = ldata["gpt-oss"][4]
    b = ldata["qwen3"][4]
    for p in ("recomendada", "lenient"):
        d, lo, hi, pv = ztest(a[p][0], a[p][1], b[p][0], b[p][1])
        M(f"LtTopGap{key(p)}", f"{100 * d:.1f}")
        M(f"LtTopGap{key(p)}P", pm(pv))
    ck, cn = data["deepseek-chat"][4]["recomendada"]
    d, lo, hi, pv = ztest(a["recomendada"][0], a["recomendada"][1], ck, cn)
    M("CrossBestLocalVsWorstCloudP", pm(pv))
    return data, ldata


def fig_jury_vs_verifier(data, ldata):
    fig, axes = plt.subplots(1, 2, figsize=(7.2, 3.0), sharex=True)
    panels = [("(a) Cloud campaign", [(t, data[t][0] / data[t][1],
                                       {p: data[t][4][p][0] / data[t][4][p][1] for p in POLS},
                                       wilson(*data[t][4]["recomendada"])) for t in CLOUD_ORDER]),
              ("(b) On-premises campaign", [(t, ldata[t][0],
                                             {p: ldata[t][4][p][0] / ldata[t][4][p][1] for p in POLS},
                                             wilson(*ldata[t][4]["recomendada"]))
                                            for t in ONPREM_ORDER])]
    # cada avaliador numa linha levemente deslocada, para que marcadores iguais não se escondam
    off = {"jury": 0.24, "strict": 0.08, "recomendada": -0.08, "lenient": -0.24}
    markers = {"jury": "o", "strict": "s", "recomendada": "D", "lenient": "^"}
    labels = {"jury": "LLM jury", "strict": "Strict", "recomendada": "Recommended", "lenient": "Lenient"}
    for ax, (title, items) in zip(axes, panels):
        items = sorted(items, key=lambda x: x[2]["recomendada"])
        for y, (t, j, a, ci) in enumerate(items):
            vals = [j] + [a[p] for p in POLS]
            ax.plot([100 * min(vals), 100 * max(vals)], [y, y], color=GRID, lw=4, solid_capstyle="round", zorder=1)
            ax.plot([100 * ci[0], 100 * ci[1]], [y + off["recomendada"]] * 2, color=C_POL["recomendada"], lw=1.0,
                    zorder=2, label="Recommended, 95% CI" if y == 0 else None)
            ax.scatter([100 * j], [y + off["jury"]], marker=markers["jury"], s=30, color=C_JURY, zorder=3,
                       edgecolors="white", linewidths=0.8, label=labels["jury"] if y == 0 else None)
            for p in POLS:
                ax.scatter([100 * a[p]], [y + off[p]], marker=markers[p], s=26, color=C_POL[p], zorder=3,
                           edgecolors="white", linewidths=0.8, label=labels[p] if y == 0 else None)
        ax.set_yticks(range(len(items)))
        ax.set_yticklabels([t for t, *_ in items], fontsize=7.5, family="monospace", color=INK)
        ax.set_xlim(-4, 103)
        ax.set_title(title, fontsize=8.5, loc="left", color=INK)
        ax.tick_params(axis="x", labelsize=7.5, colors=MUTED)
        ax.tick_params(axis="y", length=0)
        ax.grid(axis="x", color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        for s in ("top", "right", "left"):
            ax.spines[s].set_visible(False)
        ax.spines["bottom"].set_color(GRID)
        ax.set_xlabel("End-to-end correctness (%)", fontsize=7.5, color=MUTED)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=5, frameon=False, fontsize=7.5, bbox_to_anchor=(0.5, -0.02))
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(FIGURES / "fig_jury_vs_verifier.pdf", bbox_inches="tight", metadata={"CreationDate": None})
    plt.close(fig)


def fig_quality_vs_reliability(data):
    fig, ax = plt.subplots(figsize=(3.4, 2.4))
    items = CLOUD_ORDER
    x = range(len(items))
    e2e = [100 * rate(*jury_cloud(data[t][7], with_infra=True)) for t in items]
    sem = [100 * data[t][2] / data[t][3] for t in items]
    w = 0.36
    ax.bar([i - w / 2 - 0.01 for i in x], sem, w, color=C_POL["strict"], label="Semantic (valid verdicts)")
    ax.bar([i + w / 2 + 0.01 for i in x], e2e, w, color=C_POL["recomendada"], label="End-to-end (all runs)")
    ax.set_xticks(list(x))
    ax.set_xticklabels([t.replace("-fast-reasoning", "") for t in items], fontsize=6.5, rotation=20, ha="right",
                       family="monospace")
    ax.set_ylim(0, 100)
    ax.set_ylabel("Jury correctness (%)", fontsize=7.5, color=MUTED)
    ax.tick_params(axis="y", labelsize=7, colors=MUTED)
    ax.grid(axis="y", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(fontsize=6.5, frameon=False, loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2)
    fig.tight_layout()
    fig.savefig(FIGURES / "fig_quality_vs_reliability.pdf", bbox_inches="tight", metadata={"CreationDate": None})
    plt.close(fig)


# ----------------------------------------------------------------------------------------------
def by_group(cloud, cross, uniq, field, groups, labeler, prefix):
    """linhas por fabricante ou caso de uso, nas duas campanhas."""
    res = {}
    for g in groups:
        rs = [r for r in cloud if r[field] == g]
        jk, jn = jury_cloud(rs)
        si = sum(r["run_class"] == "incorrect" for r in rs)
        tf = sum(r["run_class"] == "translator_failure" for r in rs)
        an = {p: analyzer(rs, p) for p in POLS}
        lr = [r for r in cross if r[field] == g]
        lu = [r for r in uniq if r[field] == g]
        ljk, ljn = jury_cloud(lr)
        lan = {p: (sum(r[f"analyzer_{p}"] == "correct" for r in lu), len(lu)) for p in POLS}
        res[g] = dict(jury=(jk, jn), si=si, tf=tf, an=an, ljury=(ljk, ljn), lan=lan)
        k = GROUP_KEY[g]
        M(f"{prefix}Cloud{k}Jury", pct(jk / jn))
        M(f"{prefix}Onprem{k}Jury", pct(ljk / ljn))
        for p in POLS:
            M(f"{prefix}Cloud{k}{key(p)}", pct(an[p][0] / an[p][1]))
            M(f"{prefix}Onprem{k}{key(p)}", pct(lan[p][0] / lan[p][1]))
    return res


def table_cloud_groups(res, groups, labeler, label, caption, fname):
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small", f"\\caption{{{caption}}}", f"\\label{{{label}}}",
           "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{", "\\begin{tabular}{lrrrrrr}", "\\toprule",
           " & \\multicolumn{3}{c}{\\textbf{LLM jury}} & \\multicolumn{3}{c}{\\textbf{Verifier}} \\\\",
           "\\cmidrule(lr){2-4}\\cmidrule(lr){5-7}",
           f"\\textbf{{{'Vendor' if 'vendor' in label else 'Use case'}}} & \\textbf{{Rate}} & \\textbf{{SI}} & "
           "\\textbf{TF} & \\textbf{Strict} & \\textbf{Recom.} & \\textbf{Lenient} \\\\", "\\midrule"]
    for g in groups:
        d = res[g]
        out.append(f"{labeler(g)} & {pct(d['jury'][0] / d['jury'][1])} & {d['si']} & {d['tf']} & "
                   + " & ".join(pct(d['an'][p][0] / d['an'][p][1]) for p in POLS) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / fname).write_text("\n".join(out) + "\n", encoding="utf-8")


def contrast_rows(pairs, getter, evaluators):
    rows = []
    for ev_label, ev in evaluators:
        for name, a, b in pairs:
            k1, n1 = getter(ev, a)
            k2, n2 = getter(ev, b)
            rows.append((ev_label, name) + ztest(k1, n1, k2, n2))
    return rows


def write_contrast_table(rows, label, caption, fname, two_groups=False, extra=None):
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small", f"\\caption{{{caption}}}", f"\\label{{{label}}}",
           "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{", "\\begin{tabular}{llrl}", "\\toprule",
           "\\textbf{Evaluator} & \\textbf{Contrast} & \\textbf{$\\Delta$ (p.p.)} & \\textbf{95\\% CI / $p$} \\\\",
           "\\midrule"]
    last = None
    for ev, name, d, lo, hi, p in rows:
        if last is not None and ev != last:
            out.append("\\midrule")
        out.append(f"{ev if ev != last else ''} & {name} & {fmt_d(d)} & [{fmt_d(lo)}, {fmt_d(hi)}] / {fmt_p(p)} \\\\")
        last = ev
    if extra:
        out += extra
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / fname).write_text("\n".join(out) + "\n", encoding="utf-8")


def macro_contrasts(rows, prefix):
    for ev, name, d, lo, hi, p in rows:
        k = prefix + key(ev) + key(name.replace(" vs ", " "))
        M(k + "D", f"{100 * d:.1f}".replace("-", "$-$"))
        M(k + "P", pm(p))


def vendors_and_ucs(cloud, cross, uniq):
    vres = by_group(cloud, cross, uniq, "vendor", VORDER, lambda v: VENDORS[v], "Vd")
    table_cloud_groups(vres, VORDER, lambda v: VENDORS[v], "tab:vendor_results",
                       "Cloud campaign: end-to-end correctness by vendor. SI: semantically incorrect; TF: translator "
                       "failures (jury view). Outage runs excluded.", "tab_vendor_results.tex")
    pairs = [("Cisco vs Huawei", "cisco", "huawei"), ("Arista vs Huawei", "arista", "huawei"),
             ("Cisco vs Arista", "cisco", "arista")]
    ev_cloud = [("Jury", "jury"), ("Recommended", "recomendada"), ("Lenient", "lenient"), ("Strict", "strict")]

    def g_cloud(ev, v):
        return vres[v]["jury"] if ev == "jury" else vres[v]["an"][ev]
    rows = contrast_rows(pairs, g_cloud, ev_cloud)
    write_contrast_table(rows, "tab:h1_contrasts", "Planned vendor contrasts for H1 in the cloud campaign "
                         "(two-proportion $z$-test, pooled variance; Wald 95\\% CI).", "tab_h1_contrasts.tex")
    macro_contrasts(rows, "HoneCloud")

    # on-premises: tabela por fabricante + contrastes (analisador)
    ev_local = [("Recommended", "recomendada"), ("Lenient", "lenient"), ("Strict", "strict")]
    js = jury_scores(cross)
    assert len(js) == 900
    jrows = [("Jury", name) + welch([x for v, _, x in js if v == a], [x for v, _, x in js if v == b])
             for name, a, b in pairs]
    lrows = jrows + contrast_rows(pairs, lambda ev, v: vres[v]["lan"][ev], ev_local)
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{On-premises campaign: correctness by vendor (jury: cross-model executions; verifier: "
           f"{len([r for r in uniq if r['vendor'] == 'cisco'])} unique translations per vendor) and H1 contrasts. "
           "Jury contrasts compare the mean per-translation approval share of the five cross-model judges "
           "(Welch $t$-test); verifier contrasts use the two-proportion $z$-test.}",
           "\\label{tab:local_vendor}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrr}", "\\toprule",
           "\\textbf{Vendor} & \\textbf{Jury} & \\textbf{Strict} & \\textbf{Recom.} & \\textbf{Lenient} \\\\", "\\midrule"]
    for v in VORDER:
        d = vres[v]
        out.append(f"{VENDORS[v]} & {pct(d['ljury'][0] / d['ljury'][1])} & "
                   + " & ".join(pct(d['lan'][p][0] / d['lan'][p][1]) for p in POLS) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\par\\medskip",
            "\\adjustbox{max width=\\linewidth}{", "\\begin{tabular}{lrl}", "\\toprule",
            "\\textbf{Contrast} & \\textbf{$\\Delta$ (p.p.)} & \\textbf{95\\% CI / $p$} \\\\", "\\midrule"]
    last = None
    for ev, name, d, lo, hi, p in lrows:
        if ev != last:
            out.append(f"\\multicolumn{{3}}{{l}}{{\\textit{{{'Jury (per translation)' if ev == 'Jury' else ev}}}}} \\\\")
        out.append(f"\\quad {name} & {fmt_d(d)} & [{fmt_d(lo)}, {fmt_d(hi)}] / {fmt_p(p)} \\\\")
        last = ev
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_local_vendor.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    macro_contrasts(lrows, "HoneOnprem")

    # casos de uso
    ures = by_group(cloud, cross, uniq, "uc", UC_ORDER, lambda u: UC_LABEL[u], "Uc")
    table_cloud_groups(ures, UC_ORDER, lambda u: UC_LABEL[u], "tab:uc_results",
                       "Cloud campaign: end-to-end correctness by use case. SI and TF refer to the jury view. "
                       "Outage runs excluded.", "tab_uc_results.tex")

    def l2svi(src, ev, grp):
        k = n = 0
        for u in grp:
            kk, nn = src[u]["jury"] if ev == "jury" else src[u]["an"][ev]
            k += kk
            n += nn
        return k, n
    h2 = []
    for ev_label, ev in ev_cloud:
        a = l2svi(ures, ev, L2)
        b = l2svi(ures, ev, SVI)
        h2.append((ev_label, a, b) + ztest(a[0], a[1], b[0], b[1]))
    # definição da versão de conferência: resultado publicado, sem as 150 execuções do claude-opus-4-6
    pub = {}
    conf_all = []
    for rd in CLOUD_RAW.iterdir():
        if rd.is_dir():
            m = json.loads((rd / "meta.json").read_text())
            r = json.loads((rd / "response.json").read_text())
            pub[m["run_name"]] = (r["summary"]["final_outcome"], m["profile_id"], m["scenario_id"].split("_")[1])
            conf_all.append((r["summary"]["final_outcome"], m["profile_id"], m["scenario_id"].split("_")[1],
                             m["scenario_id"].split("_")[0]))
    conf = [v for v in pub.values() if v[1] != "p02_anthropic"]
    a = (sum(o == "correct" for o, _, u in conf if u in L2), sum(u in L2 for _, _, u in conf))
    b = (sum(o == "correct" for o, _, u in conf if u in SVI), sum(u in SVI for _, _, u in conf))
    d, lo, hi, p = ztest(a[0], a[1], b[0], b[1])
    M("HtwoConfRuns", str(len(conf)))
    M("HtwoConfP", f"{p:.3f}")
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Planned contrast for H2 (Layer~2 vs SVI) in the cloud campaign.}", "\\label{tab:h2_contrasts}",
           "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{", "\\begin{tabular}{lrrrr}", "\\toprule",
           "\\textbf{Evaluator} & \\textbf{$\\hat{p}_{L2}$} & \\textbf{$\\hat{p}_{SVI}$} & "
           "\\textbf{$\\Delta$ p.p. (95\\% CI)} & \\textbf{$p$} \\\\", "\\midrule"]
    for ev_label, a, b, d, lo, hi, p in h2:
        out.append(f"{ev_label} & {a[0] / a[1]:.3f} & {b[0] / b[1]:.3f} & {fmt_d(d)} [{fmt_d(lo)}, {fmt_d(hi)}] & "
                   f"{fmt_p(p)} \\\\")
        k = "HtwoCloud" + key(ev_label)
        M(k + "D", f"{100 * d:.1f}".replace("-", "$-$"))
        M(k + "P", pm(p))
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_h2_contrasts.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    # on-premises por caso de uso + H2 (analisador)
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{On-premises campaign: correctness by use case (jury: cross-model executions; verifier: "
           f"{len([r for r in uniq if r['uc'] == 'uc1'])} unique translations per use case) and H2 contrasts "
           "(jury: mean per-translation approval share of the five cross-model judges, Welch $t$-test; "
           "verifier: two-proportion $z$-test).}",
           "\\label{tab:local_uc}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrr}", "\\toprule",
           "\\textbf{Use case} & \\textbf{Jury} & \\textbf{Strict} & \\textbf{Recom.} & \\textbf{Lenient} \\\\",
           "\\midrule"]
    for u in UC_ORDER:
        d = ures[u]
        out.append(f"{UC_LABEL[u]} & {pct(d['ljury'][0] / d['ljury'][1])} & "
                   + " & ".join(pct(d['lan'][p][0] / d['lan'][p][1]) for p in POLS) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\par\\medskip",
            "\\adjustbox{max width=\\linewidth}{", "\\begin{tabular}{lrrlr}", "\\toprule",
            "\\textbf{L2 vs SVI} & \\textbf{$\\hat{p}_{L2}$} & \\textbf{$\\hat{p}_{SVI}$} & "
            "\\textbf{$\\Delta$ p.p. (95\\% CI)} & \\textbf{$p$} \\\\", "\\midrule"]
    d, lo, hi, p = welch([x for _, u, x in js if u in L2], [x for _, u, x in js if u in SVI])
    ma = sum(x for _, u, x in js if u in L2) / sum(1 for _, u, _ in js if u in L2)
    mb = sum(x for _, u, x in js if u in SVI) / sum(1 for _, u, _ in js if u in SVI)
    out.append(f"Jury (per translation) & {ma:.3f} & {mb:.3f} & {fmt_d(d)} [{fmt_d(lo)}, {fmt_d(hi)}] & "
               f"{fmt_p(p)} \\\\")
    M("HtwoOnpremJuryD", f"{100 * d:.1f}".replace("-", "$-$"))
    M("HtwoOnpremJuryP", pm(p))
    for ev_label, ev in ev_local:
        a = (sum(ures[u]["lan"][ev][0] for u in L2), sum(ures[u]["lan"][ev][1] for u in L2))
        b = (sum(ures[u]["lan"][ev][0] for u in SVI), sum(ures[u]["lan"][ev][1] for u in SVI))
        d, lo, hi, p = ztest(a[0], a[1], b[0], b[1])
        out.append(f"{ev_label} & {a[0] / a[1]:.3f} & {b[0] / b[1]:.3f} & {fmt_d(d)} [{fmt_d(lo)}, {fmt_d(hi)}] & "
                   f"{fmt_p(p)} \\\\")
        k = "HtwoOnprem" + key(ev_label)
        M(k + "D", f"{100 * d:.1f}".replace("-", "$-$"))
        M(k + "P", pm(p))
    lj = (sum(ures[u]["ljury"][0] for u in L2) / sum(ures[u]["ljury"][1] for u in L2),
          sum(ures[u]["ljury"][0] for u in SVI) / sum(ures[u]["ljury"][1] for u in SVI))
    M("HtwoOnpremJuryLtwo", pct(lj[0]))
    M("HtwoOnpremJurySvi", pct(lj[1]))
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_local_uc.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    # amplitudes (recomendada): fabricante vs caso de uso
    for camp, src in (("Cloud", "an"), ("Onprem", "lan")):
        rv = [vres[v][src]["recomendada"][0] / vres[v][src]["recomendada"][1] for v in VORDER]
        ru = [ures[u][src]["recomendada"][0] / ures[u][src]["recomendada"][1] for u in UC_ORDER]
        M(f"Amp{camp}Vendor", f"{100 * (max(rv) - min(rv)):.1f}")
        M(f"Amp{camp}Uc", f"{100 * (max(ru) - min(ru)):.1f}")
        M(f"Amp{camp}Ratio", f"{(max(rv) - min(rv)) / (max(ru) - min(ru)):.1f}")
    jv = [vres[v]["jury"][0] / vres[v]["jury"][1] for v in VORDER]
    ju = [ures[u]["jury"][0] / ures[u]["jury"][1] for u in UC_ORDER]
    M("AmpCloudJuryVendor", f"{100 * (max(jv) - min(jv)):.1f}")
    M("AmpCloudJuryUc", f"{100 * (max(ju) - min(ju)):.1f}")
    M("AmpCloudJuryRatio", f"{(max(jv) - min(jv)) / (max(ju) - min(ju)):.1f}")
    cv = [sum(o == "correct" for o, _, u2, v2 in conf_all if v2 == v) / sum(v2 == v for *_, v2 in conf_all) for v in VORDER]
    cu = [sum(o == "correct" for o, _, u2, v2 in conf_all if u2 == u) / sum(u2 == u for _, _, u2, _ in conf_all)
          for u in UC_ORDER]
    M("AmpConfVendor", f"{100 * (max(cv) - min(cv)):.1f}")
    M("AmpConfUc", f"{100 * (max(cu) - min(cu)):.1f}")
    M("AmpConfRatio", f"{(max(cv) - min(cv)) / (max(cu) - min(cu)):.1f}")
    return vres, ures



def deviance_share(cloud, cross, uniq):
    """parcela da deviance explicada por fabricante e por caso de uso (R2 de McFadden de um modelo logístico com um
    só fator; com um fator categórico, as probabilidades ajustadas são as taxas de cada grupo). Não depende do
    número de níveis como a razão de amplitudes (revisão de 21/11, apontamento 29)."""
    import math

    def dev(ys, groups):
        tot = 0.0
        for g in set(groups):
            sel = [y for y, gg in zip(ys, groups) if gg == g]
            p = sum(sel) / len(sel)
            for y in sel:
                q = p if y else 1 - p
                tot += -2 * math.log(q) if q > 0 else 0.0
        return tot

    sets = {"Cloud": {ev: [r for r in cloud if (r["run_class"] not in ("excluded_infra", "excluded_no_majority")
                                                if ev == "jury" else r["run_class"] != "excluded_infra")]
                      for ev in ("jury", "recomendada")},
            "Onprem": {"jury": [r for r in cross if r["run_class"] != "excluded_no_majority"],
                       "recomendada": uniq}}
    for camp, d in sets.items():
        for ev, rs in d.items():
            ys = [int((r["run_class"] == "correct") if ev == "jury" else (r[f"analyzer_{ev}"] == "correct"))
                  for r in rs]
            d0 = dev(ys, [0] * len(ys))
            ev_k = "Jury" if ev == "jury" else "Rec"
            for fac, fk_ in (("vendor", "Vendor"), ("uc", "Uc")):
                M(f"Dev{camp}{ev_k}{fk_}", f"{100 * (1 - dev(ys, [r[fac] for r in rs]) / d0):.1f}\\%")


def huawei_without_deepseek(cloud):
    """nuvem: fabricante sob o júri e a lenient sem o deepseek-chat, e quantos tradutores não vão melhor no Cisco
    que no Huawei sob a recomendada (parecer do Dionatan, item 4)."""
    rs = [r for r in cloud if r["translator"] != "deepseek-chat"]
    for v in VORDER:
        for ev, f in (("Jury", lambda x: jury_cloud(x)), ("Len", lambda x: analyzer(x, "lenient"))):
            k, n = f([r for r in rs if r["vendor"] == v])
            M(f"VdNoDs{key(v)}{ev}", pct(k / n))
    trs = sorted({r["translator"] for r in cloud})
    worse = 0
    for t in trs:
        c = analyzer([r for r in cloud if r["translator"] == t and r["vendor"] == "cisco"], "recomendada")
        h = analyzer([r for r in cloud if r["translator"] == t and r["vendor"] == "huawei"], "recomendada")
        worse += c[0] / c[1] <= h[0] / h[1]
    M("VdCiscoNotBetterRec", str(worse))
    M("VdCloudTranslators", str(len(trs)))


def rates_table(res, groups, labeler, head, caption, labels, fname):
    """tabela de uma coluna só com as taxas, nuvem e on-premises em dois blocos (corte de páginas: os contrastes
    completos ficam na versão _full, para o repositório)."""
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small", f"\\caption{{{caption}}}"]
    out += [f"\\label{{{l}}}" for l in labels]
    out += ["\\setlength{\\tabcolsep}{4pt}", "\\adjustbox{max width=\\linewidth}{",
            "\\begin{tabular}{lrrrr}", "\\toprule",
            f"\\textbf{{{head}}} & \\textbf{{Jury}} & \\textbf{{Strict}} & \\textbf{{Recom.}} & \\textbf{{Lenient}} \\\\",
            "\\midrule", "\\multicolumn{5}{l}{\\textit{(a) Cloud campaign}} \\\\"]
    for g in groups:
        d = res[g]
        out.append(f"{labeler(g)} & {pct(d['jury'][0] / d['jury'][1])} & "
                   + " & ".join(pct(d['an'][p][0] / d['an'][p][1]) for p in POLS) + " \\\\")
    out += ["\\midrule", "\\multicolumn{5}{l}{\\textit{(b) On-premises campaign}} \\\\"]
    for g in groups:
        d = res[g]
        out.append(f"{labeler(g)} & {pct(d['ljury'][0] / d['ljury'][1])} & "
                   + " & ".join(pct(d['lan'][p][0] / d['lan'][p][1]) for p in POLS) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / fname).write_text("\n".join(out) + "\n", encoding="utf-8")


def compose_panels(parts, caption, labels, fname):
    """junta tabelas geradas em uma table* com dois painéis lado a lado: (a) nuvem, (b) on-premises.
    parts = [[arquivos do painel a], [arquivos do painel b]]; os arquivos de origem são apagados."""
    def body(f):
        lines = (TABLES / f).read_text(encoding="utf-8").split("\n")
        keep = [l for l in lines if l and not l.startswith("%") and not l.startswith("\\begin{table}")
                and not l.startswith("\\end{table}") and not l.startswith("\\caption") and not l.startswith("\\label")
                and l not in ("\\centering", "\\small")]
        (TABLES / f).unlink()
        return keep
    out = ["% Gerado por analysis/08_correctness.py. Não editar à mão.",
           "\\begin{table*}[!t]", "\\centering", "\\small", f"\\caption{{{caption}}}"]
    out += [f"\\label{{{l}}}" for l in labels]
    for i, (tag, files) in enumerate(zip(("(a) Cloud campaign", "(b) On-premises campaign"), parts)):
        out += ["\\begin{minipage}[t]{0.485\\textwidth}", "\\centering", f"\\textit{{{tag}}}\\par\\smallskip"]
        for k, f in enumerate(files):
            if k:
                out.append("\\par\\medskip")
            out += body(f)
        out.append("\\end{minipage}")
        if i == 0:
            out.append("\\hfill")
    out.append("\\end{table*}")
    (TABLES / fname).write_text("\n".join(out) + "\n", encoding="utf-8")

def fig_heatmaps(cloud, cross, uniq):
    cmap = LinearSegmentedColormap.from_list("blue", ["#f3f7fd", "#9cc0ef", "#2a78d6", "#123f7a"])
    # grade 2x2 para caber numa coluna (corte de páginas)
    fig, axes = plt.subplots(2, 2, figsize=(3.5, 3.9), gridspec_kw={"height_ratios": [5, 6]})
    axes = axes.flatten()
    vlab = ["NX-OS", "EOS", "VRP"]

    def cell(rs, ev):
        if ev == "jury":
            k, n = jury_cloud(rs)
        else:
            den = [r for r in rs if r["run_class"] != "excluded_infra"]
            k, n = sum(r["analyzer_recomendada"] == "correct" for r in den), len(den)
        return k / n if n else float("nan")
    panels = [("(a) Cloud, jury", cloud, "jury", CLOUD_ORDER), ("(b) Cloud, recommended", cloud, "rec", CLOUD_ORDER),
              ("(c) On-prem., jury", cross, "jury", ONPREM_ORDER), ("(d) On-prem., recommended", uniq, "rec",
                                                                   ONPREM_ORDER)]
    for ax, (title, rs, ev, order) in zip(axes, panels):
        mat = [[cell([r for r in rs if r["translator"] == t and r["vendor"] == v], ev) for v in VORDER] for t in order]
        camp = "Cloud" if rs is cloud else "Onprem"
        for t, row in zip(order, mat):
            for v, x in zip(VORDER, row):
                M(f"Hm{camp}{'Jury' if ev == 'jury' else 'Rec'}{key(t)}{GROUP_KEY[v]}", f"{100 * x:.0f}\\%")
        if ev == "rec":
            src = [r for r in rs if r["run_class"] != "excluded_infra"]
            for t in order:
                for v in VORDER:
                    rr = [r for r in src if r["translator"] == t and r["vendor"] == v]
                    M(f"Hm{camp}Len{key(t)}{GROUP_KEY[v]}",
                      f"{100 * sum(r['analyzer_lenient'] == 'correct' for r in rr) / len(rr):.0f}\\%")
        ax.pcolormesh([[100 * x for x in row] for row in mat], cmap=cmap, vmin=0, vmax=100,
                      edgecolors="white", linewidth=1.5)
        ax.invert_yaxis()
        for i, row in enumerate(mat):
            for j, x in enumerate(row):
                ax.text(j + 0.5, i + 0.5, f"{100 * x:.0f}", ha="center", va="center", fontsize=6.5,
                        color="white" if x > 0.55 else INK)
        ax.set_xticks([0.5, 1.5, 2.5])
        ax.set_xticklabels(vlab, fontsize=6.5, color=MUTED)
        ax.set_yticks([i + 0.5 for i in range(len(order))])
        ax.set_yticklabels([t.replace("-fast-reasoning", "") for t in order], fontsize=6.3, family="monospace")
        if title.startswith("(b)") or title.startswith("(d)"):
            ax.set_yticklabels([])
        ax.tick_params(length=0)
        for s in ax.spines.values():
            s.set_visible(False)
        ax.set_title(title, fontsize=7.0, loc="left", color=INK)
    fig.tight_layout(w_pad=0.4, h_pad=0.8)
    fig.savefig(FIGURES / "fig_heatmaps.pdf", bbox_inches="tight", metadata={"CreationDate": None})
    plt.close(fig)


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    cloud, cross, onall, uniq = load()
    table_outcomes(cloud, onall)
    table_overall(cloud, cross, uniq)
    data, ldata = table_translators(cloud, cross, uniq)
    fig_jury_vs_verifier(data, ldata)
    fig_quality_vs_reliability(data)
    vres, ures = vendors_and_ucs(cloud, cross, uniq)
    fig_heatmaps(cloud, cross, uniq)
    huawei_without_deepseek(cloud)
    deviance_share(cloud, cross, uniq)
    compose_panels([["tab_vendor_results.tex", "tab_h1_contrasts.tex"], ["tab_local_vendor.tex"]],
                   "Correctness by vendor and planned H1 contrasts. (a) Cloud campaign: end-to-end correctness "
                   "(SI: semantically incorrect; TF: translator failures; jury view; runs lost to the exhausted API credit excluded) and contrasts "
                   "with the two-proportion $z$-test (pooled variance; Wald 95\\% CI). (b) On-premises campaign: jury over "
                   "the cross-model executions and verifier over the unique translations; jury contrasts compare the mean "
                   "per-translation approval share of the five cross-model judges (Welch $t$-test).",
                   ["tab:vendor_full"], "tab_vendor_full.tex")
    rates_table(vres, VORDER, lambda v: VENDORS[v], "Vendor",
                "End-to-end correctness by vendor: (a) cloud campaign, runs lost to the exhausted API credit "
                "excluded; (b) on-premises campaign, jury over the cross-model executions (mean of the five "
                "cross-model judges) and verifier over the unique translations. The full H1 contrasts are in the "
                "artifact repository.", ["tab:vendor_results", "tab:local_vendor", "tab:h1_contrasts"], "tab_vendor.tex")
    compose_panels([["tab_uc_results.tex", "tab_h2_contrasts.tex"], ["tab_local_uc.tex"]],
                   "Correctness by use case and planned H2 contrast (Layer~2 vs SVI). (a) Cloud campaign: end-to-end "
                   "correctness (SI and TF refer to the jury view; runs lost to the exhausted API credit excluded) and contrasts with the "
                   "two-proportion $z$-test. (b) On-premises campaign: jury over the cross-model executions and verifier "
                   "over the unique translations; the jury contrast compares the mean per-translation approval share of "
                   "the five cross-model judges (Welch $t$-test).",
                   ["tab:usecase_full"], "tab_usecase_full.tex")
    rates_table(ures, UC_ORDER, lambda u: UC_LABEL[u], "Use case",
                "End-to-end correctness by use case: (a) cloud campaign, runs lost to the exhausted API credit "
                "excluded; (b) on-premises campaign, jury over the cross-model executions (mean of the five "
                "cross-model judges) and verifier over the unique translations. The full H2 contrasts are in the "
                "artifact repository.", ["tab:uc_results", "tab:local_uc", "tab:h2_contrasts"], "tab_usecase.tex")
    with open(TABLES / "macros_correctness.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/08_correctness.py. Não editar à mão.\n")
        for k, v in macros.items():
            assert k.isalpha(), k
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    print(f"{len(macros)} macros")
    for k, v in macros.items():
        print(f"{k:38s} {v}")


if __name__ == "__main__":
    main()
