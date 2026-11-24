"""Ablação do prompt do juiz e rejulgamento da nuvem (experiments/rejudge.py).

Conjunto: as 179 CLIs distintas da campanha em nuvem, ponderadas pelo número de execuções (684 no total).
Variantes do prompt do juiz: A (original da campanha local), B (instrução sobre pré-requisitos de plataforma),
C (B + lista de referência). Juízes: gpt-oss e qwen3 (3 votos, maioria simples, como na campanha local) e,
se houver resultados, o Opus 5.5 (1 voto). A variante A com os juízes locais é também o rejulgamento da nuvem.

As variantes são comparadas entre si na mesma rodada: a validação (execuções locais rejulgadas na rtx5080-2)
reproduz os tokens de prompt e o veredito das execuções unânimes, mas não a geração bit a bit.

Entradas: experiments/sets/{cloud_distinct,validation_*}.jsonl, experiments/results/*.jsonl
Saídas: paper/Tables/tab_rejudge.tex, paper/Tables/macros_rejudge.tex, data/derived/rejudge_items.csv
"""
import csv
import json
from collections import Counter, defaultdict

from common import DERIVED, ROOT, TABLES

EXP = ROOT / "experiments"
SETS, RES = EXP / "sets", EXP / "results"
VARIANTS = ["A", "B", "C"]
# (nome do arquivo, nome curto para macros, rótulo na tabela)
JUDGES = [("gpt-oss_20b", "Gptoss", "gpt-oss"), ("qwen3_14b", "Qwen", "qwen3"),
          ("claude-opus-5-5_high", "Opus", "Opus 5.5")]
KINDS = [("correct", "Correct"),
         ("platform_feature", "NX-OS: no \\texttt{feature}"),
         ("platform_vrp_ipv6", "VRP: no IPv6 enable"),
         ("platform_vrp_name", "VRP: no \\texttt{name}"),
         ("content", "Content errors")]
KEY = {"correct": "Correct", "platform_feature": "Feature", "platform_vrp_ipv6": "VrpIpvSix",
       "platform_vrp_name": "VrpName", "content": "Content"}
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def pct(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}\\%"


def num(x, d=1):
    """Célula da tabela: porcentagem sem o símbolo (o cabeçalho indica %)."""
    return "--" if x is None else f"{100 * x:.{d}f}"


def load(path):
    return [json.loads(line) for line in open(path)] if path.exists() else []


def panel(verdicts, slots):
    """Maioria simples dos votos válidos; None se os válidos não formam maioria (sai do denominador)."""
    need = slots // 2 + 1
    fav, unf = verdicts.count("correct"), verdicts.count("incorrect")
    return 1 if fav >= need else 0 if unf >= need else None


def rate(items, verdict, sel):
    """Fração ponderada (execuções) aprovada entre os itens selecionados com veredito válido."""
    num = den = 0
    for it in items:
        v = verdict.get(it["id"])
        if sel(it) and v is not None:
            den += it["weight"]
            num += it["weight"] * v
    return (num / den if den else None), den


