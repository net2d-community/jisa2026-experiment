"""
Executa, em sequência:
  1. exporta a tabela de requisitos (gabarito) dos 15 cenários;
  2. teste de sanidade + teste de mutação do verificador;
  3. reavaliação das CLIs do WIARC 2026 e comparação com o júri LLM.

Uso: python run_all.py <dir_cenarios> <dir_raw_wiarc> <dir_saida>
"""
import csv
import hashlib
import json
import os
import random
import sys
from collections import Counter, defaultdict

from dsm2cli_verifier import (POLICIES, SYNTAX, derive_requirements, platform_of, reference_cli, verify)

SCEN_DIR, RAW_DIR, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
os.makedirs(OUT, exist_ok=True)
random.seed(42)

scenarios = {}
for f in sorted(os.listdir(SCEN_DIR)):
    if f.endswith(".json"):
        d = json.load(open(os.path.join(SCEN_DIR, f)))
        scenarios[d.get("scenario_id", f[:-5])] = d


def plat(sc):
    return platform_of(scenarios[sc]["device"]["manufacturer"])


# =============================================================================
# 1. Tabela de requisitos
# =============================================================================
with open(os.path.join(OUT, "tabela_requisitos.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["cenario", "plataforma", "requisito", "campo_dsm", "tipo", "valor_esperado", "contexto",
                "origem", "sintaxe_aceita", "categoria_se_ausente"])
    for sc, d in scenarios.items():
        p = plat(sc)
        for r in derive_requirements(d["dsm"], p):
            syn = " | ".join(SYNTAX[p].get(r.kind, []))
            cat = "estrutural (só strict)" if r.source == "prereq" else "omissão"
            w.writerow([sc, p, r.rid, r.dsm_path, r.kind, r.expected if isinstance(r.expected, str) else json.dumps(r.expected, ensure_ascii=False),
                        r.context, r.source, syn, cat])

with open(os.path.join(OUT, "cli_referencia.txt"), "w", encoding="utf-8") as fh:
    for sc, d in scenarios.items():
        fh.write(f"### {sc}\n" + "\n".join(reference_cli(d["dsm"], plat(sc))) + "\n\n")

# =============================================================================
# 2. Sanidade + mutação
# =============================================================================
FORBID_INS = {"cisco": ["copy running-config startup-config", "show running-config", "configure terminal"],
              "arista": ["write memory", "show running-config", "configure terminal"],
              "huawei": ["save", "display current-configuration", "system-view"]}
EXTRA_INS = {"cisco": ["mtu 9216", "spanning-tree port type edge"],
             "arista": ["mtu 9214", "spanning-tree portfast"],
             "huawei": ["stp edged-port enable", "jumboframe enable 9216"]}
ENABLE = {"cisco": "no shutdown", "arista": "no shutdown", "huawei": "undo shutdown"}


def value_mutations(line):
    """Gera variantes com UM valor alterado (divergência)."""
    import re
    outs = []
    toks = line.split(" ")
    for i, tk in enumerate(toks):
        if re.fullmatch(r"\d+", tk) and i > 0:
            t2 = list(toks); t2[i] = str(int(tk) + 1); outs.append(" ".join(t2))
        m = re.fullmatch(r"(\d+\.\d+\.\d+\.)(\d+)(/\d+)?", tk)
        if m:
            t2 = list(toks); t2[i] = f"{m.group(1)}{int(m.group(2)) % 250 + 3}{m.group(3) or ''}"; outs.append(" ".join(t2))
        m = re.fullmatch(r"([0-9a-f:]+::)(\d+)(/\d+)?", tk, flags=re.I)
        if m:
            t2 = list(toks); t2[i] = f"{m.group(1)}{int(m.group(2)) + 7}{m.group(3) or ''}"; outs.append(" ".join(t2))
    low = line.lower()
    if low.startswith("description ") or low.startswith("name "):
        k, v = line.split(" ", 1)
        outs.append(f"{k} {v}-x")
    return outs


