"""Etapa 3 dos resultados: concordância entre juízes (4.6) e validade dos juízes contra o analisador (4.7).

Regras (CLAUDE.md, seção 5):
  - Base do acerto de julgamento: execuções com CLI e veredito válido (correct/incorrect, depois da regra de
    falha de juiz). Referência: analisador, política recomendada (principal) e lenient (sensibilidade).
  - Unidade principal: veredito do painel. Nuvem: cada juiz tem um voto por execução (o painel é o júri de 3
    modelos distintos); on-premises: veredito da combinação = maioria dos 3 slots do mesmo modelo.
    Unidade secundária: voto individual (votos com erro excluídos).
  - On-premises: só lotes cruzados (cada juiz avalia as traduções dos outros 5 modelos; os 5 juízes cruzados
    de um tradutor avaliam a mesma CLI, o que permite a comparação pareada). A diagonal fica para a etapa 4.
  - Erros de conteúdo = CLIs reprovadas pela lenient. Erros de requisito de plataforma (pré-requisito ausente ou, no VRP, description no lugar de name)
    = aprovadas pela lenient e
    reprovadas pela recomendada.
  - Concordância na nuvem: Fleiss kappa como no artigo original. Visão A = execuções julgadas com o voto com
    erro contado como desfavorável (pipeline original; reproduz 667 execuções, kappa = -0,077, 225 divergências);
    visão B = execuções com os três votos válidos. On-premises: Fleiss kappa entre os modelos juízes sobre as
    mesmas traduções únicas e kappa de Cohen por par de juízes.
  - Consistência: fração das execuções com os 3 slots do mesmo juiz em desacordo; CLIs idênticas
    (mesmo cenário e cli_sha256) avaliadas mais de uma vez pelo mesmo juiz e com vereditos divergentes.

Entrada: data/derived/runs.csv, results/analyzer_runs.csv, data/cloud-wiarc/ (votos publicados).
Saídas: paper/Tables/tab_kappa.tex, tab_local_agreement.tex, tab_judge_validity.tex, tab_judge_consistency.tex,
        macros_judges.tex; paper/Figures/fig_judge_quality.pdf
"""
import csv
import itertools
import json
from collections import Counter, defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

from common import CLOUD_JUDGES, CLOUD_RAW, DERIVED, FIGURES, ONPREM_ORDER, RESULTS, TABLES, VENDORS  # noqa: E402

UC_ORDER = ["uc1", "uc2", "uc3", "uc4", "uc5"]
VORDER = ["cisco", "arista", "huawei"]
C_CONTENT, C_PREREQ, C_FNR = "#2a78d6", "#eb6834", "#1baf7a"
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#dddcd7"
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def key(s):
    return "".join(ch for ch in s.title() if ch.isalpha())


def pct(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}\\%"


def kf(x):
    return f"{x + 0.0:.2f}".replace("-0.00", "0.00")


def num(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}"


def fk(x):
    if x is None:
        return "--"
    return f"$-${abs(x):.3f}" if x < 0 else f"$+${x:.3f}"


def fleiss(items):
    """kappa de Fleiss com número variável de avaliadores por item (>= 2)."""
    P, pj, tot = [], Counter(), 0
    for vs in items:
        n = len(vs)
        c = Counter(vs)
        pj.update(c)
        tot += n
        P.append((sum(v * v for v in c.values()) - n) / (n * (n - 1)))
    pb = sum(P) / len(P)
    pe = sum((v / tot) ** 2 for v in pj.values())
    return None if pe == 1 else (pb - pe) / (1 - pe)  # indefinido quando todos os votos são iguais


def ac1_pabak(items, q=2):
    """AC1 de Gwet e PABAK (Byrt et al.) para vários avaliadores e q categorias, com a mesma concordância
    observada do kappa de Fleiss (média das concordâncias por par em cada item)."""
    P, pis = [], Counter()
    for vs in items:
        n = len(vs)
        c = Counter(vs)
        P.append((sum(v * v for v in c.values()) - n) / (n * (n - 1)))
        for k, v in c.items():
            pis[k] += v / n
    pa = sum(P) / len(P)
    pe = sum((v / len(items)) * (1 - v / len(items)) for v in pis.values()) / (q - 1)
    return (pa - pe) / (1 - pe), (q * pa - 1) / (q - 1)


