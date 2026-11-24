"""Validação do verificador determinístico: tabela de requisitos, sanidade e análise de mutação.

Os operadores de mutação são os mesmos de analyzer/run_all.py (seção 2), copiados sem alteração de
lógica; o núcleo analyzer/dsm2cli_verifier.py não é alterado.

Entrada: analyzer/scenarios/ (01_build_runs.py).
Saídas:
  - results/requirements_table.csv (VERSIONADO): requisitos por cenário, sintaxe aceita, categoria se
    ausente e políticas que exigem cada requisito (corrige o rótulo antigo "estrutural (só strict)"
    de analyzer/out/tabela_requisitos.csv: os pré-requisitos são exigidos na recomendada e na strict)
  - data/derived/mutation_detail.csv: cada mutante e se foi detectado em cada política
  - paper/Tables/tab_verifier_validation.tex: detecção por operador e política
  - paper/Tables/macros_verifier.tex: números citados no texto
"""
import csv
import json
import re
from collections import defaultdict

from common import DERIVED, POLICIES, RESULTS, SCENARIOS, TABLES
from dsm2cli_verifier import POLICIES as VPOL
from dsm2cli_verifier import SYNTAX, derive_requirements, platform_of, reference_cli, verify

# --- operadores de mutação (idênticos a analyzer/run_all.py) ----------------------------------
FORBID_INS = {"cisco": ["copy running-config startup-config", "show running-config", "configure terminal"],
              "arista": ["write memory", "show running-config", "configure terminal"],
              "huawei": ["save", "display current-configuration", "system-view"]}
EXTRA_INS = {"cisco": ["mtu 9216", "spanning-tree port type edge"],
             "arista": ["mtu 9214", "spanning-tree portfast"],
             "huawei": ["stp edged-port enable", "jumboframe enable 9216"]}
ENABLE = {"cisco": "no shutdown", "arista": "no shutdown", "huawei": "undo shutdown"}


def value_mutations(line):
    outs = []
    toks = line.split(" ")
    for i, tk in enumerate(toks):
        if re.fullmatch(r"\d+", tk) and i > 0:
            t2 = list(toks); t2[i] = str(int(tk) + 1); outs.append(" ".join(t2))
        m = re.fullmatch(r"(\d+\.\d+\.\d+\.)(\d+)(/\d+)?", tk)
        if m:
            t2 = list(toks); t2[i] = f"{m.group(1)}{int(m.group(2)) % 250 + 3}{m.group(3) or ''}"
            outs.append(" ".join(t2))
        m = re.fullmatch(r"([0-9a-f:]+::)(\d+)(/\d+)?", tk, flags=re.I)
        if m:
            t2 = list(toks); t2[i] = f"{m.group(1)}{int(m.group(2)) + 7}{m.group(3) or ''}"
            outs.append(" ".join(t2))
    low = line.lower()
    if low.startswith("description ") or low.startswith("name "):
        k, v = line.split(" ", 1)
        outs.append(f"{k} {v}-x")
    return outs


def mutants(cli, p):
    out = []
    ctx_entry = lambda l: l.lower().startswith(("interface ", "vlan ")) and " name " not in l.lower()
    for i, l in enumerate(cli):
        if ctx_entry(l) or l.lower() in ("quit", "exit", "vlan batch"):
            continue
        if l.lower() in ("feature interface-vlan", "ipv6", "ipv6 enable"):
            out.append(("M1b", "structural", cli[:i] + cli[i + 1:]))
        else:
            out.append(("M1", "omission", cli[:i] + cli[i + 1:]))
        for v in value_mutations(l):
            if v != l:
                out.append(("M2", "divergence", cli[:i] + [v] + cli[i + 1:]))
    for c in FORBID_INS[p]:
        out.append(("M3", "extraneous", cli + [c]))
    en = ENABLE[p]
    if en in cli:
        out.append(("M4", "structural", [en] + [x for x in cli if x != en]))
    idx = next((i for i, x in enumerate(cli) if x.lower().startswith("interface ")), None)
    if idx is not None:
        for c in EXTRA_INS[p]:
            out.append(("M5", "extraneous", cli[:idx + 1] + [c] + cli[idx + 1:]))
    for i in range(len(cli) - 1):
        if cli[i].lower().startswith("vlan ") and cli[i + 1].lower().startswith("name "):
            out.append(("M6", "structural", cli[:i] + [cli[i] + " " + cli[i + 1]] + cli[i + 2:]))
            break
    return out