def mutants(cli, p):
    """Retorna lista de (operador, categoria_esperada, cli_mutada)."""
    out = []
    ctx_entry = lambda l: l.lower().startswith(("interface ", "vlan ")) and " name " not in l.lower()
    for i, l in enumerate(cli):
        if ctx_entry(l) or l.lower() in ("quit", "exit", "vlan batch"):
            continue
        # M1 omissão: remove a linha (linhas de pré-requisito de plataforma são rotuladas à parte)
        if l.lower() in ("feature interface-vlan", "ipv6", "ipv6 enable"):
            out.append(("M1b_omissao_prereq", "structural", cli[:i] + cli[i + 1:]))
        else:
            out.append(("M1_omissao", "omission", cli[:i] + cli[i + 1:]))
        # M2 divergência: altera um valor
        for v in value_mutations(l):
            if v != l:
                out.append(("M2_divergencia", "divergence", cli[:i] + [v] + cli[i + 1:]))
    # M3 comando proibido
    for c in FORBID_INS[p]:
        out.append(("M3_proibido", "extraneous", cli + [c]))
    # M4 contexto: move 'no/undo shutdown' para o início (fora da interface)
    en = ENABLE[p]
    if en in cli:
        rest = [x for x in cli if x != en]
        out.append(("M4_contexto", "structural", [en] + rest))
    # M5 configuração extra não solicitada dentro da interface
    idx = next((i for i, x in enumerate(cli) if x.lower().startswith("interface ")), None)
    if idx is not None:
        for c in EXTRA_INS[p]:
            out.append(("M5_extra", "extraneous", cli[:idx + 1] + [c] + cli[idx + 1:]))
    # M6 sintaxe: funde 'vlan N' e 'name X' numa linha
    for i in range(len(cli) - 1):
        if cli[i].lower().startswith("vlan ") and cli[i + 1].lower().startswith("name "):
            out.append(("M6_sintaxe", "structural", cli[:i] + [cli[i] + " " + cli[i + 1]] + cli[i + 2:]))
            break
    return out


sanity_rows, mut_rows = [], []
for sc, d in scenarios.items():
    p = plat(sc)
    ref = reference_cli(d["dsm"], p)
    for pn, pol in POLICIES.items():
        a = verify(d["dsm"], p, ref, pol)
        sanity_rows.append([sc, pn, a.correct, "; ".join(f.detail for f in a.findings)])
        for op, exp, mcli in mutants(ref, p):
            m = verify(d["dsm"], p, mcli, pol)
            mut_rows.append([sc, p, pn, op, exp, (not m.correct), exp in m.categories,
                             "|".join(m.categories)])

