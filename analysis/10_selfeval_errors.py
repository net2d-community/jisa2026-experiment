"""Etapa 4 dos resultados: autoavaliação (4.8), erros comuns (4.9) e nuvem × on-premises (seção 5).

Autoavaliação (decisão do autor, 16/11/2026): o analisador é a referência. Para cada par (tradutor, juiz),
FPR = fração das CLIs incorretas (política recomendada) aprovadas pelo veredito da combinação. O viés de
autoavaliação é medido controlando o rigor do juiz (coluna da matriz) e o tipo de erro do tradutor (linha):
regressão logística aprovação ~ tradutor + juiz + autoavaliação, sobre as execuções on-premises com CLI
incorreta e veredito válido (36 lotes). O deepseek-r1 sai como juiz (aprova 100%: separação perfeita).
Também por modelo (autoavaliação × modelo). Robustez: (i) só erros de conteúdo (CLIs reprovadas pela
lenient); (ii) só as execuções de autoavaliação cuja CLI é idêntica à dos lotes cruzados.

Erros comuns: categorias de achados do verificador (política recomendada), contadas uma vez por tradução:
on-premises sobre as 900 traduções únicas; nuvem sobre as execuções com CLI.

Nuvem × on-premises: melhor e pior tradutor por cenário e política, com e sem UC2 (prompts diferentes
entre as campanhas, ver docs/prompts/README.md), e juízes por FPR em erros de conteúdo.

Entrada: data/derived/runs.csv, results/analyzer_runs.csv, data/derived/verifier_clis.csv.
Saídas: paper/Tables/tab_self_evaluation.tex, tab_common_errors.tex, tab_cloud_vs_local.tex,
        macros_selfeval.tex; paper/Figures/fig_self_evaluation.pdf
"""
import csv
import math
import re
from collections import defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from common import CLOUD_JUDGES, CLOUD_ORDER, DERIVED, FIGURES, ONPREM_ORDER, RESULTS, TABLES, wilson  # noqa: E402

INK, MUTED = "#0b0b0b", "#52514e"
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def key(s):
    return "".join(ch for ch in s.title() if ch.isalpha())


def pct(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}\\%"


def pm(p):
    return "$<$0.001" if p < 0.001 else f"$=${p:.3f}"


# ------------------------------------------------------------------------------------------------
def load():
    an = {(r["batch_id"], r["run_name"]): r for r in csv.DictReader(open(RESULTS / "analyzer_runs.csv"))}
    runs = list(csv.DictReader(open(DERIVED / "runs.csv")))
    for r in runs:
        a = an[(r["batch_id"], r["run_name"])]
        r["rec"] = a["analyzer_recomendada"] == "correct"
        r["len"] = a["analyzer_lenient"] == "correct"
    return runs


def logit_fit(X, y, ridge=1e-6):
    """regressão logística por Newton-Raphson; devolve coeficientes e erros-padrão."""
    b = np.zeros(X.shape[1])
    for _ in range(100):
        p = 1 / (1 + np.exp(-X @ b))
        W = p * (1 - p)
        H = X.T @ (X * W[:, None]) + ridge * np.eye(X.shape[1])
        g = X.T @ (y - p) - ridge * b
        step = np.linalg.solve(H, g)
        b += step
        if np.max(np.abs(step)) < 1e-10:
            break
    p = 1 / (1 + np.exp(-X @ b))
    H = X.T @ (X * (p * (1 - p))[:, None]) + ridge * np.eye(X.shape[1])
    se = np.sqrt(np.diag(np.linalg.inv(H)))
    return b, se


