"""Validação por execução: todas as CLIs distintas de Cisco NX-OS e Arista EOS (as duas campanhas) aplicadas em
laboratório (containerlab: Nexus 9000v com NX-OS 9.3(14) e cEOS-lab 4.34.9.2M), a partir do estado de fábrica.
O oráculo de execução compara o estado resultante (lido em JSON) com cada campo do DSM.

Compara o oráculo com as três políticas do verificador (por CLI distinta) e com os juízes (por execução).

Entradas: lab/results/exec_{cisco,arista}.csv (lab/run_exec.py), data/derived/verifier_clis.csv,
          data/derived/runs.csv, results/analyzer_runs.csv.
Saídas: results/lab_execution.csv, paper/Tables/tab_execution.tex, paper/Tables/macros_exec.tex,
        data/derived/exec_disagreements.csv
"""
import csv
import json
from collections import Counter

from common import CLOUD_JUDGES, DERIVED, ONPREM_ORDER, RESULTS, ROOT, TABLES

LAB = ROOT / "lab" / "results"
POL = [("strict", "Strict"), ("recomendada", "Recommended"), ("lenient", "Lenient")]
VEND = [("cisco", "Cisco NX-OS"), ("arista", "Arista EOS")]
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def key(s):
    return "".join(ch for ch in s.title() if ch.isalpha())


def pct(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}\\%"


def cohen(pairs):
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    pa = sum(a for a, _ in pairs) / n
    pb = sum(b for _, b in pairs) / n
    pe = pa * pb + (1 - pa) * (1 - pb)
    return (po - pe) / (1 - pe) if pe < 1 else 0.0


def conf(pairs):
    """pairs: (avaliador aprova, execução correta)."""
    n = len(pairs)
    tp = sum(a and e for a, e in pairs)
    fp = sum(a and not e for a, e in pairs)
    fn = sum((not a) and e for a, e in pairs)
    tn = n - tp - fp - fn
    return dict(n=n, agree=(tp + tn) / n, kappa=cohen(pairs), fp=fp, fn=fn, tp=tp, tn=tn,
                fpr=fp / (fp + tn) if fp + tn else None, fnr=fn / (fn + tp) if fn + tp else None,
                appr=(tp + fp) / n)


def vset(s):
    out = set()
    for part in str(s).replace(" ", "").split(","):
        if part.upper() == "ALL":
            out |= set(range(1, 4095))
        elif part and part.lower() != "none":
            a, _, b = part.partition("-")
            out |= set(range(int(a), int(b or a) + 1))
    return out


def variants(e):
    """oráculos alternativos a partir do estado bruto do log: lista de VLANs do trunk que contém a do DSM
    (em vez de igual) e descrição com aspas tolerada."""
    sc, sha = e["scenario"], e["cli_sha256"]
    txt = (LAB / "exec" / sc / f"{sha[:12]}.txt").read_text()
    raw = json.loads(txt.split("### RAW\n", 1)[1])
    ok = json.loads(e["reqs_json"])
    it = json.loads((ROOT / "analyzer" / "scenarios" / f"{sc}.json").read_text())["dsm"]["interface"]
    sup, quo = dict(ok), dict(ok)
    if "if.tagged_vlans" in ok and not ok["if.tagged_vlans"]:
        sup["if.tagged_vlans"] = {v["vid"] for v in it["tagged_vlans"]} <= vset(raw.get("allowed"))
    if "if.description" in ok and not ok["if.description"]:
        j = raw.get("if") or {}
        if sc.startswith("cisco"):
            r = (j.get("TABLE_interface") or {}).get("ROW_interface") or {}
            d = r.get("svi_desc", r.get("desc"))
        else:
            d = ((j.get("interfaces") or {}).get(it["name"]) or {}).get("description")
        quo["if.description"] = d is not None and d.strip("\"'") == it["description"]
    both = {k: sup[k] or quo[k] for k in ok}
    return int(all(sup.values())), int(all(quo.values())), int(all(both.values()))