# descrição (inglês) de cada operador e a quais políticas ele viola por definição
OPERATORS = {
    "M1": ("Remove a requirement-bearing line", "omission", {"strict", "recomendada", "lenient"}),
    "M1b": ("Remove a platform prerequisite", "structural", {"strict", "recomendada"}),
    "M2": ("Change one value (VLAN, address, name, text)", "divergence", {"strict", "recomendada", "lenient"}),
    "M3": ("Append a session or operational command", "extraneous", {"strict", "recomendada", "lenient"}),
    "M4": ("Move the enable command out of the interface", "structural", {"strict", "recomendada", "lenient"}),
    "M5": ("Insert unrequested interface configuration", "extraneous", {"strict"}),
    "M6": ("Merge \\texttt{vlan} and \\texttt{name} in one line", "structural", {"strict", "recomendada", "lenient"}),
}
POL_EN = {"strict": "Strict", "recomendada": "Recommended", "lenient": "Lenient"}
# versão curta para a tabela de uma coluna (corte de páginas)
SHORT = {"M1": "Remove requirement line", "M1b": "Remove prerequisite", "M2": "Change one value",
         "M3": "Append session command", "M4": "Move enable out of interface", "M5": "Add unrequested config",
         "M6": "Merge \\texttt{vlan} and \\texttt{name}"}
CAT_SHORT = {"omission": "om.", "divergence": "div.", "extraneous": "ext.", "structural": "str."}
POL_SHORT = {"strict": "Strict", "recomendada": "Rec.", "lenient": "Len."}
TAB_POLICIES = ["lenient", "recomendada", "strict"]


