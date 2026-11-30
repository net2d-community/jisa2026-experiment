"""Inferência com o cenário como unidade e sensibilidade regra a regra (revisão de 21/11, apontamentos 7 e 8;
parecer do Dionatan, itens 2 e 3).

1. Quantas combinações (tradutor, cenário) da nuvem têm resultado constante nas repetições (recomendada).
2. Contrastes de H1 e H2 com o cenário como unidade: taxa de acerto por cenário (todos os tradutores juntos) e
   teste de permutação exato dos rótulos de cenário (5 contra 5 cenários em H1, 6 contra 9 em H2). Não separa o
   efeito do tradutor, por isso é conservador.
3. gpt-5 contra claude-opus-4-6 por cenário (recomendada): melhor, pior, empate e teste exato de troca de sinais.
4. Acerto por tradutor da nuvem retirando uma regra de plataforma por vez da política recomendada.

Regras de denominador iguais às de 08_correctness.py: júri sem as execuções sem maioria e sem as de infraestrutura;
verificador sem as de infraestrutura; on-premises, verificador sobre as traduções únicas dos lotes cruzados e
"júri" como a aprovação média dos cinco juízes cruzados.

Entradas: results/analyzer_runs.csv, data/derived/verifier_clis.csv.
Saídas: paper/Tables/macros_scenario.tex, paper/Tables/tab_rule_sensitivity.tex (para o repositório),
        data/derived/scenario_contrasts.csv
"""
import csv
import itertools
import math
from collections import defaultdict
from statistics import mean

from common import DERIVED, ONPREM_ORDER, RESULTS, TABLES

VORDER = ["cisco", "arista", "huawei"]
L2, SVI = ("uc1", "uc2"), ("uc3", "uc4", "uc5")
EVALS = [("jury", "Jury"), ("strict", "Strict"), ("recomendada", "Rec"), ("lenient", "Len")]
# regras de plataforma da recomendada, identificadas pelo texto do achado do verificador
RULES = [("feature", "Feature", lambda f: "(SVI no NX-OS)" in f),
         ("ipv6_global", "Ipvsixglobal", lambda f: "global (VRP)" in f),
         ("ipv6_enable", "Ipvsixenable", lambda f: "na interface (VRP)" in f),
         ("vrp_ipv6", "Vrpipvsix", lambda f: "global (VRP)" in f or "na interface (VRP)" in f),
         ("vrp_name", "Vrpname", lambda f: "usada no lugar de" in f)]
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def pct(x):
    return f"{100 * x:.1f}\\%"


def pfmt(p):
    return f"{p:.2f}" if p >= 0.1 else f"{p:.3f}"


def pm(p):
    """p-valor para o texto, usado como $p$\\PMacro: '$<$0.001' ou '$=$0.049'."""
    return "$<$0.001" if p < 0.001 else f"$=${p:.3f}"


def perm_p(rates, group_a):
    """teste de permutação exato (bilateral) da diferença de médias entre os cenários do grupo A e os demais."""
    keys = list(rates)
    a_set = set(group_a)
    obs = mean(rates[k] for k in keys if k in a_set) - mean(rates[k] for k in keys if k not in a_set)
    n_a = len(a_set)
    hits = total = 0
    for comb in itertools.combinations(keys, n_a):
        c = set(comb)
        d = mean(rates[k] for k in keys if k in c) - mean(rates[k] for k in keys if k not in c)
        hits += abs(d) >= abs(obs) - 1e-12
        total += 1
    return obs, hits / total