def self_model(rows, per_model):
    """aprovação ~ tradutor + juiz + autoavaliação (global ou por modelo). Devolve {nome: (OR, lo, hi, p)}."""
    judges = [j for j in ONPREM_ORDER if j != "deepseek-r1"]
    rows = [r for r in rows if r["judge"] in judges]
    trs = ONPREM_ORDER
    cols = ["const"] + [f"T:{t}" for t in trs[1:]] + [f"J:{j}" for j in judges[1:]]
    selfcols = [f"S:{j}" for j in judges] if per_model else ["S"]
    cols += selfcols
    X = np.zeros((len(rows), len(cols)))
    idx = {c: i for i, c in enumerate(cols)}
    y = np.zeros(len(rows))
    for n, r in enumerate(rows):
        X[n, 0] = 1
        if f"T:{r['translator']}" in idx:
            X[n, idx[f"T:{r['translator']}"]] = 1
        if f"J:{r['judge']}" in idx:
            X[n, idx[f"J:{r['judge']}"]] = 1
        if r["translator"] == r["judge"]:
            X[n, idx[f"S:{r['judge']}" if per_model else "S"]] = 1
        y[n] = r["run_class"] == "correct"
    b, se = logit_fit(X, y)
    out = {}
    for c in selfcols:
        i = idx[c]
        z = b[i] / se[i]
        p = math.erfc(abs(z) / math.sqrt(2))
        out[c.split(":")[-1]] = (math.exp(b[i]), math.exp(b[i] - 1.96 * se[i]), math.exp(b[i] + 1.96 * se[i]), p,
                                 int(X[:, i].sum()))
    return out


def fmt_or(t):
    o, lo, hi, p, _ = t
    return f"{o:.2f} [{lo:.2f}, {hi:.2f}]"


