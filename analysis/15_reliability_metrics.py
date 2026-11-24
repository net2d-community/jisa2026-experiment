"""Métricas pedidas na revisão do orientador (22/11/2026): correção de Rogan-Gladen da taxa de aprovação dos
juízes, pass@k / pass^k por tradutor e correlação dos erros entre juízes condicionada ao rótulo do verificador.
(O AC1 de Gwet e o PABAK ficam em 09_judges.py, junto com o kappa.)

1. Rogan-Gladen: taxa de aprovação corrigida = (p + Sp - 1) / (Se + Sp - 1), com sensibilidade (Se) e
   especificidade (Sp) do avaliador medidas contra o verificador (política recomendada). Base: execuções com CLI e
   veredito válido (classes correct/incorrect). Se e Sp são estimadas sem o tradutor corrigido (leave-one-
   translator-out), para que a correção não volte ao verificador por construção; a versão com Se e Sp de todos os
   tradutores fica nas macros. Nuvem: júri (maioria de 3); IC de 95% por bootstrap (2.000 reamostras das
   execuções, semente fixa). On-premises: cada juiz cruzado corrigido com os próprios Se e Sp, média sobre os
   juízes; deepseek-r1 fica fora como juiz (Sp = 0, correção indefinida).
2. pass@k (Chen et al., 2021) e pass^k (Yao et al., 2024) por célula (tradutor, cenário) com os estimadores não
   enviesados 1 - C(n-c,k)/C(n,k) e C(c,k)/C(n,k), média sobre os 15 cenários. k = 5 (o menor n por célula
   é 6, nas células do claude-opus-4-6 com execuções perdidas pelo crédito esgotado). Regras de denominador das
   tabelas de acerto: falha do tradutor conta como falha; infraestrutura fora; para o júri, execução sem maioria
   fora. On-premises: verificador nas traduções únicas; júri = média, sobre os 5 juízes cruzados, das métricas de
   cada juiz (como na tabela de tradutores locais).
3. Correlação dos erros (phi) entre pares de juízes, separadamente nas CLIs incorretas (erro = aprovar) e nas
   corretas (erro = reprovar). Nuvem: execuções com os 3 votos válidos. On-premises: traduções únicas com veredito
   válido dos dois juízes (deepseek-r1 fora: erro constante nas incorretas). Número efetivo de votos do painel de
   m juízes: m / (1 + (m - 1) * phi médio). FPR do júri prevista com erros independentes: P(>= 2 de 3 erram).

Entradas: results/analyzer_runs.csv.
Saídas: paper/Tables/macros_reliability.tex, tab_rogan_gladen.tex, tab_passk.tex, tab_error_corr.tex.
"""
import csv
import itertools
import math
import random
from collections import defaultdict
from statistics import mean

from common import CLOUD_JUDGES, CLOUD_ORDER, ONPREM_ORDER, RESULTS, TABLES

K = 5
B = 2000
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def key(s):
    return "".join(ch for ch in s.title() if ch.isalpha())


def pct(x):
    if x is None:
        return "--"
    return f"$-${abs(100 * x):.1f}\\%" if x < 0 else f"{100 * x:.1f}\\%"


def num(x):
    return "--" if x is None else f"{100 * x:.1f}"


def sg(x):
    """número com sinal de menos tipográfico (para os limites dos intervalos)."""
    return f"$-${abs(100 * x):.1f}" if x < 0 else f"{100 * x:.1f}"


def tname(t):
    return t.replace("-reasoning", "")


def load():
    rows = list(csv.DictReader(open(RESULTS / "analyzer_runs.csv", encoding="utf-8")))
    for r in rows:
        r["rec"] = r["analyzer_recomendada"] == "correct"
    cloud = [r for r in rows if r["campaign"] == "cloud"]
    cross = [r for r in rows if r["campaign"] == "onprem" and r["is_self"] == "0"]
    uniq = {}
    for r in sorted(cross, key=lambda r: (r["judge"], r["run_name"])):
        uniq.setdefault((r["translator"], r["scenario"], r["repetition"]), r)
    assert len(uniq) == 900
    return cloud, cross, list(uniq.values())


# ---------------------------------------------------------------- 1. Rogan-Gladen
def se_sp(pairs):
    """pairs: (avaliador aprova, verificador aprova) -> (Se, Sp)."""
    pos = [a for a, v in pairs if v]
    neg = [a for a, v in pairs if not v]
    return sum(pos) / len(pos), 1 - sum(neg) / len(neg)