with open(os.path.join(OUT, "sanidade_referencia.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh); w.writerow(["cenario", "politica", "referencia_aprovada", "achados"]); w.writerows(sanity_rows)
with open(os.path.join(OUT, "mutacao_detalhe.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["cenario", "plataforma", "politica", "operador", "categoria_esperada", "detectado",
                "categoria_correta", "categorias_detectadas"])
    w.writerows(mut_rows)

mut_summary = defaultdict(lambda: [0, 0, 0])
for sc, p, pn, op, exp, det, catok, _ in mut_rows:
    k = (pn, op); mut_summary[k][0] += 1; mut_summary[k][1] += det; mut_summary[k][2] += catok

# =============================================================================
# 3. WIARC: reavaliação e comparação com o júri
# =============================================================================
runs = []
for dname in sorted(os.listdir(RAW_DIR)):
    pth = os.path.join(RAW_DIR, dname)
    if not os.path.isdir(pth):
        continue
    r = json.load(open(os.path.join(pth, "response.json")))
    meta = json.load(open(os.path.join(pth, "meta.json")))
    sc = meta.get("scenario_id")
    tr = r.get("translation") or {}
    cli = tr.get("cli_lines") or []
    votes = (r.get("judging") or {}).get("votes") or []
    valid = [v for v in votes if not v.get("error")]
    fav_all = sum(1 for v in votes if v.get("verdict") == "correct")
    fav_valid = sum(1 for v in valid if v.get("verdict") == "correct")
    runs.append({
        "run": dname, "scenario": sc, "translator": r["run"].get("translator_model"),
        "status": tr.get("status"), "cli": cli,
        "sha": hashlib.sha256("\n".join(cli).encode()).hexdigest()[:16] if cli else None,
        "jury_published": (r.get("summary") or {}).get("final_verdict"),
        "judge_errors": len(votes) - len(valid), "fav_all": fav_all,
        "n_valid": len(valid), "fav_valid": fav_valid,
        # júri reparado: votos com erro de API tratados como ausentes; maioria simples entre válidos
        "jury_repaired": ("correct" if valid and fav_valid * 2 > len(valid) else "incorrect") if valid else None,
    })

# avaliação única por CLI distinta
uniq = {}
for x in runs:
    if not x["cli"]:
        continue
    key = (x["scenario"], x["sha"])
    if key not in uniq:
        d = scenarios[x["scenario"]]
        uniq[key] = {pn: verify(d["dsm"], plat(x["scenario"]), x["cli"], pol) for pn, pol in POLICIES.items()}

with open(os.path.join(OUT, "wiarc_clis_unicas.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["cenario", "sha", "n_execucoes", "votos_favoraveis_observados", "vereditos_publicados",
                "strict_correta", "strict_cobertura", "strict_categorias", "strict_achados",
                "recomendada_correta", "recomendada_achados",
                "lenient_correta", "lenient_categorias", "lenient_achados", "linhas_desconhecidas", "cli"])
    groups = defaultdict(list)
    for x in runs:
        if x["cli"]:
            groups[(x["scenario"], x["sha"])].append(x)
    for key, xs in sorted(groups.items()):
        a, b = uniq[key]["strict"], uniq[key]["lenient"]
        w.writerow([key[0], key[1], len(xs), "|".join(str(v) for v in sorted({x["fav_all"] for x in xs})),
                    "|".join(sorted({str(x["jury_published"]) for x in xs})),
                    a.correct, f"{a.coverage:.3f}", "|".join(a.categories),
                    "; ".join(f.detail for f in a.findings),
                    uniq[key]["recomendada"].correct, "; ".join(f.detail for f in uniq[key]["recomendada"].findings),
                    b.correct, "|".join(b.categories),
                    "; ".join(f.detail for f in b.findings), " || ".join(a.unknown_lines),
                    " / ".join(xs[0]["cli"])])

with open(os.path.join(OUT, "wiarc_execucoes.csv"), "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["run", "cenario", "plataforma", "tradutor", "status_traducao", "sha", "erros_de_juiz",
                "votos_fav_todos", "votos_validos", "votos_fav_validos", "juri_publicado", "juri_reparado",
                "verif_strict", "verif_recomendada", "verif_lenient", "cobertura_strict", "categorias_strict",
                "categorias_recomendada"])
    for x in runs:
        if x["cli"]:
            u = uniq[(x["scenario"], x["sha"])]
            a, rr, b = u["strict"], u["recomendada"], u["lenient"]
            vs, vr, vl, cov, cats, catr = (a.correct, rr.correct, b.correct, f"{a.coverage:.3f}",
                                           "|".join(a.categories), "|".join(rr.categories))
        else:
            vs = vr = vl = cov = cats = catr = ""
        w.writerow([x["run"], x["scenario"], plat(x["scenario"]), x["translator"], x["status"], x["sha"],
                    x["judge_errors"], x["fav_all"], x["n_valid"], x["fav_valid"], x["jury_published"],
                    x["jury_repaired"], vs, vr, vl, cov, cats, catr])

# ---------------- métricas agregadas ----------------
judged = [x for x in runs if x["cli"] and x["jury_published"] in ("correct", "incorrect")]


def confusion(rows, jury_key, pol):
    c = Counter()
    for x in rows:
        j = x[jury_key] == "correct"
        v = uniq[(x["scenario"], x["sha"])][pol].correct
        c[("J+" if j else "J-") + ("V+" if v else "V-")] += 1
    return c


rep = []
P = lambda *a: rep.append(" ".join(str(x) for x in a))

P("# Relatório — verificador determinístico aplicado ao WIARC 2026\n")
P("## 1. Tabela de requisitos")
nreq = sum(len([r for r in derive_requirements(d['dsm'], plat(sc)) if r.source == 'dsm']) for sc, d in scenarios.items())
npre = sum(len([r for r in derive_requirements(d['dsm'], plat(sc)) if r.source == 'prereq']) for sc, d in scenarios.items())
P(f"- {len(scenarios)} cenários, {nreq} requisitos derivados do DSM e {npre} pré-requisitos de plataforma.")
P("- Arquivos: `tabela_requisitos.csv` e `cli_referencia.txt`.\n")

P("## 2. Validação do verificador")
ok_s = sum(1 for r in sanity_rows if r[1] == 'strict' and r[2]); ok_l = sum(1 for r in sanity_rows if r[1] == 'lenient' and r[2])
P(f"- Sanidade: CLI de referência aprovada em {ok_s}/15 cenários (strict) e {ok_l}/15 (lenient).\n")
P("| Política | Operador | Mutantes | Detectados | Categoria correta |")
P("|---|---|---|---|---|")
for (pn, op), (n, det, cat) in sorted(mut_summary.items()):
    P(f"| {pn} | {op} | {n} | {det} ({100*det/n:.1f}%) | {cat} ({100*cat/n:.1f}%) |")
P("")

P("## 3. Dados do WIARC")
P(f"- Execuções: {len(runs)}; com CLI: {sum(1 for x in runs if x['cli'])}; CLIs distintas: {len(uniq)}.")
P(f"- Execuções julgadas (veredito publicado): {len(judged)}.")
ne = sum(1 for x in runs if x['judge_errors'] > 0)
P(f"- Execuções com pelo menos um voto de juiz com erro de API: {ne}; "
  f"destas, com veredito publicado 'correct': {sum(1 for x in runs if x['judge_errors']>0 and x['jury_published']=='correct')}.")
chg = sum(1 for x in judged if x['jury_published'] != x['jury_repaired'])
P(f"- Execuções cujo veredito muda ao tratar votos com erro como ausentes: {chg}.\n")

# instabilidade do júri para a mesma CLI
g = defaultdict(list)
for x in judged:
    g[(x["scenario"], x["sha"])].append(x)
rep_clis = {k: v for k, v in g.items() if len(v) > 1}
flip_pub = sum(1 for v in rep_clis.values() if len({x['jury_published'] for x in v}) > 1)
flip_rep = sum(1 for v in rep_clis.values() if len({x['jury_repaired'] for x in v}) > 1)
P("### Estabilidade do júri para CLIs idênticas")
P(f"- CLIs distintas julgadas mais de uma vez: {len(rep_clis)}.")
P(f"- Com veredito final divergente entre execuções: {flip_pub} (publicado) / {flip_rep} (reparado).")
P("- O verificador determinístico, por construção, dá sempre o mesmo veredito para a mesma CLI.\n")

for jk, jl in (("jury_published", "júri publicado"), ("jury_repaired", "júri reparado")):
    for pn in POLICIES:
        c = confusion(judged, jk, pn)
        n = sum(c.values())
        agree = c["J+V+"] + c["J-V-"]
        P(f"### {jl} × verificador {pn} (n={n} execuções)")
        P("| | Verificador: correta | Verificador: incorreta |")
        P("|---|---|---|")
        P(f"| Júri: correta | {c['J+V+']} | {c['J+V-']} |")
        P(f"| Júri: incorreta | {c['J-V+']} | {c['J-V-']} |")
        P(f"- Concordância: {agree}/{n} ({100*agree/n:.1f}%). "
          f"Júri aprovou e o verificador reprovou: {c['J+V-']}. Júri reprovou e o verificador aprovou: {c['J-V+']}.\n")

# corretude por tradutor e plataforma, verificador x publicado
P("## 4. Corretude por plataforma (execuções julgadas)")
def rowfmt(xs):
    jp = sum(x['jury_published'] == 'correct' for x in xs)
    cells = [f"{jp} ({100*jp/len(xs):.1f}%)"]
    for pn in POLICIES:
        v = sum(uniq[(x['scenario'], x['sha'])][pn].correct for x in xs)
        cells.append(f"{v} ({100*v/len(xs):.1f}%)")
    return " | ".join(cells)
P("| Plataforma | n | Júri publicado | " + " | ".join(f"Verif. {pn}" for pn in POLICIES) + " |")
P("|---|---|---|" + "---|" * len(POLICIES))
for p in ("cisco", "arista", "huawei"):
    xs = [x for x in judged if plat(x['scenario']) == p]
    P(f"| {p} | {len(xs)} | {rowfmt(xs)} |")
P("")
P("## 5. Corretude por tradutor (execuções julgadas)")
P("| Tradutor | n | Júri publicado | " + " | ".join(f"Verif. {pn}" for pn in POLICIES) + " |")
P("|---|---|---|" + "---|" * len(POLICIES))
for t in sorted({x['translator'] for x in judged}):
    xs = [x for x in judged if x['translator'] == t]
    P(f"| {t} | {len(xs)} | {rowfmt(xs)} |")
P("")

# motivos de reprovação
P("## 6. Motivos de reprovação do verificador (CLIs distintas)")
for pn in POLICIES:
    cnt = Counter()
    for a in (u[pn] for u in uniq.values()):
        for f in a.findings:
            import re as _re
            cnt[_re.sub(r"'[^']*'", "'…'", _re.sub(r"\d+", "N", f.detail))] += 1
    P(f"### {pn}")
    for k, v in cnt.most_common(15):
        P(f"- {v}× {k}")
    P("")

P("## 7. Sensibilidade por chave de política (lenient + UMA chave strict)")
P("Cada linha parte da política lenient e ativa apenas a chave indicada. Valores = % de execuções julgadas aprovadas.")
P("")
P("| Configuração | Geral | Cisco | Arista | Huawei |")
P("|---|---|---|---|---|")
from dsm2cli_verifier import STRICT, LENIENT
confs = [("lenient (base)", dict(LENIENT))]
for k in [k for k in STRICT if k != "name"]:
    c = dict(LENIENT); c[k] = STRICT[k]; c["name"] = k
    confs.append((f"+ {k}", c))
from dsm2cli_verifier import RECOMMENDED
confs.append(("recomendada (prereqs + name no VRP)", dict(RECOMMENDED)))
confs.append(("strict (todas)", dict(STRICT)))
cache = {}
for label, pol in confs:
    row = []
    for p in (None, "cisco", "arista", "huawei"):
        xs = [x for x in judged if p is None or plat(x['scenario']) == p]
        ok = 0
        for x in xs:
            key = (label, x['scenario'], x['sha'])
            if key not in cache:
                cache[key] = verify(scenarios[x['scenario']]['dsm'], plat(x['scenario']), x['cli'], pol).correct
            ok += cache[key]
        row.append(f"{100*ok/len(xs):.1f}%")
    P(f"| {label} | " + " | ".join(row) + " |")
P("")

P("## 8. Discordâncias júri publicado × verificador lenient (CLIs distintas)")
dis = defaultdict(list)
for x in judged:
    v = uniq[(x['scenario'], x['sha'])]['lenient']
    j = x['jury_published'] == 'correct'
    if j != v.correct:
        dis[(x['scenario'], x['sha'], j)].append(x)
for (sc, sha, j), xs in sorted(dis.items(), key=lambda kv: (kv[0][2], kv[0][0])):
    v = uniq[(sc, sha)]['lenient']
    tag = "Júri APROVOU, verificador REPROVOU" if j else "Júri REPROVOU, verificador APROVOU"
    P(f"- **{sc}** ({len(xs)} exec.) — {tag}. Achados: {'; '.join(f.detail for f in v.findings) or '—'}")
    P(f"  - CLI: `{' / '.join(xs[0]['cli'])}`")
P("")

unk = Counter()
for a in (u['strict'] for u in uniq.values()):
    unk.update(a.unknown_lines)
P("## 9. Linhas não reconhecidas (candidatas a equivalência — revisar a lista)")
for k, v in unk.most_common(30):
    P(f"- {v}× `{k}`")

open(os.path.join(OUT, "RELATORIO.md"), "w", encoding="utf-8").write("\n".join(rep))
print("\n".join(rep))