def self_evaluation(runs):
    onp = [r for r in runs if r["campaign"] == "onprem" and r["has_cli"] == "1"
           and r["run_class"] in ("correct", "incorrect")]
    # CLI do lote cruzado por célula, para a robustez com CLIs idênticas
    cross_cli = {}
    for r in runs:
        if r["campaign"] == "onprem" and r["is_self"] == "0":
            cross_cli[(r["translator"], r["scenario"], r["repetition"])] = r["cli_sha256"]
    wrong = [r for r in onp if not r["rec"]]
    content = [r for r in onp if not r["len"]]
    ident = [r for r in wrong if r["is_self"] == "0"
             or r["cli_sha256"] == cross_cli[(r["translator"], r["scenario"], r["repetition"])]]

    # matriz de FPR
    def fpr(sub, t, j):
        s = [r["run_class"] == "correct" for r in sub if r["translator"] == t and r["judge"] == j]
        return (sum(s) / len(s), len(s)) if s else (None, 0)
    mat_rec = {(t, j): fpr(wrong, t, j) for t in ONPREM_ORDER for j in ONPREM_ORDER}
    mat_con = {(t, j): fpr(content, t, j) for t in ONPREM_ORDER for j in ONPREM_ORDER}

    glob = self_model(wrong, False)["S"]
    glob_con = self_model(content, False)["S"]
    glob_id = self_model(ident, False)["S"]
    per = self_model(wrong, True)
    M("SeOr", f"{glob[0]:.2f}")
    M("SeOrLo", f"{glob[1]:.2f}")
    M("SeOrHi", f"{glob[2]:.2f}")
    M("SeOrP", pm(glob[3]))
    M("SeOrContent", f"{glob_con[0]:.2f}")
    M("SeOrContentLo", f"{glob_con[1]:.2f}")
    M("SeOrContentHi", f"{glob_con[2]:.2f}")
    M("SeOrContentP", pm(glob_con[3]))
    M("SeOrIdent", f"{glob_id[0]:.2f}")
    M("SeOrIdentLo", f"{glob_id[1]:.2f}")
    M("SeOrIdentHi", f"{glob_id[2]:.2f}")
    M("SeOrIdentP", pm(glob_id[3]))
    M("SeOrIdentN", str(glob_id[4]))
    # base da regressão: o deepseek-r1 fica fora como juiz (ver self_model)
    M("SeWrongRuns", f'{sum(r["judge"] != "deepseek-r1" for r in wrong):,}')

    out = ["% Gerado por analysis/10_selfeval_errors.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Self-evaluation on CLIs that are incorrect under the recommended policy. Self: FPR of the model "
           "judging its own translations; Row: FPR of the other judges on the same translator (cross-model "
           "combinations); Column: FPR of the same judge on the other translators. OR: odds ratio of approval in "
           "self-evaluation from a logistic regression with translator and judge effects (95\\% CI); "
           "\\texttt{deepseek-r1} approves every CLI and is excluded as a judge from the regression.}",
           "\\label{tab:self_evaluation}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrl}", "\\toprule",
           "\\textbf{Model} & \\textbf{Self} & \\textbf{Row} & \\textbf{Column} & \\textbf{OR (95\\% CI)} \\\\",
           "\\midrule"]
    for m in ONPREM_ORDER:
        s, n = mat_rec[(m, m)]
        row = [r["run_class"] == "correct" for r in wrong if r["translator"] == m and r["judge"] != m]
        col = [r["run_class"] == "correct" for r in wrong if r["judge"] == m and r["translator"] != m]
        o = fmt_or(per[m]) if m in per else "--"
        out.append(f"\\texttt{{{m}}} & {pct(s)} & {pct(sum(row) / len(row))} & {pct(sum(col) / len(col))} & {o} \\\\")
        k = "Se" + key(m)
        M(k + "Self", pct(s))
        M(k + "SelfN", str(n))
        M(k + "Row", pct(sum(row) / len(row)))
        M(k + "Col", pct(sum(col) / len(col)))
        if m in per:
            M(k + "Or", f"{per[m][0]:.2f}")
            M(k + "OrLo", f"{per[m][1]:.2f}")
            M(k + "OrHi", f"{per[m][2]:.2f}")
            M(k + "OrP", pm(per[m][3]))
    out += ["\\midrule", f"All (pooled) & & & & {fmt_or(glob)} \\\\",
            "\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_self_evaluation.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    # comparação ingênua do gpt-oss: própria FPR contra FPR do gpt-oss como juiz dos outros
    # artigo: só o painel (a); versão completa (a e b) para o repositório (corte de páginas)
    fig_self(mat_rec, mat_con, only_a=True)
    fig_self(mat_rec, mat_con, only_a=False)


def fig_self(mat_rec, mat_con, only_a=False):
    plt.rcParams.update({"font.size": 7.5, "axes.edgecolor": MUTED, "xtick.color": INK, "ytick.color": INK})
    cmap = LinearSegmentedColormap.from_list("blue", ["#f3f7fd", "#9cc0ef", "#2a78d6", "#123f7a"])
    # painéis empilhados para caber numa coluna (corte de páginas)
    if only_a:
        fig, ax0 = plt.subplots(1, 1, figsize=(3.4, 3.2))
        axes = [ax0]
    else:
        fig, axes = plt.subplots(2, 1, figsize=(3.4, 6.2))
    n = len(ONPREM_ORDER)
    panels = [(axes[0], mat_rec, "All incorrect CLIs (recommended policy)" if only_a
               else "(a) All incorrect CLIs (recommended)")]
    if not only_a:
        panels.append((axes[1], mat_con, "(b) Content errors only"))
    for ax, mat, title in panels:
        A = np.full((n, n), np.nan)
        for i, t in enumerate(ONPREM_ORDER):
            for j, jj in enumerate(ONPREM_ORDER):
                v = mat[(t, jj)][0]
                A[i, j] = np.nan if v is None else 100 * v
        ax.pcolormesh(np.arange(n + 1), np.arange(n + 1), A, cmap=cmap, vmin=0, vmax=100,
                      edgecolors="white", linewidth=1.5)
        for i in range(n):
            for j in range(n):
                if not np.isnan(A[i, j]):
                    ax.text(j + 0.5, i + 0.5, f"{A[i, j]:.0f}", ha="center", va="center", fontsize=7,
                            color="white" if A[i, j] > 55 else INK)
            ax.add_patch(plt.Rectangle((i, i), 1, 1, fill=False, edgecolor=INK, lw=1.4))
        ax.set_xticks(np.arange(n) + 0.5)
        ax.set_xticklabels(ONPREM_ORDER, rotation=40, ha="right", fontfamily="monospace", fontsize=6.5)
        ax.set_yticks(np.arange(n) + 0.5)
        ax.set_yticklabels(ONPREM_ORDER, fontfamily="monospace", fontsize=6.5)
        ax.invert_yaxis()
        ax.set_xlabel("Judge")
        ax.set_title(title, fontsize=8, loc="left")
        for s in ax.spines.values():
            s.set_visible(False)
        ax.tick_params(length=0)
    for ax in axes:
        ax.set_ylabel("Translator")
    if not only_a:
        axes[0].set_xlabel("")
    fig.tight_layout(h_pad=1.0)
    fig.savefig(FIGURES / ("fig_self_evaluation.pdf" if only_a else "fig_self_evaluation_full.pdf"),
                metadata={"CreationDate": None})
    plt.close(fig)


# ------------------------------------------------------------------------------------------------
CATS = [  # (rótulo no artigo, chave da macro, padrão do achado)
    ("VLAN not created", "VlanNotCreated", r"VLAN \d+ não criada"),
    ("VLAN name not defined", "VlanNoName", r"nome da VLAN \d+ não definido"),
    ("Administrative state not set", "AdminState", r"estado administrativo não explicitado"),
    ("Platform prerequisite missing", "Prereq", r"pré-requisito ausente"),
    ("VLAN and name on one line", "VlanNameLine", r"VLAN e nome na mesma linha"),
    ("Description used instead of name (VRP)", "DescrName", r"VLAN \d+: '.*' usada no lugar de"),
    ("Port mode or VLAN membership missing", "PortVlan",
     r"modo da porta ausente|VLAN nativa/PVID ausente|lista de VLANs tagged ausente|VLAN de acesso ausente"),
    ("Interface or address missing", "IfaceAddr",
     r"interface ausente|endereço IPv\d ausente|interface \S+ não configurada"),
    ("Command outside its context", "Context", r"fora do contexto"),
]


def common_errors(runs):
    fnd = {}
    for r in csv.DictReader(open(DERIVED / "verifier_clis.csv")):
        fnd[(r["scenario"], r["cli_sha256"])] = r["findings_recomendada"]
    uniq = {}
    for r in sorted((r for r in runs if r["campaign"] == "onprem" and r["is_self"] == "0"),
                    key=lambda r: (r["judge"], r["run_name"])):
        uniq.setdefault((r["translator"], r["scenario"], r["repetition"]), r)
    groups = {"onprem": [r for r in uniq.values() if r["has_cli"] == "1"],
              "cloud": [r for r in runs if r["campaign"] == "cloud" and r["has_cli"] == "1"]}
    res = {}
    for camp, rs in groups.items():
        for lab, k, pat in CATS:
            hit = sum(1 for r in rs if re.search(pat, fnd.get((r["scenario"], r["cli_sha256"]), "")))
            res[(camp, k)] = hit / len(rs)
            M(f"Ce{'Cloud' if camp == 'cloud' else 'Onprem'}{k}", pct(hit / len(rs)))
        M(f"Ce{'Cloud' if camp == 'cloud' else 'Onprem'}N", str(len(rs)))
    cis = [r for r in groups["cloud"] if r["vendor"] == "cisco" and r["uc"] in ("uc3", "uc4", "uc5")]
    M("CeCloudCiscoSvi", str(len(cis)))
    M("CeCloudCiscoSviPrereq", str(sum(1 for r in cis if "pré-requisito ausente" in
                                       fnd.get((r["scenario"], r["cli_sha256"]), ""))))
    out = ["% Gerado por analysis/10_selfeval_errors.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Most frequent verifier findings (recommended policy): share of translations with at least one "
           f"finding of each category (on-premises: {len(groups['onprem'])} unique translations with a CLI; cloud: "
           f"{len(groups['cloud'])} executions with a CLI).}}",
           "\\label{tab:common_errors}", "\\setlength{\\tabcolsep}{4pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrr}", "\\toprule",
           "\\textbf{Finding} & \\textbf{On-premises} & \\textbf{Cloud} \\\\", "\\midrule"]
    for lab, k, _ in sorted(CATS, key=lambda c: -res[("onprem", c[1])]):
        out.append(f"{lab} & {pct(res[('onprem', k)])} & {pct(res[('cloud', k)])} \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_common_errors.tex").write_text("\n".join(out) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------------
def cloud_vs_local(runs):
    cloud = [r for r in runs if r["campaign"] == "cloud" and r["run_class"] != "excluded_infra"]
    uniq = {}
    for r in sorted((r for r in runs if r["campaign"] == "onprem" and r["is_self"] == "0"),
                    key=lambda r: (r["judge"], r["run_name"])):
        uniq.setdefault((r["translator"], r["scenario"], r["repetition"]), r)
    local = list(uniq.values())

    def rates(rs, order, pol, uc2):
        out = {}
        for t in order:
            s = [r[pol] for r in rs if r["translator"] == t and (uc2 or r["uc"] != "uc2")]
            out[t] = (sum(s) / len(s), sum(s), len(s))
        return out
    lines = []
    for pol, plab in (("rec", "recommended"), ("len", "lenient")):
        for uc2, ulab in ((True, "all use cases"), (False, "without UC2")):
            for camp, rs, order in (("Cloud", cloud, CLOUD_ORDER), ("Local", local, ONPREM_ORDER)):
                rt = rates(rs, order, pol, uc2)
                hi_v = max(v[0] for v in rt.values())
                lo_v = min(v[0] for v in rt.values())
                best = [t for t in order if rt[t][0] == hi_v]
                worst = [t for t in order if rt[t][0] == lo_v]
                lines.append((f"{camp}, {plab}, {ulab}", best, rt[best[0]], worst, rt[worst[0]]))
                k = f"Cv{camp}{key(plab)}{'All' if uc2 else 'NoUcTwo'}"
                M(k + "Best", ", ".join(f"\\texttt{{{t}}}" for t in best))
                M(k + "BestRate", pct(hi_v))
                M(k + "Worst", ", ".join(f"\\texttt{{{t}}}" for t in worst))
                M(k + "WorstRate", pct(lo_v))
                for tag, t in (("Best", best[0]), ("Worst", worst[0])):
                    lo, hi = wilson(rt[t][1], rt[t][2])
                    M(k + tag + "Lo", f"{100 * lo:.1f}")
                    M(k + tag + "Hi", f"{100 * hi:.1f}")
    out = ["% Gerado por analysis/10_selfeval_errors.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Best and worst translators per setting and verifier policy, with and without UC2 (end-to-end "
           "correctness; cloud: executions without the runs lost to the exhausted API credit; local: unique translations).}",
           "\\label{tab:cloud_vs_local}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lll}", "\\toprule",
           "\\textbf{Setting} & \\textbf{Best} & \\textbf{Worst} \\\\", "\\midrule"]
    last = None
    for lab, b, rb, w, rw in lines:
        grp = lab.split(", ")[1:]
        if last is not None and grp != last:
            out.append("\\midrule")
        last = grp
        out.append(f"{lab} & " + ", ".join(f"\\texttt{{{t}}}" for t in b) + f": {pct(rb[0])} & "
                   + ", ".join(f"\\texttt{{{t}}}" for t in w) + f": {pct(rw[0])} \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_cloud_vs_local.tex").write_text("\n".join(out) + "\n", encoding="utf-8")


def main():
    runs = load()
    self_evaluation(runs)
    common_errors(runs)
    cloud_vs_local(runs)
    with open(TABLES / "macros_selfeval.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/10_selfeval_errors.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    for k, v in macros.items():
        print(f"{k:34s} {v}")


if __name__ == "__main__":
    main()