def main():
    items = load(SETS / "cloud_distinct.jsonl")
    M("RjNItems", f"{len(items)}")
    M("RjNExec", f"{sum(i['weight'] for i in items):,}")
    for k, _ in KINDS:
        sel = [i for i in items if i["error_kind"] == k]
        key = KEY[k]
        M(f"RjN{key}", f"{len(sel)}")
        M(f"RjW{key}", f"{sum(i['weight'] for i in sel):,}")

    # júri da nuvem (registrado): veredito por execução; execuções sem maioria ficam de fora
    cols = []
    jury = {}
    for it in items:
        vs = [1 if v == "correct" else 0 for v in it["cloud_jury"] if v]
        jury[it["id"]] = vs
    cols.append(("Cloud jury", "logged", "Jury", None))

    verdicts = {}
    for fname, short, label in JUDGES:
        for var in VARIANTS:
            recs = load(RES / f"cloud_distinct__{fname}__{var}.jsonl")
            if not recs:
                continue
            slots = max(r["slot"] for r in recs)
            by = defaultdict(list)
            for r in recs:
                by[r["item_id"]].append(r["verdict"] or "")
            missing = [i["id"] for i in items if len(by[i["id"]]) < slots]
            if missing:
                print(f"aviso: {fname} {var} incompleto ({len(missing)} CLIs sem todos os votos); fora da tabela")
                continue
            verdicts[(short, var)] = {iid: panel(v, slots) for iid, v in by.items()}
            errs = sum(1 for r in recs if not r["verdict"])
            nomaj = sum(1 for v in verdicts[(short, var)].values() if v is None)
            M(f"Rj{short}{var}Errors", f"{errs}")
            M(f"Rj{short}{var}NoMaj", f"{nomaj}")
            M(f"Rj{short}{var}Length", f"{sum(1 for r in recs if r.get('done_reason') == 'length')}")
            cols.append((label, var, short, (short, var)))

    def col_rate(c, sel):
        if c[3] is None:  # júri: por execução
            num = sum(sum(jury[i["id"]]) for i in items if sel(i))
            den = sum(len(jury[i["id"]]) for i in items if sel(i))
            return (num / den if den else None), den
        return rate(items, verdicts[c[3]], sel)

    def is_inc(i):
        return i["verifier_recomendada"] == 0

    rows = []
    for k, label in KINDS:
        rows.append((label, [col_rate(c, lambda i, k=k: i["error_kind"] == k)[0] for c in cols]))
    fpr = [col_rate(c, is_inc) for c in cols]
    fnr = [col_rate(c, lambda i: i["verifier_recomendada"] == 1) for c in cols]
    fnr = [(None if r is None else 1 - r, d) for r, d in fnr]
    plat = [col_rate(c, lambda i: i["error_kind"].startswith("platform"))[0] for c in cols]
    # contra a execução (Cisco e Arista)
    efpr = [col_rate(c, lambda i: i["exec_ok"] == 0)[0] for c in cols]
    efnr = [col_rate(c, lambda i: i["exec_ok"] == 1)[0] for c in cols]
    efnr = [None if r is None else 1 - r for r in efnr]
    uc2 = [col_rate(c, lambda i: i["verifier_recomendada"] == 1 and i["scenario"].endswith("uc2"))[0] for c in cols]
    uc2 = [None if r is None else 1 - r for r in uc2]
    M("RjNExecInc", f"{sum(i['weight'] for i in items if is_inc(i)):,}")
    M("RjNExecLab", f"{sum(i['weight'] for i in items if i['exec_ok'] is not None):,}")

    for j, c in enumerate(cols):
        tag = f"Rj{c[2]}{c[1] if c[3] else ''}"
        M(f"{tag}Fpr", pct(fpr[j][0]))
        M(f"{tag}Fnr", pct(fnr[j][0]))
        M(f"{tag}Plat", pct(plat[j]))
        M(f"{tag}ExFpr", pct(efpr[j]))
        M(f"{tag}ExFnr", pct(efnr[j]))
        M(f"{tag}UcTwoFnr", pct(uc2[j]))
        for (k, _), (_, vals) in zip(KINDS, rows):
            M(f"{tag}{KEY[k]}", pct(vals[j]))

    # intermediário: veredito por CLI
    with open(DERIVED / "rejudge_items.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        keys = [c[3] for c in cols if c[3]]
        w.writerow(["id", "scenario", "weight", "error_kind", "verifier_recomendada", "exec_ok", "cloud_jury_fav",
                    "cloud_jury_n"] + [f"{s}_{v}" for s, v in keys])
        for it in items:
            w.writerow([it["id"], it["scenario"], it["weight"], it["error_kind"], it["verifier_recomendada"],
                        it["exec_ok"], sum(jury[it["id"]]), len(jury[it["id"]])]
                       + ["" if verdicts[k].get(it["id"]) is None else verdicts[k][it["id"]] for k in keys])

    # tabela (transposta: juízes e variantes nas linhas, para caber numa coluna do formato de duas colunas)
    short_kind = {"correct": "Corr.", "platform_feature": "No feat.", "platform_vrp_ipv6": "No IPv6",
                  "platform_vrp_name": "No name", "content": "Cont."}
    sizes = "; ".join(f"{short_kind[k]} {sum(1 for i in items if i['error_kind'] == k)}/"
                      f"{sum(i['weight'] for i in items if i['error_kind'] == k)}" for k, _ in KINDS)
    body, prev = [], None
    for j, c in enumerate(cols):
        judge = "Jury" if c[3] is None else c[0]
        nvar = sum(1 for x in cols if x[0] == c[0])
        if prev is not None and judge != prev:
            body.append("\\midrule")
        first = judge != prev
        lab = (f"\\multirow{{{nvar}}}{{*}}{{{judge}}}" if nvar > 1 else judge) if first else ""
        var = "log" if c[3] is None else c[1]
        vals = [rows[k][1][j] for k in range(len(KINDS))] + [fpr[j][0], fnr[j][0], efpr[j]]
        body.append(f"{lab} & {var} & " + " & ".join(num(v) for v in vals) + " \\\\")
        prev = judge
    tex = [
        "\\begin{table}[t]",
        "\\centering",
        "\\caption{Re-judging the cloud CLIs: approval rate (\\%) by CLI type and error rates (\\%), weighted by "
        "runs, for the logged cloud jury and for three judges re-run under judge-prompt variants (A: original; "
        "B: platform-prerequisite instruction; C: B plus a reference list). Local judges: majority of three votes, "
        "CLIs without a majority excluded; Opus 5.5: one vote. CLI types (distinct/runs): " + sizes + ". "
        "Jury: logged verdicts of the cloud jury; Corr.: correct under the recommended policy; No feat.: NX-OS without \\texttt{feature interface-vlan}; "
        "No IPv6: VRP without IPv6 enablement; No name: VRP with \\texttt{description} instead of \\texttt{name}; Cont.: content errors. "
        "FPR/FNR against the recommended policy; FPR\\textsubscript{ex} against execution (Cisco and Arista only).}",
        "\\label{tab:rejudge}",
        "\\footnotesize",
        "\\setlength{\\tabcolsep}{2.2pt}",
        "\\resizebox{\\columnwidth}{!}{%",
        "\\begin{tabular}{llrrrrrrrr}",
        "\\toprule",
        " & & \\multicolumn{5}{c}{Approval by CLI type} & \\multicolumn{3}{c}{Error rates} \\\\",
        "\\cmidrule(lr){3-7} \\cmidrule(lr){8-10}",
        " & & & No & No & No & & & & \\\\",
        "Judge & Var. & Corr. & feat. & IPv6 & name & Cont. & FPR & FNR & FPR\\textsubscript{ex} \\\\",
        "\\midrule",
        *body,
        "\\bottomrule",
        "\\end{tabular}}",
        "\\end{table}",
    ]
    (TABLES / "tab_rejudge.tex").write_text("\n".join(tex) + "\n")

    # validação (execuções locais rejulgadas)
    tot = dict(tok=0, tokeq=0, una=0, unaeq=0, split=0, spliteq=0)
    for fname, short, label in JUDGES[:2]:
        sname = label
        vitems = {i["id"]: i for i in load(SETS / f"validation_{sname}.jsonl")}
        recs = load(RES / f"validation_{sname}__{fname}__A.jsonl")
        if not recs:
            continue
        by = defaultdict(list)
        for r in recs:
            by[r["item_id"]].append(r["verdict"] or "")
            if r.get("prompt_tokens") is not None:
                tot["tok"] += 1
                tot["tokeq"] += r["prompt_tokens"] == r["logged_prompt_tokens"]
        for iid, it in vitems.items():
            logged = [s["verdict"] for s in it["logged_slots"] if not s["error"]]
            unanimous = len(logged) == 3 and len(set(logged)) == 1
            same = panel(by[iid], 3) == (1 if it["logged_panel"] == "correct" else 0)
            k = "una" if unanimous else "split"
            tot[k] += 1
            tot[k + "eq"] += same
    M("RjValTok", f"{tot['tokeq']}")
    M("RjValTokN", f"{tot['tok']}")
    M("RjValUna", f"{tot['unaeq']}")
    M("RjValUnaN", f"{tot['una']}")
    M("RjValSplit", f"{tot['spliteq']}")
    M("RjValSplitN", f"{tot['split']}")

    # validação por juiz local (todos os seis): mesmos papéis e sementes registrados na campanha
    VAL = [("gpt-oss", "gpt-oss_20b", "Gptoss"), ("qwen3", "qwen3_14b", "Qwen"), ("gemma4", "gemma4_e4b", "Gemma"),
           ("ministral3", "ministral-3_14b", "Ministral"), ("cogito", "cogito_14b", "Cogito"),
           ("deepseek-r1", "deepseek-r1_14b", "Deepseek")]
    allv = dict(tok=0, tokeq=0, una=0, unaeq=0, split=0, spliteq=0, increj=0, incn=0, n=0)
    for sname, fname, key in VAL:
        vitems = {i["id"]: i for i in load(SETS / f"validation_{sname}.jsonl")}
        recs = load(RES / f"validation_{sname}__{fname}__A.jsonl")
        if not recs or len(recs) < 3 * len(vitems):
            print(f"validação {sname}: sem resultados completos")
            continue
        t = dict(tok=0, tokeq=0, una=0, unaeq=0, split=0, spliteq=0, increj=0, incn=0)
        by = defaultdict(list)
        for r in recs:
            by[r["item_id"]].append(r["verdict"] or "")
            if r.get("prompt_tokens") is not None:
                t["tok"] += 1
                t["tokeq"] += r["prompt_tokens"] == r["logged_prompt_tokens"]
        for iid, it in vitems.items():
            logged = [x["verdict"] for x in it["logged_slots"] if not x["error"]]
            unanimous = len(logged) == 3 and len(set(logged)) == 1
            new = panel(by[iid], 3)
            k = "una" if unanimous else "split"
            t[k] += 1
            t[k + "eq"] += new == (1 if it["logged_panel"] == "correct" else 0)
            if it["verifier_recomendada"] == 0 and it["logged_panel"] == "correct":
                t["incn"] += 1
                t["increj"] += new == 0
        for k2, v in (("Tok", t["tokeq"]), ("TokN", t["tok"]), ("Una", t["unaeq"]), ("UnaN", t["una"]),
                      ("Split", t["spliteq"]), ("SplitN", t["split"]), ("IncRej", t["increj"]), ("IncN", t["incn"])):
            M(f"RjVal{key}{k2}", f"{v}")
        print(f"validação {sname}: tokens {t['tokeq']}/{t['tok']}, unânimes {t['unaeq']}/{t['una']}, "
              f"divergentes {t['spliteq']}/{t['split']}, incorretas aprovadas no log e reprovadas agora "
              f"{t['increj']}/{t['incn']}")
        if key != "Deepseek":
            allv["n"] += 1
            for k2 in ("tok", "tokeq", "una", "unaeq", "split", "spliteq", "increj", "incn"):
                allv[k2] += t[k2]
    if allv["n"] == 5:  # os cinco juízes que não são o deepseek-r1
        M("RjValFiveTok", f"{allv['tokeq']:,}")
        M("RjValFiveTokN", f"{allv['tok']:,}")
        M("RjValFiveUna", f"{allv['unaeq']}")
        M("RjValFiveUnaN", f"{allv['una']}")
        M("RjValFiveSplit", f"{allv['spliteq']}")
        M("RjValFiveSplitN", f"{allv['split']}")
        M("RjValFiveIncRej", f"{allv['increj']}")
        M("RjValFiveIncN", f"{allv['incn']}")

    out = ["% gerado por analysis/16_rejudge.py; não editar"]
    out += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()]
    (TABLES / "macros_rejudge.tex").write_text("\n".join(out) + "\n")
    print("\n".join(tex))
    print({k: v for k, v in macros.items() if k.startswith("RjVal")})


if __name__ == "__main__":
    main()