def main():
    runs = list(csv.DictReader(open(RESULTS / "analyzer_runs.csv", encoding="utf-8")))
    fnd = {(r["scenario"], r["cli_sha256"]): [f for f in (r["findings_recomendada"] or "").split(" ; ") if f]
           for r in csv.DictReader(open(DERIVED / "verifier_clis.csv", encoding="utf-8"))}
    cloud = [r for r in runs if r["campaign"] == "cloud"]
    cross = [r for r in runs if r["campaign"] == "onprem" and r["is_self"] == "0"]
    uniq = {}
    for r in sorted(cross, key=lambda r: (r["judge"], r["run_name"])):
        uniq.setdefault((r["translator"], r["scenario"], r["repetition"]), r)
    uniq = list(uniq.values())
    assert len(uniq) == 900

    def ok(r, ev):
        if ev == "jury":
            return r["run_class"] == "correct"
        return r[f"analyzer_{ev}"] == "correct"

    def den(r, ev):
        if r["run_class"] == "excluded_infra":
            return False
        return not (ev == "jury" and r["run_class"] == "excluded_no_majority")

    # 1. combinações da nuvem com resultado constante (recomendada)
    cells = defaultdict(list)
    for r in cloud:
        if den(r, "recomendada"):
            cells[(r["translator"], r["scenario"])].append(ok(r, "recomendada"))
    M("ScCloudCells", str(len(cells)))
    M("ScCloudConstantCells", str(sum(len(set(v)) == 1 for v in cells.values())))

    # 2. taxa por cenário e contrastes por permutação
    def scen_rates(camp, ev):
        acc = defaultdict(list)
        if camp == "cloud":
            for r in cloud:
                if den(r, ev):
                    acc[r["scenario"]].append(ok(r, ev))
        elif ev == "jury":
            for r in cross:
                if den(r, ev):
                    acc[r["scenario"]].append(ok(r, ev))
        else:
            for r in uniq:
                acc[r["scenario"]].append(ok(r, ev))
        return {s: mean(v) for s, v in acc.items()}

    rows = []
    for camp, ck in (("cloud", "Cloud"), ("onprem", "Onprem")):
        for ev, ek in EVALS:
            rates = scen_rates(camp, ev)
            for a, b in (("cisco", "huawei"), ("arista", "huawei"), ("cisco", "arista")):
                sub = {s: v for s, v in rates.items() if s.split("_")[0] in (a, b)}
                d, p = perm_p(sub, [s for s in sub if s.startswith(a + "_")])
                rows.append(dict(campaign=camp, evaluator=ev, contrast=f"{a}-{b}", diff_pp=round(100 * d, 1),
                                 p=round(p, 4), units=len(sub)))
                M(f"Sc{ck}{ek}{a.title()}{b.title()}P", pfmt(p))
            d, p = perm_p(rates, [s for s in rates if s.split("_")[1] in L2])
            rows.append(dict(campaign=camp, evaluator=ev, contrast="L2-SVI", diff_pp=round(100 * d, 1),
                             p=round(p, 4), units=len(rates)))
            M(f"Sc{ck}{ek}HtwoP", pfmt(p))
    with open(DERIVED / "scenario_contrasts.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    M("ScMinP", pfmt(2 / 252))
    ah = [r["p"] for r in rows if r["contrast"] == "arista-huawei"]
    ch = [r["p"] for r in rows if r["contrast"] == "cisco-huawei" and r["evaluator"] in ("jury", "lenient")]
    M("ScAristaHuaweiPmin", pfmt(min(ah)))
    M("ScAristaHuaweiPmax", pfmt(max(ah)))
    M("ScCiscoHuaweiJuryLenPmin", pfmt(min(ch)))
    M("ScCiscoHuaweiJuryLenPmax", pfmt(max(ch)))

    # 3. gpt-5 contra claude-opus-4-6, por cenário (recomendada)
    def tr_scen(t):
        acc = defaultdict(list)
        for r in cloud:
            if r["translator"] == t and den(r, "recomendada"):
                acc[r["scenario"]].append(ok(r, "recomendada"))
        return {s: mean(v) for s, v in acc.items()}
    g, c = tr_scen("gpt-5"), tr_scen("claude-opus-4-6")
    diffs = [g[s] - c[s] for s in sorted(g)]
    nz = [d for d in diffs if abs(d) > 1e-12]
    obs = abs(sum(nz))
    hits = sum(abs(sum(s * d for s, d in zip(signs, nz))) >= obs - 1e-12
               for signs in itertools.product((1, -1), repeat=len(nz)))
    M("ScGptBetter", str(sum(d > 1e-12 for d in diffs)))
    M("ScGptWorse", str(sum(d < -1e-12 for d in diffs)))
    M("ScGptTied", str(sum(abs(d) <= 1e-12 for d in diffs)))
    M("ScGptSignP", f"{hits / 2 ** len(nz):.2f}")

    # 4. sensibilidade regra a regra (nuvem, recomendada)
    def rec_without(r, rule):
        if r["analyzer_recomendada"] == "correct":
            return True
        f = fnd.get((r["scenario"], r["cli_sha256"]))
        if not r["cli_sha256"] or not f:
            return False
        return all(rule(x) for x in f)
    trs = ["gpt-5", "claude-opus-4-6", "grok-4-1-fast-reasoning", "gemini-2.5-pro", "deepseek-chat"]
    sens = {}
    for t in trs:
        rs = [r for r in cloud if r["translator"] == t and den(r, "recomendada")]
        sens[t] = {"rec": mean(ok(r, "recomendada") for r in rs), "len": mean(ok(r, "lenient") for r in rs)}
        for rk, _, rule in RULES:
            sens[t][rk] = mean(rec_without(r, rule) for r in rs)
    tk = {"gpt-5": "Gpt", "claude-opus-4-6": "Claude", "grok-4-1-fast-reasoning": "Grok",
          "gemini-2.5-pro": "Gemini", "deepseek-chat": "Deepseek"}
    for t in trs:
        for rk, rn, _ in RULES:
            M(f"Rule{rn}{tk[t]}", pct(sens[t][rk]))
    cols = [("rec", "Recommended")] + [(rk, lab) for (rk, _, _), lab in zip(
        RULES, ["w/o feature", "w/o VRP ipv6", "w/o VRP ipv6 enable", "w/o VRP IPv6 (both)", "w/o VRP name"])] + \
        [("len", "Lenient")]
    out = ["% Gerado por analysis/13_scenario_inference.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Cloud campaign: end-to-end correctness by translator under the recommended policy with one "
           "platform rule removed at a time (VRP IPv6: the global \\texttt{ipv6} command, \\texttt{ipv6 enable} on "
           "the interface, or both; VRP name: \\texttt{description} instead of \\texttt{name}).}",
           "\\label{tab:rule_sensitivity}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{l" + "r" * len(cols) + "}", "\\toprule",
           "\\textbf{Translator} & " + " & ".join(f"\\textbf{{{lab}}}" for _, lab in cols) + " \\\\", "\\midrule"]
    for t in trs:
        out.append(f"\\texttt{{{t}}} & " + " & ".join(pct(sens[t][k]) for k, _ in cols) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_rule_sensitivity.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    # 5. nuvem contra o melhor local sem UC2 (recomendada; Discussão, comparação entre campanhas): por execução
    #    (teste z, execuções da nuvem contra traduções únicas locais) e por cenário (troca de sinais exata, 12 cenários)
    def flip_p(diffs):
        nz = [d for d in diffs if abs(d) > 1e-12]
        o = abs(sum(nz))
        return sum(abs(sum(s * d for s, d in zip(sg, nz))) >= o - 1e-12
                   for sg in itertools.product((1, -1), repeat=len(nz))) / 2 ** len(nz)

    def no_uc2(rs):
        rs = [r for r in rs if not r["scenario"].endswith("uc2") and den(r, "recomendada")]
        acc = defaultdict(list)
        for r in rs:
            acc[r["scenario"]].append(ok(r, "recomendada"))
        return sum(ok(r, "recomendada") for r in rs), len(rs), {s: mean(v) for s, v in acc.items()}

    loc = {t: no_uc2([r for r in uniq if r["translator"] == t]) for t in ONPREM_ORDER}
    best = max(loc, key=lambda t: loc[t][0] / loc[t][1])
    bk, bn, bs = loc[best]
    M("XcNoUcTwoBestLocal", best)
    M("XcNoUcTwoBestLocalRec", pct(bk / bn))
    for t in trs:
        k, n, s = no_uc2([r for r in cloud if r["translator"] == t])
        pp = (k + bk) / (n + bn)
        zz = (k / n - bk / bn) / math.sqrt(pp * (1 - pp) * (1 / n + 1 / bn))
        M(f"XcNoUcTwo{tk[t]}Rec", pct(k / n))
        M(f"XcNoUcTwo{tk[t]}RunP", pm(math.erfc(abs(zz) / math.sqrt(2))))
        M(f"XcNoUcTwo{tk[t]}ScenP", pm(flip_p([s[x] - bs[x] for x in sorted(s)])))
        print(f"sem UC2: {t:26s} {macros[f'XcNoUcTwo{tk[t]}Rec']} contra {best} {macros['XcNoUcTwoBestLocalRec']}: "
              f"p execução {macros[f'XcNoUcTwo{tk[t]}RunP']}, p cenário {macros[f'XcNoUcTwo{tk[t]}ScenP']}")

    (TABLES / "macros_scenario.tex").write_text(
        "% Gerado por analysis/13_scenario_inference.py. Não editar à mão.\n" +
        "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in macros.items()), encoding="utf-8")
    for r in rows:
        print(f"{r['campaign']:6s} {r['evaluator']:11s} {r['contrast']:13s} {r['diff_pp']:+6.1f}  p={r['p']:.4f}")
    for k in ("ScCloudConstantCells", "ScGptBetter", "ScGptWorse", "ScGptTied", "ScGptSignP"):
        print(k, macros[k])
    for t in trs:
        print(f"{t:26s}", "  ".join(f"{k}={100 * v:.1f}" for k, v in sens[t].items()))


if __name__ == "__main__":
    main()