def main():
    ex = {}
    for v, _ in VEND:
        for r in csv.DictReader(open(LAB / f"exec_{v}.csv")):
            r["exec_superset"], r["exec_quotes"], r["exec_both"] = variants(r)
            ex[(r["scenario"], r["cli_sha256"])] = r
    vc = {(r["scenario"], r["cli_sha256"]): r for r in csv.DictReader(open(DERIVED / "verifier_clis.csv"))
          if r["scenario"].split("_")[0] in dict(VEND)}
    assert set(vc) == set(ex), (len(vc), len(ex))

    rows = []
    for k, e in sorted(ex.items()):
        v = vc[k]
        rows.append(dict(scenario=k[0], vendor=k[0].split("_")[0], uc=k[0].split("_")[1], cli_sha256=k[1],
                         n_lines=int(e["n_lines"]), n_rejected=int(e["n_rejected"]), rejected=e["rejected"],
                         exec_ok=int(e["exec_ok"]), exec_trunk_superset=e["exec_superset"],
                         exec_quotes_ok=e["exec_quotes"], exec_lenient_oracle=e["exec_both"],
                         failed_reqs=e["failed_reqs"],
                         **{f"verifier_{p}": int(v[f"correct_{p}"]) for p, _ in POL}))
    with open(RESULTS / "lab_execution.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
    by = {(r["scenario"], r["cli_sha256"]): r for r in rows}

    # verificador x execução (por CLI distinta)
    pol = {}
    for p, _ in POL:
        for v, _ in VEND + [("all", "")]:
            rs = [r for r in rows if v == "all" or r["vendor"] == v]
            pol[(p, v)] = conf([(bool(r[f"verifier_{p}"]), bool(r["exec_ok"])) for r in rs])
    n = {v: len([r for r in rows if r["vendor"] == v]) for v, _ in VEND}
    M("ExCLIs", f"{len(rows):,}")
    M("ExCisco", str(n["cisco"]))
    M("ExArista", str(n["arista"]))
    M("ExOkAll", pct(sum(r["exec_ok"] for r in rows) / len(rows)))
    for v, _ in VEND:
        rs = [r for r in rows if r["vendor"] == v]
        M("ExOk" + key(v), pct(sum(r["exec_ok"] for r in rs) / len(rs)))
        M("ExErrFree" + key(v), pct(sum(r["n_rejected"] == 0 for r in rs) / len(rs)))
    M("ExErrFreeAll", pct(sum(r["n_rejected"] == 0 for r in rows) / len(rows)))
    for p, _ in POL:
        for v, _ in VEND + [("all", "")]:
            c = pol[(p, v)]
            k = "Ex" + key(p) + key(v)
            M(k + "Agree", pct(c["agree"]))
            M(k + "Kappa", f"{c['kappa']:.2f}")
            M(k + "FalseAcc", str(c["fp"]))
            M(k + "FalseRej", str(c["fn"]))

    # oráculo relaxado (aspas toleradas e lista do trunk que contém a do DSM)
    c = conf([(bool(r["verifier_recomendada"]), bool(r["exec_lenient_oracle"])) for r in rows])
    M("ExRelaxRecAgree", pct(c["agree"]))
    M("ExRelaxRecKappa", f"{c['kappa']:.2f}")
    M("ExRelaxRecFalseAcc", str(c["fp"]))
    # o oráculo relaxado resolve as divergências de aspas e de lista do trunk, mas torna corretas na execução
    # CLIs que o verificador reprova (todas por depender do padrão de fábrica): explica o número acima
    M("ExRelaxResolved", str(sum(bool(r["verifier_recomendada"]) and not r["exec_ok"] and r["exec_lenient_oracle"]
                                 for r in rows)))
    M("ExRelaxNew", str(sum(not r["verifier_recomendada"] and not r["exec_ok"] and r["exec_lenient_oracle"]
                            for r in rows)))

    # motivos das divergências (verificador recomendada x execução)
    dis = []
    for r in rows:
        if bool(r["verifier_recomendada"]) != bool(r["exec_ok"]):
            f = vc[(r["scenario"], r["cli_sha256"])]["findings_recomendada"]
            dis.append(dict(scenario=r["scenario"], cli_sha256=r["cli_sha256"],
                            verifier=r["verifier_recomendada"], exec_ok=r["exec_ok"],
                            exec_failed=r["failed_reqs"], rejected=r["rejected"], verifier_findings=f,
                            cli=" ; ".join(json.loads(vc[(r["scenario"], r["cli_sha256"])]["cli_json"]))))
    # categorias das divergências
    for d in dis:
        r = by[(d["scenario"], d["cli_sha256"])]
        if d["verifier"]:  # aceita pelo verificador, reprovada na execução
            if r["exec_quotes_ok"] and not r["exec_ok"] and r["failed_reqs"] == "if.description":
                d["category"] = "quoted_description"
            elif r["exec_trunk_superset"] and r["failed_reqs"] == "if.tagged_vlans":
                d["category"] = "trunk_add_keeps_all"
            else:
                d["category"] = "later_line_undoes"
        else:  # reprovada pelo verificador, correta na execução
            f = d["verifier_findings"]
            fs = [x.strip() for x in f.split(";")]
            if all(("estado administrativo" in x) or ("modo da porta ausente" in x) for x in fs):
                d["category"] = "relies_on_factory_default"
            else:
                d["category"] = "harmless_rejected_line"
    cat = Counter(d["category"] for d in dis)
    M("ExDisTotal", str(len(dis)))
    for c, nm in [("quoted_description", "Quotes"), ("trunk_add_keeps_all", "TrunkAdd"),
                  ("later_line_undoes", "Order"), ("relies_on_factory_default", "Default"),
                  ("harmless_rejected_line", "Harmless")]:
        M("ExDis" + nm, str(cat[c]))
    # política lenient no Cisco: aceitas sem o feature interface-vlan e reprovadas na execução
    nofeat = [r for r in rows if r["vendor"] == "cisco" and r["verifier_lenient"] and not r["exec_ok"]
              and r["uc"] in ("uc3", "uc4", "uc5")]
    M("ExLenCiscoNoFeature", str(len(nofeat)))
    M("ExLenCiscoNoFeatureIfMissing", str(sum("if.exists" in r["failed_reqs"] for r in nofeat)))
    with open(DERIVED / "exec_disagreements.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(dis[0]) if dis else ["scenario"]); w.writeheader(); w.writerows(dis)

    # juízes x execução (por execução, mesmas unidades do 09_judges.py)
    runs = [r for r in csv.DictReader(open(DERIVED / "runs.csv")) if r["has_cli"] == "1"
            and (r["scenario"], r["cli_sha256"]) in by]
    cloud = [r for r in runs if r["campaign"] == "cloud"]
    cross = [r for r in runs if r["campaign"] == "onprem" and r["is_self"] == "0"]
    judged = lambda rs: [r for r in rs if r["run_class"] in ("correct", "incorrect")]
    eok = lambda r: bool(by[(r["scenario"], r["cli_sha256"])]["exec_ok"])
    vrec = lambda r: bool(by[(r["scenario"], r["cli_sha256"])]["verifier_recomendada"])
    units = [("cloud", "Cloud jury", judged(cloud))] + \
            [("onprem", j, judged([r for r in cross if r["judge"] == j])) for j in ONPREM_ORDER] + \
            [("onprem", "Local jury", judged(cross))]
    jres = []
    for camp, name, u in units:
        ce = conf([(r["run_class"] == "correct", eok(r)) for r in u])
        cr = conf([(r["run_class"] == "correct", vrec(r)) for r in u])
        jres.append((camp, name, ce, cr))
        k = "Ex" + key(camp) + key(name)
        M(k + "N", f"{ce['n']:,}")
        M(k + "Acc", pct(ce["agree"]))
        M(k + "Fpr", pct(ce["fpr"]))
        M(k + "Fnr", pct(ce["fnr"]))
        M(k + "FprRec", pct(cr["fpr"]))
    # execuções avaliadas pelo oráculo (fração das execuções com CLI de Cisco e Arista)
    M("ExRunsCloud", f"{len(judged(cloud)):,}")
    M("ExRunsLocal", f"{len(judged(cross)):,}")

    # base de cada linha dos júris (execuções cuja CLI passa no equipamento)
    jbase = {name: (sum(eok(r) for r in u), len(u)) for camp, name, u in units if name in ("Cloud jury", "Local jury")}
    # tabela
    out = ["% Gerado por analysis/12_execution.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Execution-based validation on Cisco NX-OS 9.3(14) and Arista EOS 4.34 emulated devices: "
           f"agreement with the execution oracle of each verifier policy (per distinct CLI, $n={len(rows)}$) and "
           "of the juries (per execution of a Cisco or Arista scenario with a CLI and a valid verdict; on-premises, "
           f"cross-model combinations only; the CLI passes on the device in {jbase['Cloud jury'][0]:,} of the "
           f"{jbase['Cloud jury'][1]:,} cloud executions and in {jbase['Local jury'][0]:,} of the "
           f"{jbase['Local jury'][1]:,} local ones). False acc.: accepted although the resulting device state does "
           "not match the DSM; false rej.: rejected although it does.}",
           "\\label{tab:execution}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lrrrrr}", "\\toprule",
           "\\textbf{Assessor} & \\textbf{$n$} & \\textbf{Agree.} & \\textbf{$\\kappa$} & "
           "\\textbf{False acc.} & \\textbf{False rej.} \\\\", "\\midrule"]
    for p, lab in POL:
        c = pol[(p, "all")]
        out.append(f"Verifier, {lab.lower()} & {c['n']} & {pct(c['agree'])} & {c['kappa']:.2f} & {c['fp']} & "
                   f"{c['fn']} \\\\")
    out.append("\\midrule")
    for camp, name, ce, _ in jres:
        if name in ("Cloud jury", "Local jury"):
            out.append(f"{name} & {ce['n']:,} & {pct(ce['agree'])} & {ce['kappa']:.2f} & {ce['fp']:,} & "
                       f"{ce['fn']:,} \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_execution.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    (TABLES / "macros_exec.tex").write_text(
        "% Gerado por analysis/12_execution.py. Não editar à mão.\n" +
        "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in macros.items()), encoding="utf-8")

    # resumo no terminal
    print(f"CLIs: {len(rows)}  exec ok: {sum(r['exec_ok'] for r in rows)}")
    for p, _ in POL:
        for v, _ in VEND + [("all", "")]:
            c = pol[(p, v)]
            print(f"{p:12s} {v:7s} n={c['n']:3d} agree={c['agree']:.3f} k={c['kappa']:.2f} "
                  f"falseacc={c['fp']} falserej={c['fn']}")
    for o in ("exec_trunk_superset", "exec_quotes_ok", "exec_lenient_oracle"):
        for p, _ in POL:
            c = conf([(bool(r[f"verifier_{p}"]), bool(r[o])) for r in rows])
            print(f"[{o}] {p:12s} agree={c['agree']:.3f} k={c['kappa']:.2f} falseacc={c['fp']} falserej={c['fn']}")
    for camp, name, ce, cr in jres:
        print(f"{name:12s} n={ce['n']:5d} acc={ce['agree']:.3f} FPR={ce['fpr']} FNR={ce['fnr']} "
              f"| FPR(rec)={cr['fpr']}")
    print("divergências rec x exec:", len(dis), cat)
    print("lenient cisco sem feature:", len(nofeat), sum("if.exists" in r["failed_reqs"] for r in nofeat))


if __name__ == "__main__":
    main()