def cohen(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    pa = sum(a for a, _ in pairs) / n
    pb = sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return ((po - pe) / (1 - pe) if pe < 1 else 0.0), po


def metrics(pairs):
    """pairs: (juiz aprova, analisador aprova)."""
    n = len(pairs)
    tp = sum(j and a for j, a in pairs)
    fp = sum(j and not a for j, a in pairs)
    fn = sum((not j) and a for j, a in pairs)
    tn = n - tp - fp - fn
    k, _ = cohen(pairs)
    return dict(n=n, appr=(tp + fp) / n, acc=(tp + tn) / n, fpr=fp / (fp + tn) if fp + tn else None,
                fnr=fn / (fn + tp) if fn + tp else None, kappa=k, pos=tp + fn, neg=fp + tn)


def load():
    an = {(r["batch_id"], r["run_name"]): r for r in csv.DictReader(open(RESULTS / "analyzer_runs.csv"))}
    runs = list(csv.DictReader(open(DERIVED / "runs.csv")))
    for r in runs:
        a = an[(r["batch_id"], r["run_name"])]
        r["rec"] = a["analyzer_recomendada"] == "correct"
        r["len"] = a["analyzer_lenient"] == "correct"
    cloud = [r for r in runs if r["campaign"] == "cloud" and r["has_cli"] == "1"]
    cross = [r for r in runs if r["campaign"] == "onprem" and r["is_self"] == "0" and r["has_cli"] == "1"]
    return cloud, cross


def judge_units(cloud, cross):
    """para cada juiz: lista de execuções (r, aprovação) na unidade principal e votos individuais."""
    units, votes = {}, {}
    for i, jm in enumerate(CLOUD_JUDGES, start=1):
        u = [(r, r[f"j{i}_verdict"] == "correct") for r in cloud if r[f"j{i}_error"] != "1"
             and r[f"j{i}_model"] == jm]
        units[("cloud", jm)] = u
        votes[("cloud", jm)] = u
    units[("cloud", "jury")] = [(r, r["run_class"] == "correct") for r in cloud
                                if r["run_class"] in ("correct", "incorrect")]
    for jm in ONPREM_ORDER:
        rs = [r for r in cross if r["judge"] == jm]
        units[("onprem", jm)] = [(r, r["run_class"] == "correct") for r in rs
                                 if r["run_class"] in ("correct", "incorrect")]
        votes[("onprem", jm)] = [(r, r[f"j{i}_verdict"] == "correct") for r in rs for i in (1, 2, 3)
                                 if r[f"j{i}_error"] != "1" and r[f"j{i}_verdict"]]
    return units, votes


def plat_kind(r, fnd):
    """tipo do erro de requisito de plataforma de uma CLI aceita pela lenient e reprovada pela recomendada."""
    if r["vendor"] == "cisco":
        return "feature"
    assert r["vendor"] == "huawei", r["vendor"]
    return "vrp_ipv6" if "pré-requisito" in fnd[(r["scenario"], r["cli_sha256"])] else "vrp_name"


def validity(units, votes):
    fnd = {(r["scenario"], r["cli_sha256"]): r["findings_recomendada"]
           for r in csv.DictReader(open(DERIVED / "verifier_clis.csv"))}
    res = {}
    for k, u in units.items():
        d = dict(rec=metrics([(ap, r["rec"]) for r, ap in u]), len=metrics([(ap, r["len"]) for r, ap in u]))
        d["content"] = metrics([(ap, False) for r, ap in u if not r["len"]])          # erros de conteúdo
        d["prereq"] = metrics([(ap, False) for r, ap in u if r["len"] and not r["rec"]])  # só pré-requisito
        for kind in ("feature", "vrp_ipv6", "vrp_name"):
            sel = [(ap, False) for r, ap in u if r["len"] and not r["rec"] and plat_kind(r, fnd) == kind]
            d[kind] = metrics(sel) if sel else None
        d["uc2"] = metrics([(ap, r["rec"]) for r, ap in u if r["uc"] == "uc2"])
        d["nouc2"] = metrics([(ap, r["rec"]) for r, ap in u if r["uc"] != "uc2"])
        if k in votes:
            d["votes"] = metrics([(ap, r["rec"]) for r, ap in votes[k]])
        res[k] = d
    return res


def table_validity(res):
    rows = [("cloud", jm) for jm in CLOUD_JUDGES] + [("cloud", "jury")] + [("onprem", jm) for jm in ONPREM_ORDER]

    def rd(m, rate, base):
        """taxa com o denominador em fonte menor."""
        if m is None or m[base] == 0:
            return "--"
        return f"{pct(m[rate])}\\,{{\\scriptsize({m[base]})}}"

    out = ["% Gerado por analysis/09_judges.py. Não editar à mão.",
           "\\begin{table*}[!htp]", "\\centering", "\\small",
           "\\caption{Judges against the verifier. Unit: the judge's verdict on an execution (cloud: the judge's vote; "
           "on-premises: majority of the three slots of the judge model, cross-model combinations only). "
           "FNR: correct CLIs rejected; FPR: incorrect CLIs approved; the denominator of each rate is in parentheses. "
           "Content errors are CLIs rejected by the lenient policy; platform-requirement errors are CLIs accepted by "
           "the lenient policy and rejected by the recommended one, split into the missing NX-OS prerequisite "
           "(\\texttt{feature interface-vlan}), the missing VRP IPv6 prerequisites (\\texttt{ipv6} and "
           "\\texttt{ipv6 enable}), and, on VRP, \\texttt{description} instead of \\texttt{name} for the VLAN name. "
           "The error types are mutually exclusive and assigned hierarchically: a CLI with any content error is counted "
           "only under Content; among the other CLIs, one that lacks a VRP IPv6 prerequisite is counted under VRP IPv6 "
           "even if it also uses \\texttt{description}; All: the three platform-requirement types together. "
           "--: no case of that type. Cohen's $\\kappa$ against the verifier.}",
           "\\label{tab:judge_validity}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\textwidth}{",
           "\\begin{tabular}{lrrrrrrrrrrr}", "\\toprule",
           " & & & \\multicolumn{3}{c}{\\textbf{Recommended policy}} & \\multicolumn{5}{c}{\\textbf{FPR by error type}} "
           "& \\textbf{Lenient} \\\\",
           "\\cmidrule(lr){7-11}",
           " & & & & & & & \\multicolumn{4}{c}{\\textit{Platform requirement}} & \\\\",
           "\\cmidrule(lr){4-6}\\cmidrule(lr){8-11}\\cmidrule(lr){12-12}",
           "\\textbf{Judge} & $n$ & \\textbf{Approves} & \\textbf{FNR} & \\textbf{FPR} & "
           "\\textbf{$\\kappa$} & \\textbf{Content} & \\textbf{All} & \\textbf{NX-OS feat.} & \\textbf{VRP IPv6} & "
           "\\textbf{VRP name} & \\textbf{$\\kappa$} \\\\", "\\midrule",
           "\\multicolumn{12}{l}{\\textit{Cloud campaign (cloud translations)}} \\\\"]
    for camp, jm in rows:
        if (camp, jm) == ("onprem", ONPREM_ORDER[0]):
            out += ["\\midrule", "\\multicolumn{12}{l}{\\textit{On-premises campaign (translations of the other five "
                    "local models)}} \\\\"]
        d = res[(camp, jm)]
        rec = d["rec"]
        name = "Jury (majority of 3)" if jm == "jury" else f"\\texttt{{{jm}}}"
        out.append(f"{name} & {rec['n']} & {pct(rec['appr'])} & {rd(rec, 'fnr', 'pos')} & {rd(rec, 'fpr', 'neg')} & "
                   f"{kf(rec['kappa'])} & {rd(d['content'], 'appr', 'n')} & {rd(d['prereq'], 'appr', 'n')} & {rd(d['feature'], 'appr', 'n')} & "
                   f"{rd(d['vrp_ipv6'], 'appr', 'n')} & {rd(d['vrp_name'], 'appr', 'n')} & {kf(d['len']['kappa'])} \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table*}"]
    (TABLES / "tab_judge_validity.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    for (camp, jm), d in res.items():
        p = ("Jc" if camp == "cloud" else "Jl") + key(jm)
        for pol in ("rec", "len"):
            m = d[pol]
            P = p + key(pol)
            M(P + "N", str(m["n"]))
            M(P + "Appr", pct(m["appr"]))
            M(P + "Acc", pct(m["acc"]))
            M(P + "Fpr", pct(m["fpr"]))
            M(P + "Fnr", pct(m["fnr"]))
            M(P + "Kappa", kf(m["kappa"]))
            M(P + "Neg", str(m["neg"]))
        M(p + "ContentFpr", pct(d["content"]["appr"]))
        M(p + "ContentN", str(d["content"]["n"]))
        M(p + "PrereqFpr", pct(d["prereq"]["appr"]))
        M(p + "PrereqN", str(d["prereq"]["n"]))
        M(p + "PrereqRejected", str(d["prereq"]["n"] - round(d["prereq"]["appr"] * d["prereq"]["n"])))
        M(p + "UcTwoFnr", pct(d["uc2"]["fnr"]))
        M(p + "NoUcTwoFnr", pct(d["nouc2"]["fnr"]))
        M(p + "UcTwoFpr", pct(d["uc2"]["fpr"]))
        M(p + "NoUcTwoFpr", pct(d["nouc2"]["fpr"]))
        if "votes" in d:
            M(p + "VotesN", str(d["votes"]["n"]))
            M(p + "VotesFpr", pct(d["votes"]["fpr"]))
            M(p + "VotesFnr", pct(d["votes"]["fnr"]))
            M(p + "VotesKappa", f"{d['votes']['kappa']:.2f}")
    # diferença máxima entre a unidade principal (painel) e o voto individual, on-premises
    dif = max(max(abs(res[("onprem", j)]["rec"][m] - res[("onprem", j)]["votes"][m]) for m in ("fpr", "fnr", "acc"))
              for j in ONPREM_ORDER)
    M("JlVotesMaxDiff", f"{100 * dif:.1f}")
    # faixas
    pre = [res[k]["prereq"]["appr"] for k in res if k[1] != "jury"]
    M("JPrereqMin", pct(min(pre)))
    feat = [res[k]["feature"]["appr"] for k in res if k[1] != "jury" and res[k]["feature"]]
    M("JFeatureMin", pct(min(feat)))
    M("JFeatureJudges", str(len(feat)))
    M("JPrereqMax", pct(max(pre)))
    return rows


def fig_quality(res, rows):
    plt.rcParams.update({"font.size": 8, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                         "xtick.color": MUTED, "ytick.color": MUTED})
    labels = [("Jury (cloud)" if jm == "jury" else jm) for _, jm in rows]
    fig, ax = plt.subplots(figsize=(3.45, 3.3))
    ys = list(range(len(rows)))[::-1]
    series = [("content", "appr", C_CONTENT, "o", "FPR, content errors"),
              ("prereq", "appr", C_PREREQ, "s", "FPR, platform-requirement errors"),
              ("rec", "fnr", C_FNR, "D", "FNR (recommended)")]
    for y, k in zip(ys, rows):
        vals = [res[k][a][b] for a, b, *_ in series]
        vals = [v for v in vals if v is not None]
        ax.plot([100 * min(vals), 100 * max(vals)], [y, y], color=GRID, lw=1.2, zorder=1)
    for a, b, col, mk, lab in series:
        xs = [100 * res[k][a][b] if res[k][a][b] is not None else None for k in rows]
        ax.scatter([x for x in xs if x is not None], [y for y, x in zip(ys, xs) if x is not None], color=col,
                   marker=mk, s=26, edgecolors="white", linewidths=0.8, label=lab, zorder=3)
    split = len(CLOUD_JUDGES) + 1
    ax.axhline(ys[split - 1] - 0.5, color=MUTED, lw=0.6)
    ax.set_yticks(ys)
    ax.set_yticklabels(labels, fontfamily="monospace", fontsize=7)
    ax.set_xlim(-3, 103)
    ax.set_xlabel("Rate (%)")
    ax.text(101, ys[0] + 0.15, "cloud", ha="right", va="bottom", fontsize=7, color=MUTED)
    ax.text(101, ys[split] + 0.08, "on-premises", ha="right", va="bottom", fontsize=7, color=MUTED)
    ax.grid(True, axis="x", color=GRID, lw=0.6)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    ax.legend(loc="lower center", bbox_to_anchor=(0.35, 1.0), ncol=1, frameon=False, fontsize=7)
    fig.tight_layout()
    fig.savefig(FIGURES / "fig_judge_quality.pdf", metadata={"CreationDate": None})
    plt.close(fig)


def cloud_kappa(cloud):
    pub = {}
    for rd in CLOUD_RAW.iterdir():
        if rd.is_dir():
            r = json.loads((rd / "response.json").read_text())
            m = json.loads((rd / "meta.json").read_text())
            pub[m["run_name"]] = [v.get("verdict") for v in (r.get("judging") or {}).get("votes") or []]
    va = [(r, pub[r["run_name"]]) for r in cloud if len(pub[r["run_name"]]) == 3
          and r["run_class"] != "excluded_no_majority"]
    vb = [(r, [r[f"j{i}_verdict"] for i in (1, 2, 3)]) for r in cloud if r["n_valid_votes"] == "3"]
    strata = [("Overall", lambda r: True)] + [(VENDORS[v], lambda r, v=v: r["vendor"] == v) for v in VORDER] + \
             [(u.upper(), lambda r, u=u: r["uc"] == u) for u in UC_ORDER]
    out = ["% Gerado por analysis/09_judges.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Cloud campaign: inter-judge agreement (Fleiss' $\\kappa$). View~A: judged executions, with failed "
           "votes recorded as unfavorable, as in the original pipeline. View~B: executions with three valid votes. "
           "AC1: Gwet's first-order agreement coefficient; PABAK: prevalence- and bias-adjusted $\\kappa$. "
           "--: all votes identical ($\\kappa$ undefined).}",
           "\\label{tab:kappa}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrrrrrrrr}", "\\toprule",
           " & \\multicolumn{5}{c}{\\textbf{View A}} & \\multicolumn{5}{c}{\\textbf{View B}} \\\\",
           "\\cmidrule(lr){2-6}\\cmidrule(lr){7-11}",
           "\\textbf{Stratum} & $n$ & $\\kappa$ & AC1 & PABAK & Splits & $n$ & $\\kappa$ & AC1 & PABAK & Splits \\\\",
           "\\midrule"]
    for i, (lab, f) in enumerate(strata):
        if i in (1, 4):
            out.append("\\midrule")
        a = [v for r, v in va if f(r)]
        b = [v for r, v in vb if f(r)]
        ka, kb = fleiss(a), fleiss(b)
        sa, sb = sum(len(set(v)) > 1 for v in a), sum(len(set(v)) > 1 for v in b)
        (ga, pa_), (gb, pb_) = ac1_pabak(a), ac1_pabak(b)
        out.append(f"{lab} & {len(a)} & {fk(ka)} & {fk(ga)} & {fk(pa_)} & {sa} & {len(b)} & {fk(kb)} & {fk(gb)} & "
                   f"{fk(pb_)} & {sb} \\\\")
        if lab == "Overall":
            assert (len(a), round(ka, 3), sa) == (667, -0.077, 225), "não reproduz a visão A do original"
            M("KcANumber", str(len(a)))
            M("KcAKappa", fk(ka))
            M("KcAAcOne", fk(ga))
            M("KcAPabak", fk(pa_))
            M("KcBAcOne", fk(gb))
            M("KcBPabak", fk(pb_))
            M("KcASplits", str(sa))
            M("KcBNumber", str(len(b)))
            M("KcBKappa", fk(kb))
            M("KcBSplits", str(sb))
            err = sum(1 for r, v in va if len(set(v)) > 1 and r["judge_fault"] == "1")
            M("KcASplitsJudgeErr", str(err))
            M("KcAUnanimous", f"{100 * (len(a) - sa) / len(a):.0f}\\%")
        if lab == VENDORS["huawei"]:
            M("KcBSplitsHuawei", str(sb))
        if lab == VENDORS["cisco"]:
            M("KcBKappaCisco", fk(kb))
            M("KcBSplitsCisco", str(sb))
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_kappa.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    # CLIs da Cisco sem o pré-requisito que todos os juízes aprovaram (na visão B, que é a da frase do texto)
    cis = [r for r in cloud if r["vendor"] == "cisco" and r["len"] and not r["rec"]]
    M("KcCiscoPrereqRuns", str(len(cis)))
    cisb = [r for r in cis if r["n_valid_votes"] == "3"]
    M("KcBCiscoPrereqRuns", str(len(cisb)))
    M("KcBCiscoN", str(sum(1 for r in cloud if r["n_valid_votes"] == "3" and r["vendor"] == "cisco")))


def local_agreement(cross):
    T = defaultdict(dict)
    for r in cross:
        if r["run_class"] in ("correct", "incorrect"):
            T[(r["translator"], r["scenario"], r["repetition"])][r["judge"]] = r["run_class"] == "correct"
    items = [list(d.values()) for d in T.values() if len(d) >= 2]
    items_nd = [[v for j, v in d.items() if j != "deepseek-r1"] for d in T.values()]
    items_nd = [v for v in items_nd if len(v) >= 2]
    M("KlTranslations", str(len(items)))
    M("KlFleiss", f"{fleiss(items):.2f}")
    M("KlFleissNoDeepseek", f"{fleiss(items_nd):.2f}")
    g, pb = ac1_pabak(items)
    M("KlAcOne", f"{g:.2f}")
    M("KlPabak", f"{pb:.2f}")
    g, pb = ac1_pabak(items_nd)
    M("KlAcOneNoDeepseek", f"{g:.2f}")
    M("KlPabakNoDeepseek", f"{pb:.2f}")
    M("KlUnanimous", pct(sum(len(set(v)) == 1 for v in items) / len(items)))
    pk = {}
    for a, b in itertools.combinations(ONPREM_ORDER, 2):
        p = [(d[a], d[b]) for d in T.values() if a in d and b in d]
        pk[(a, b)] = pk[(b, a)] = cohen(p) + (len(p),)
    out = ["% Gerado por analysis/09_judges.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{On-premises campaign: pairwise agreement between judge models on the same unique translations "
           "(Cohen's $\\kappa$ below the diagonal, percent agreement above it). Each pair shares the translations "
           "of the four models that are neither of the two judges.}",
           "\\label{tab:local_agreement}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{l" + "r" * len(ONPREM_ORDER) + "}", "\\toprule",
           " & " + " & ".join(f"\\rotatebox{{50}}{{\\texttt{{{j}}}}}" for j in ONPREM_ORDER) + " \\\\", "\\midrule"]
    for i, a in enumerate(ONPREM_ORDER):
        cells = []
        for j, b in enumerate(ONPREM_ORDER):
            if i == j:
                cells.append("--")
            elif j < i:
                cells.append(f"{pk[(a, b)][0]:.2f}")
            else:
                cells.append(f"{100 * pk[(a, b)][1]:.1f}\\%")
        out.append(f"\\texttt{{{a}}} & " + " & ".join(cells) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_local_agreement.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    top = ["gpt-oss", "qwen3", "gemma4"]
    ks = [pk[(a, b)][0] for a, b in itertools.combinations(top, 2)]
    M("KlTopMin", f"{min(ks):.2f}")
    M("KlTopMax", f"{max(ks):.2f}")
    M("KlMinistralCogito", f"{pk[('ministral3', 'cogito')][0]:.2f}")
    M("KlMinistralCogitoAgree", pct(pk[("ministral3", "cogito")][1]))
    M("KlGptossCogito", f"{pk[('gpt-oss', 'cogito')][0]:.2f}")
    M("KlDeepseekCogitoAgree", pct(pk[("deepseek-r1", "cogito")][1]))


def consistency(cloud, cross):
    rows = []
    for i, jm in enumerate(CLOUD_JUDGES, start=1):
        g = defaultdict(list)
        for r in cloud:
            if r[f"j{i}_error"] != "1":
                g[(r["scenario"], r["cli_sha256"])].append(r[f"j{i}_verdict"])
        rep = [v for v in g.values() if len(v) >= 2]
        rows.append(("cloud", jm, None, len(rep), sum(len(set(v)) > 1 for v in rep)))
    for jm in ONPREM_ORDER:
        rs = [r for r in cross if r["judge"] == jm]
        val = [r for r in rs if int(r["n_valid_votes"]) >= 2]
        nonun = sum(0 < int(r["n_fav_valid"]) < int(r["n_valid_votes"]) for r in val) / len(val)
        g = defaultdict(set)
        cnt = Counter()
        for r in rs:
            if r["run_class"] in ("correct", "incorrect"):
                g[(r["scenario"], r["cli_sha256"])].add(r["run_class"])
                cnt[(r["scenario"], r["cli_sha256"])] += 1
        rep = [k for k in g if cnt[k] >= 2]
        rows.append(("onprem", jm, nonun, len(rep), sum(len(g[k]) > 1 for k in rep)))
    out = ["% Gerado por analysis/09_judges.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Consistency of the judges. Non-unanimous: executions in which the three slots of the same "
           "on-premises judge model disagree. Repeated CLIs: identical CLIs (same scenario and content) assessed more "
           "than once by the same judge; divergent: those that received different verdicts.}",
           "\\label{tab:judge_consistency}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrr}", "\\toprule",
           "\\textbf{Judge} & \\textbf{\\shortstack[r]{Non-\\\\unanimous}} & \\textbf{\\shortstack[r]{Repeated\\\\CLIs}} & "
           "\\textbf{Divergent} \\\\", "\\midrule",
           "\\multicolumn{4}{l}{\\textit{Cloud campaign}} \\\\"]
    for camp, jm, nonun, nrep, ndiv in rows:
        if (camp, jm) == ("onprem", ONPREM_ORDER[0]):
            out += ["\\midrule", "\\multicolumn{4}{l}{\\textit{On-premises campaign}} \\\\"]
        out.append(f"\\texttt{{{jm}}} & {pct(nonun) if nonun is not None else '--'} & {nrep} & "
                   f"{ndiv} ({100 * ndiv / nrep:.1f}\\%) \\\\")
        p = ("Jc" if camp == "cloud" else "Jl") + key(jm)
        M(p + "RepCli", str(nrep))
        M(p + "RepDiv", str(ndiv))
        M(p + "RepDivPct", pct(ndiv / nrep))
        if nonun is not None:
            M(p + "NonUnan", pct(nonun))
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_judge_consistency.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    loc = [x for x in rows if x[0] == "onprem"]
    M("JlRepCliTotal", str(sum(x[3] for x in loc)))
    # slot que diverge nos votos não unânimes do mesmo juiz local (todos os 36 lotes)
    odd = Counter()
    for r in csv.DictReader(open(DERIVED / "runs.csv")):
        v = [r["j1_verdict"], r["j2_verdict"], r["j3_verdict"]]
        if r["campaign"] != "onprem" or "" in v or len(set(v)) == 1:
            continue
        odd[next(i for i in range(3) if v.count(v[i]) == 1)] += 1
    for i, w in enumerate(("One", "Two", "Three")):
        M("JlOddSlot" + w, str(odd[i]))
    # votos válidos do deepseek-r1 em todos os 36 lotes (nenhum desfavorável)
    dv = Counter()
    for r in csv.DictReader(open(DERIVED / "runs.csv")):
        if r["campaign"] != "onprem" or r["judge"] != "deepseek-r1":
            continue
        for i in (1, 2, 3):
            if r[f"j{i}_error"] != "1" and r[f"j{i}_verdict"]:
                dv[r[f"j{i}_verdict"]] += 1
    M("JlDeepseekValidVotes", f"{sum(dv.values()):,}")
    M("JlDeepseekUnfavVotes", f"{dv['incorrect']:,}")
    M("JlRepDivTotal", str(sum(x[4] for x in loc)))
    nonuns = [x[2] for x in loc]
    M("JlNonUnanMin", pct(min(nonuns)))
    M("JlNonUnanMax", pct(max(nonuns)))


def main():
    cloud, cross = load()
    units, votes = judge_units(cloud, cross)
    res = validity(units, votes)
    rows = table_validity(res)
    fig_quality(res, rows)
    cloud_kappa(cloud)
    local_agreement(cross)
    consistency(cloud, cross)
    # erros da nuvem que são só de requisito de plataforma; composição (pré-requisito x description no VRP)
    fnd = {(r["scenario"], r["cli_sha256"]): r["findings_recomendada"]
           for r in csv.DictReader(open(DERIVED / "verifier_clis.csv"))}
    plat = [r for r in cloud if r["len"] and not r["rec"]]
    M("JcPlatWithPrereq", str(sum("pré-requisito" in fnd[(r["scenario"], r["cli_sha256"])] for r in plat)))
    M("JcPlatDescrOnly", str(sum("pré-requisito" not in fnd[(r["scenario"], r["cli_sha256"])] for r in plat)))
    # os três tipos de erro de plataforma na nuvem (votos válidos de cada juiz): feature interface-vlan (NX-OS),
    # habilitação de IPv6 (VRP) e description no lugar de name (VRP); menções ao comando no texto do voto
    raw = {}
    for rd in CLOUD_RAW.iterdir():
        if rd.is_dir():
            m = json.loads((rd / "meta.json").read_text())
            raw[m["run_name"]] = json.loads((rd / "response.json").read_text())["judging"]["votes"]
    kinds = {"Feature": [r for r in plat if r["vendor"] == "cisco"],
             "Ipvsix": [r for r in plat if r["vendor"] == "huawei" and "pré-requisito" in fnd[(r["scenario"], r["cli_sha256"])]],
             "Descr": [r for r in plat if r["vendor"] == "huawei" and "pré-requisito" not in fnd[(r["scenario"], r["cli_sha256"])]]}
    for kname, rs in kinds.items():
        M("JcPlat" + kname + "Runs", str(len(rs)))
        vv = [(r, i) for r in rs for i in (1, 2, 3) if r[f"j{i}_error"] != "1" and r[f"j{i}_verdict"]]
        M("JcPlat" + kname + "Votes", str(len(vv)))
        M("JcPlat" + kname + "VotesOk", str(sum(r[f"j{i}_verdict"] == "correct" for r, i in vv)))
        g = [r for r in rs if r["j1_error"] != "1" and r["j1_verdict"]]  # gpt-5-mini (slot 1)
        assert all(r["j1_model"] == "gpt-5-mini" for r in g)
        M("JcPlat" + kname + "MiniN", str(len(g)))
        M("JcPlat" + kname + "MiniOk", str(sum(r["j1_verdict"] == "correct" for r in g)))
        M("JcPlat" + kname + "MiniRej", str(sum(r["j1_verdict"] != "correct" for r in g)))
    fv = [v for r in kinds["Feature"] for v in raw[r["run_name"]] if not v.get("error")]
    M("JcPlatFeatureMentions", str(sum("interface-vlan" in json.dumps(v) for v in fv)))
    neg = [r for r in cloud if not r["rec"]]
    M("JcRecIncorrect", str(len(neg)))
    M("JcRecIncorrectPrereq", str(sum(r["len"] for r in neg)))
    negl = {(r["translator"], r["scenario"], r["repetition"]): r for r in cross if not r["rec"]}
    M("JlRecIncorrectPrereqShare", pct(sum(r["len"] for r in negl.values()) / len(negl)))
    M("JcRecIncorrectPrereqShare", pct(sum(r["len"] for r in neg) / len(neg)))
    with open(TABLES / "macros_judges.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/09_judges.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    print(f"{len(macros)} macros")
    for k, v in macros.items():
        if not any(s in k for s in ("Votes", "UcTwoF", "NoUcTwo")) or "Jl" in k:
            print(f"{k:34s} {v}")


if __name__ == "__main__":
    main()