def main():
    scen = {p.stem: json.loads(p.read_text()) for p in sorted(SCENARIOS.glob("*.json"))}

    # tabela de requisitos
    n_dsm = n_pre = 0
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / "requirements_table.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["scenario", "platform", "requirement", "dsm_path", "kind", "expected", "context", "source",
                    "accepted_syntax", "category_if_missing", "required_by_policies"])
        for sid, d in scen.items():
            p = platform_of(d["device"]["manufacturer"])
            for r in derive_requirements(d["dsm"], p):
                pre = r.source == "prereq"
                n_pre += pre
                n_dsm += not pre
                req_by = [pn for pn in POLICIES if not pre or VPOL[pn]["require_platform_prereqs"]]
                exp = r.expected if isinstance(r.expected, str) else json.dumps(r.expected, ensure_ascii=False)
                w.writerow([sid, p, r.rid, r.dsm_path, r.kind, exp, r.context, r.source,
                            " | ".join(SYNTAX[p].get(r.kind, [])), "structural" if pre else "omission",
                            "|".join(req_by)])

    # sanidade e mutação
    sanity_ok = defaultdict(int)
    stats = defaultdict(lambda: [0, 0, 0])  # (pol, op) -> [n, detectados, categoria correta]
    rows = []
    for sid, d in scen.items():
        p = platform_of(d["device"]["manufacturer"])
        ref = reference_cli(d["dsm"], p)
        for pn in POLICIES:
            sanity_ok[pn] += verify(d["dsm"], p, ref, VPOL[pn]).correct
        for op, exp, mcli in mutants(ref, p):
            for pn in POLICIES:
                a = verify(d["dsm"], p, mcli, VPOL[pn])
                det, cat = (not a.correct), exp in a.categories
                s = stats[(pn, op)]
                s[0] += 1; s[1] += det; s[2] += cat
                rows.append([sid, p, pn, op, exp, int(det), int(cat), "|".join(a.categories)])
    with open(DERIVED / "mutation_detail.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["scenario", "platform", "policy", "operator", "expected_category", "detected",
                    "category_correct", "categories_found"])
        w.writerows(rows)

    n_scen = len(scen)
    assert all(sanity_ok[pn] == n_scen for pn in POLICIES), f"referência reprovada: {dict(sanity_ok)}"
    n_mut = {pn: sum(stats[(pn, op)][0] for op in OPERATORS) for pn in POLICIES}
    assert len(set(n_mut.values())) == 1
    # mutantes que violam a política devem ser todos detectados e na categoria certa;
    # os que não violam (por definição da política) não devem ser detectados
    viol, viol_ok = defaultdict(int), defaultdict(int)
    for (pn, op), (n, det, cat) in stats.items():
        if pn in OPERATORS[op][2]:
            viol[pn] += n
            viol_ok[pn] += min(det, cat)
            assert det == n and cat == n, f"{pn}/{op}: {det}/{n} detectados, {cat} na categoria"
        else:
            assert det == 0, f"{pn}/{op}: mutante fora da política detectado"

    # tabela LaTeX
    with open(TABLES / "tab_verifier_validation.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/05_verifier_validation.py. Não editar à mão.\n")
        fh.write("\\begin{table}[!htp]\n\\centering\n\\small\n")
        fh.write("\\caption{Mutation analysis of the verifier: mutants generated from the reference CLI of each "
                 "of the " + str(n_scen) + " scenarios, and mutants rejected under each policy. Expected category: "
                 "om.~\\texttt{omission}, div.~\\texttt{divergence}, ext.~\\texttt{extraneous}, "
                 "str.~\\texttt{structural}. A dash marks operators that, by definition, do not violate the policy; "
                 "none of those mutants is rejected. Every rejected mutant is assigned the expected category.}\n")
        fh.write("\\label{tab:verifier_validation}\n\\setlength{\\tabcolsep}{3pt}\n\\adjustbox{max width=\\linewidth}{\n")
        fh.write("\\begin{tabular}{llcr" + "c" * len(TAB_POLICIES) + "}\n\\toprule\n")
        fh.write("\\textbf{Op.} & \\textbf{Mutation} & \\textbf{Cat.} & $n$ & "
                 + " & ".join(f"\\textbf{{{POL_SHORT[pn]}}}" for pn in TAB_POLICIES) + " \\\\\n\\midrule\n")
        for op, (desc, cat, pols) in OPERATORS.items():
            n = stats[(TAB_POLICIES[0], op)][0]
            cells = [f"{stats[(pn, op)][1]}/{n}" if pn in pols else "--" for pn in TAB_POLICIES]
            fh.write(f"{op} & {SHORT[op]} & {CAT_SHORT[cat]} & {n} & " + " & ".join(cells) + " \\\\\n")
        fh.write("\\midrule\n")
        fh.write(f"\\multicolumn{{3}}{{l}}{{Total (violating mutants)}} & {n_mut['strict']} & "
                 + " & ".join(f"{viol_ok[pn]}/{viol[pn]}" for pn in TAB_POLICIES) + " \\\\\n")
        fh.write("\\bottomrule\n\\end{tabular}\n}\n\\end{table}\n")

    macros = {
        "VerifScenarios": str(n_scen),
        "VerifReqDSM": str(n_dsm),
        "VerifReqPrereq": str(n_pre),
        "VerifReqTotal": str(n_dsm + n_pre),
        "VerifOperators": str(len(OPERATORS)),
        "VerifMutants": str(n_mut["strict"]),
        "VerifViolLenient": str(viol["lenient"]),
        "VerifViolRecommended": str(viol["recomendada"]),
        "VerifViolStrict": str(viol["strict"]),
    }
    with open(TABLES / "macros_verifier.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/05_verifier_validation.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    for (pn, op), (n, det, cat) in sorted(stats.items()):
        print(f"{pn:12s} {op:4s} {det:3d}/{n:3d} detectados, {cat:3d} na categoria")
    print(macros)


if __name__ == "__main__":
    main()