def rg(p, se, sp):
    j = se + sp - 1
    return None if abs(j) < 1e-9 else (p + sp - 1) / j


def rogan_gladen(cloud, cross):
    judged = [r for r in cloud if r["run_class"] in ("correct", "incorrect")]
    allp = [(r["run_class"] == "correct", r["rec"]) for r in judged]
    se_all, sp_all = se_sp(allp)
    M("RgCloudJurySe", pct(se_all))
    M("RgCloudJurySp", pct(sp_all))
    M("RgCloudJuryYouden", f"{se_all + sp_all - 1:.2f}")
    rows = []
    rng = random.Random(2026)
    for t in CLOUD_ORDER:
        rs = [r for r in judged if r["translator"] == t]
        oth = [r for r in judged if r["translator"] != t]
        p = mean(r["run_class"] == "correct" for r in rs)
        v = mean(r["rec"] for r in rs)
        se, sp = se_sp([(r["run_class"] == "correct", r["rec"]) for r in oth])
        loto = rg(p, se, sp)
        pooled = rg(p, se_all, sp_all)
        boots = []
        for _ in range(B):
            bs = [rs[rng.randrange(len(rs))] for _ in rs]
            bo = [oth[rng.randrange(len(oth))] for _ in oth]
            try:
                bse, bsp = se_sp([(r["run_class"] == "correct", r["rec"]) for r in bo])
            except ZeroDivisionError:
                continue
            x = rg(mean(r["run_class"] == "correct" for r in bs), bse, bsp)
            if x is not None:
                boots.append(x)
        boots.sort()
        lo, hi = boots[int(0.025 * len(boots))], boots[int(0.975 * len(boots)) - 1]
        rows.append(dict(camp="cloud", t=t, n=len(rs), obs=p, ver=v, pooled=pooled, loto=loto, lo=lo, hi=hi,
                         se=se, sp=sp))
    # on-premises
    judges = [j for j in ONPREM_ORDER if j != "deepseek-r1"]
    base = [r for r in cross if r["run_class"] in ("correct", "incorrect")]
    for j in ONPREM_ORDER:
        se, sp = se_sp([(r["run_class"] == "correct", r["rec"]) for r in base if r["judge"] == j])
        M(f"RgLocal{key(j)}Youden", f"{se + sp - 1:.2f}")
    for t in ONPREM_ORDER:
        obs, ver, pooled, loto = [], [], [], []
        for j in judges:
            if j == t:
                continue
            rs = [r for r in base if r["judge"] == j and r["translator"] == t]
            oth = [r for r in base if r["judge"] == j and r["translator"] != t]
            allj = rs + oth
            p = mean(r["run_class"] == "correct" for r in rs)
            obs.append(p)
            ver.append(mean(r["rec"] for r in rs))
            pooled.append(rg(p, *se_sp([(r["run_class"] == "correct", r["rec"]) for r in allj])))
            loto.append(rg(p, *se_sp([(r["run_class"] == "correct", r["rec"]) for r in oth])))
        rows.append(dict(camp="onprem", t=t, n=len(obs), obs=mean(obs), ver=mean(ver), pooled=mean(pooled),
                         loto=mean(loto), lo=min(loto), hi=max(loto)))
    for r in rows:
        k = ("RgCloud" if r["camp"] == "cloud" else "RgLocal") + key(r["t"])
        M(k + "Obs", pct(r["obs"]))
        M(k + "Ver", pct(r["ver"]))
        M(k + "Pooled", pct(r["pooled"]))
        M(k + "Loto", pct(r["loto"]))
        M(k + "Lo", num(r["lo"]))
        M(k + "Hi", num(r["hi"]))

    def kendall(xs, ys):
        s = 0
        for i, j in itertools.combinations(range(len(xs)), 2):
            s += (1 if (xs[i] - xs[j]) * (ys[i] - ys[j]) > 0 else -1 if (xs[i] - xs[j]) * (ys[i] - ys[j]) < 0 else 0)
        return s / math.comb(len(xs), 2)
    for camp, ck in (("cloud", "Cloud"), ("onprem", "Local")):
        rr = [r for r in rows if r["camp"] == camp]
        M(f"Rg{ck}TauObs", f"{kendall([r['obs'] for r in rr], [r['ver'] for r in rr]):.2f}")
        M(f"Rg{ck}TauLoto", f"{kendall([r['loto'] for r in rr], [r['ver'] for r in rr]):.2f}")
        M(f"Rg{ck}MaxAbsErrObs", num(max(abs(r['obs'] - r['ver']) for r in rr)))
        M(f"Rg{ck}MaxAbsErrLoto", num(max(abs(r['loto'] - r['ver']) for r in rr)))
        M(f"Rg{ck}MeanAbsErrObs", num(mean(abs(r['obs'] - r['ver']) for r in rr)))
        M(f"Rg{ck}MeanAbsErrLoto", num(mean(abs(r['loto'] - r['ver']) for r in rr)))
    cl = [r for r in rows if r["camp"] == "cloud"]
    M("RgCloudCiWidthMin", num(min(r["hi"] - r["lo"] for r in cl)))
    M("RgCloudCiWidthMax", num(max(r["hi"] - r["lo"] for r in cl)))
    M("RgCloudOutOfRange", str(sum(not (0 <= r["loto"] <= 1) for r in cl)))
    M("RgLocalOutOfRange", str(sum(not (0 <= r["loto"] <= 1) for r in rows if r["camp"] == "onprem")))

    out = ["% Gerado por analysis/15_reliability_metrics.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Approval rate of the judges corrected with the Rogan--Gladen estimator, against the verifier "
           "(recommended policy), over executions with a CLI and a valid verdict. Sensitivity and specificity of "
           "each judge are measured against the verifier on the other translators (leave-one-translator-out). "
           "Cloud: the jury, with a 95\\% bootstrap interval. On-premises: mean over the cross-model judges, "
           "\\texttt{deepseek-r1} excluded (specificity zero), with the range over judges in brackets.}",
           "\\label{tab:rogan_gladen}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrr}", "\\toprule",
           "\\textbf{Translator} & \\textbf{Observed} & \\textbf{Corrected} & \\textbf{Verifier} \\\\", "\\midrule",
           "\\multicolumn{4}{l}{\\textit{Cloud campaign (jury)}} \\\\"]
    for r in rows:
        if r["camp"] == "onprem" and r["t"] == ONPREM_ORDER[0]:
            out += ["\\midrule", "\\multicolumn{4}{l}{\\textit{On-premises campaign (cross-model judges)}} \\\\"]
        out.append(f"\\texttt{{{tname(r['t'])}}} & {pct(r['obs'])} & {sg(r['loto'])}\\% "
                   f"\\,{{\\scriptsize[{sg(r['lo'])}, {sg(r['hi'])}]}} & {pct(r['ver'])} \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_rogan_gladen.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    return rows


# ---------------------------------------------------------------- 2. pass@k
def pass_at(n, c, k):
    return 1 - math.comb(n - c, k) / math.comb(n, k)


def pass_hat(n, c, k):
    return math.comb(c, k) / math.comb(n, k)


def cell_metrics(cells):
    """cells: lista de listas de booleanos por cenário -> (pass@1, pass@K, pass^K, cenários com c = 0, com c = n)."""
    assert all(len(v) >= K for v in cells), min(len(v) for v in cells)
    p1 = mean(sum(v) / len(v) for v in cells)
    pk = mean(pass_at(len(v), sum(v), K) for v in cells)
    ph = mean(pass_hat(len(v), sum(v), K) for v in cells)
    return p1, pk, ph


def passk(cloud, cross, uniq):
    res = {}
    minn = []
    for t in CLOUD_ORDER:
        ver, jury = defaultdict(list), defaultdict(list)
        for r in cloud:
            if r["translator"] != t or r["run_class"] == "excluded_infra":
                continue
            ver[r["scenario"]].append(r["rec"])
            if r["run_class"] != "excluded_no_majority":
                jury[r["scenario"]].append(r["run_class"] == "correct")
        minn += [len(v) for v in list(ver.values()) + list(jury.values())]
        res[("cloud", t)] = (cell_metrics(list(ver.values())), cell_metrics(list(jury.values())))
    for t in ONPREM_ORDER:
        ver = defaultdict(list)
        for r in uniq:
            if r["translator"] == t:
                ver[r["scenario"]].append(r["rec"])
        per_j = []
        for j in ONPREM_ORDER:
            if j == t:
                continue
            jc = defaultdict(list)
            for r in cross:
                if r["translator"] == t and r["judge"] == j and r["run_class"] != "excluded_no_majority":
                    jc[r["scenario"]].append(r["run_class"] == "correct")
            minn += [len(v) for v in jc.values()]
            per_j.append(cell_metrics(list(jc.values())))
        jury = tuple(mean(x[i] for x in per_j) for i in range(3))
        res[("onprem", t)] = (cell_metrics(list(ver.values())), jury)
    M("PkK", str(K))
    M("PkMinN", str(min(minn)))
    for (camp, t), (v, j) in res.items():
        p = ("PkCloud" if camp == "cloud" else "PkLocal") + key(t)
        for lab, x in zip(("One", "K", "Hat"), v):
            M(p + "Ver" + lab, pct(x))
        for lab, x in zip(("One", "K", "Hat"), j):
            M(p + "Jury" + lab, pct(x))
    # razões e diferenças citadas no texto
    for camp, ck, order in (("cloud", "Cloud", CLOUD_ORDER), ("onprem", "Local", ONPREM_ORDER)):
        gap = [res[(camp, t)][0][1] - res[(camp, t)][0][2] for t in order]
        M(f"Pk{ck}VerGapMin", num(min(gap)))
        M(f"Pk{ck}VerGapMax", num(max(gap)))
        gapj = [res[(camp, t)][1][1] - res[(camp, t)][1][2] for t in order]
        M(f"Pk{ck}JuryGapMin", num(min(gapj)))
        M(f"Pk{ck}JuryGapMax", num(max(gapj)))

    out = ["% Gerado por analysis/15_reliability_metrics.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           f"\\caption{{Repetition metrics by translator: pass@1, pass@{K} (at least one of {K} repetitions correct) "
           f"and pass$^{K}$ (all {K} correct), unbiased estimators over the repetitions of each scenario, averaged "
           "over the 15 scenarios. Verifier: recommended policy (on-premises, unique translations). Jury: cloud jury; "
           "on-premises, mean over the five cross-model judges.}",
           "\\label{tab:passk}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrrrr}", "\\toprule",
           " & \\multicolumn{3}{c}{\\textbf{Verifier}} & \\multicolumn{3}{c}{\\textbf{LLM jury}} \\\\",
           "\\cmidrule(lr){2-4}\\cmidrule(lr){5-7}",
           f"\\textbf{{Translator}} & pass@1 & pass@{K} & pass$^{K}$ & pass@1 & pass@{K} & pass$^{K}$ \\\\",
           "\\midrule", "\\multicolumn{7}{l}{\\textit{Cloud campaign}} \\\\"]
    for (camp, t), (v, j) in res.items():
        if (camp, t) == ("onprem", ONPREM_ORDER[0]):
            out += ["\\midrule", "\\multicolumn{7}{l}{\\textit{On-premises campaign}} \\\\"]
        out.append(f"\\texttt{{{tname(t)}}} & " + " & ".join(num(x) for x in v + j) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_passk.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    return res


# ---------------------------------------------------------------- 3. correlação dos erros
def phi(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    vx, vy = mx * (1 - mx), my * (1 - my)
    if vx == 0 or vy == 0:
        return None
    return (sum(x and y for x, y in zip(xs, ys)) / n - mx * my) / math.sqrt(vx * vy)


def maj_err_indep(rates):
    """probabilidade de >= metade+1 dos avaliadores errarem, com erros independentes."""
    m = len(rates)
    tot = 0.0
    for errs in itertools.product((0, 1), repeat=m):
        if sum(errs) * 2 > m:
            tot += math.prod(r if e else 1 - r for r, e in zip(rates, errs))
    return tot


def error_corr(cloud, cross):
    rows = []
    vb = [r for r in cloud if all(r[f"j{i}_verdict"] in ("correct", "incorrect") for i in (1, 2, 3))
          and r["run_class"] in ("correct", "incorrect")]
    # os votos com erro do haiku ficam como "" ou com o erro marcado; conferir pelo modelo
    assert all(r[f"j{i}_model"] == m for r in vb for i, m in zip((1, 2, 3), CLOUD_JUDGES))
    from csv import DictReader
    from common import DERIVED
    err = {(r["batch_id"], r["run_name"]): [r[f"j{i}_error"] == "1" for i in (1, 2, 3)]
           for r in DictReader(open(DERIVED / "runs.csv", encoding="utf-8"))}
    vb = [r for r in vb if not any(err[(r["batch_id"], r["run_name"])])]
    M("EcCloudN", str(len(vb)))
    neg = [r for r in vb if not r["rec"]]
    pos = [r for r in vb if r["rec"]]
    M("EcCloudNeg", str(len(neg)))
    rates = []
    for i, jm in enumerate(CLOUD_JUDGES, start=1):
        rates.append(mean(r[f"j{i}_verdict"] == "correct" for r in neg))
    phis = []
    for (i, a), (j, b) in itertools.combinations(list(enumerate(CLOUD_JUDGES, start=1)), 2):
        xa = [r[f"j{i}_verdict"] == "correct" for r in neg]
        xb = [r[f"j{j}_verdict"] == "correct" for r in neg]
        ya = [r[f"j{i}_verdict"] != "correct" for r in pos]
        yb = [r[f"j{j}_verdict"] != "correct" for r in pos]
        f, g = phi(xa, xb), phi(ya, yb)
        phis.append(f)
        rows.append(dict(camp="cloud", a=a, b=b, nneg=len(neg), ea=mean(xa), eb=mean(xb),
                         both=mean(x and y for x, y in zip(xa, xb)), phi=f, npos=len(pos), phipos=g,
                         eposa=mean(ya), eposb=mean(yb)))
    obs_maj = mean(sum(r[f"j{i}_verdict"] == "correct" for i in (1, 2, 3)) >= 2 for r in neg)
    M("EcCloudJuryFprObs", pct(obs_maj))
    M("EcCloudJuryFprIndep", pct(maj_err_indep(rates)))
    M("EcCloudBestFpr", pct(min(rates)))
    valid = [p for p in phis if p is not None]
    rho = mean(valid)
    M("EcCloudMeanPhi", f"{rho:.2f}")
    M("EcCloudNeff", f"{3 / (1 + 2 * rho):.1f}")
    for r in rows:
        M("EcCloud" + key(r["a"]) + key(r["b"]) + "Phi", "--" if r["phi"] is None else f"{r['phi']:.2f}")

    # on-premises
    judges = [j for j in ONPREM_ORDER if j != "deepseek-r1"]
    T = defaultdict(dict)
    for r in cross:
        if r["run_class"] in ("correct", "incorrect") and r["judge"] in judges:
            T[(r["translator"], r["scenario"], r["repetition"])][r["judge"]] = (r["run_class"] == "correct", r["rec"])
    lphi = {}
    for a, b in itertools.combinations(judges, 2):
        its = [(d[a][0], d[b][0], d[a][1]) for d in T.values() if a in d and b in d]
        ng = [(x, y) for x, y, v in its if not v]
        ps = [(x, y) for x, y, v in its if v]
        f = phi([x for x, _ in ng], [y for _, y in ng])
        g = phi([not x for x, _ in ps], [not y for _, y in ps])
        lphi[(a, b)] = f
        rows.append(dict(camp="onprem", a=a, b=b, nneg=len(ng), ea=mean(x for x, _ in ng), eb=mean(y for _, y in ng),
                         both=mean(x and y for x, y in ng), phi=f, npos=len(ps), phipos=g,
                         eposa=mean(not x for x, _ in ps), eposb=mean(not y for _, y in ps)))
    lv = [v for v in lphi.values() if v is not None]
    M("EcLocalMeanPhi", f"{mean(lv):.2f}")
    M("EcLocalMinPhi", f"{min(lv):.2f}")
    M("EcLocalMaxPhi", f"{max(lv):.2f}")
    M("EcLocalNeffFive", f"{5 / (1 + 4 * mean(lv)):.1f}")
    strict = ["gpt-oss", "qwen3", "gemma4"]
    sv = [lphi[p] for p in itertools.combinations(strict, 2)]
    M("EcLocalStrictMeanPhi", f"{mean(sv):.2f}")
    M("EcLocalStrictNeff", f"{3 / (1 + 2 * mean(sv)):.1f}")
    lp = [r["phipos"] for r in rows if r["camp"] == "onprem" and r["phipos"] is not None]
    M("EcLocalMeanPhiPos", f"{mean(lp):.2f}")
    # FPR de um painel hipotético com os três juízes estritos (traduções avaliadas pelos três)
    tri = [d for d in T.values() if all(j in d for j in strict) and not d[strict[0]][1]]
    M("EcLocalStrictN", str(len(tri)))
    rts = [mean(d[j][0] for d in tri) for j in strict]
    M("EcLocalStrictBestFpr", pct(min(rts)))
    M("EcLocalStrictMajFprObs", pct(mean(sum(d[j][0] for j in strict) >= 2 for d in tri)))
    M("EcLocalStrictMajFprIndep", pct(maj_err_indep(rts)))

    def f2(x):
        if x is None:
            return "--"
        v = f"{x:.2f}".replace("-0.00", "0.00")
        return v.replace("-", "$-$")
    out = ["% Gerado por analysis/15_reliability_metrics.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Correlation of errors between pairs of judges, conditioned on the verifier label (recommended "
           "policy). Incorrect CLIs: error = approval; $e_a$, $e_b$: error rate of each judge; both: share of CLIs "
           "approved by both; $\\phi$: correlation of the two error indicators. Correct CLIs: error = rejection. "
           "Cloud: executions with three valid votes. On-premises: unique translations judged by both models "
           "(\\texttt{deepseek-r1} excluded: it approves every incorrect CLI). --: undefined (one judge never errs "
           "or always errs).}",
           "\\label{tab:error_corr}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{llrrrrrrr}", "\\toprule",
           " & & \\multicolumn{5}{c}{\\textbf{Incorrect CLIs}} & \\multicolumn{2}{c}{\\textbf{Correct CLIs}} \\\\",
           "\\cmidrule(lr){3-7}\\cmidrule(lr){8-9}",
           "\\textbf{Judge $a$} & \\textbf{Judge $b$} & $n$ & $e_a$ & $e_b$ & Both & $\\phi$ & $n$ & $\\phi$ \\\\",
           "\\midrule", "\\multicolumn{9}{l}{\\textit{Cloud campaign}} \\\\"]
    first_local = True
    for r in rows:
        if r["camp"] == "onprem" and first_local:
            out += ["\\midrule", "\\multicolumn{9}{l}{\\textit{On-premises campaign}} \\\\"]
            first_local = False
        out.append(f"\\texttt{{{r['a']}}} & \\texttt{{{r['b']}}} & {r['nneg']} & {num(r['ea'])} & {num(r['eb'])} & "
                   f"{num(r['both'])} & {f2(r['phi'])} & {r['npos']} & {f2(r['phipos'])} \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_error_corr.tex").write_text("\n".join(out) + "\n", encoding="utf-8")
    return rows


def main():
    cloud, cross, uniq = load()
    rgr = rogan_gladen(cloud, cross)
    pk = passk(cloud, cross, uniq)
    ec = error_corr(cloud, cross)
    (TABLES / "macros_reliability.tex").write_text(
        "% Gerado por analysis/15_reliability_metrics.py. Não editar à mão.\n" +
        "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in macros.items()), encoding="utf-8")
    for r in rgr:
        print(f"RG {r['camp']:6s} {r['t']:26s} obs={100*r['obs']:5.1f} ver={100*r['ver']:5.1f} "
              f"pooled={100*r['pooled']:6.1f} loto={100*r['loto']:6.1f} [{100*r['lo']:6.1f},{100*r['hi']:6.1f}]")
    for (camp, t), (v, j) in pk.items():
        print(f"PK {camp:6s} {t:26s} ver=" + " ".join(f"{100*x:5.1f}" for x in v) +
              "  jury=" + " ".join(f"{100*x:5.1f}" for x in j))
    for r in ec:
        print(f"EC {r['camp']:6s} {r['a']:22s} {r['b']:22s} nneg={r['nneg']:4d} ea={r['ea']:.3f} eb={r['eb']:.3f} "
              f"both={r['both']:.3f} phi={r['phi']} npos={r['npos']} phipos={r['phipos']}")
    for k, v in macros.items():
        if k.startswith(("Ec", "RgCloudJury", "RgCloudTau", "RgLocalTau", "RgCloudCi", "RgCloudOut", "Pk")) and \
                not k.startswith(("PkCloudG", "PkCloudC", "PkCloudD", "PkLocalG", "PkLocalQ", "PkLocalD", "PkLocalM")):
            print(k, v)


if __name__ == "__main__":
    main()
