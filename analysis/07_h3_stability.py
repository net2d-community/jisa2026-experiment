"""H3: estabilidade (VSI) versus dispersão do resultado, nas duas campanhas, mais a análise complementar
de mecanismo (unanimidade dos votos).

Teste da H3, como no artigo original (reproduz exatamente a regressão publicada para a nuvem:
VSI = 1,006 - 0,652 sd, R^2 = 0,922, 75 células):
  - célula: nuvem = (tradutor, cenário), 10 repetições; on-premises = (tradutor, juiz, cenário), 10 repetições
  - VSI: fração das repetições na classe de resultado modal (correct / semantic_incorrect /
    pipeline_error), todas as repetições incluídas. Na nuvem usa o resultado publicado.
  - sd_outcome: desvio-padrão populacional (ddof=0) do resultado binário correto/não correto
  Com duas classes, a VSI é função determinística de sd_outcome (VSI = (1 + sqrt(1 - 4 sd^2)) / 2);
  o texto do artigo declara isso numa frase (decisão do autor, 16/11/2026).

Análise complementar (mecanismo): taxa de unanimidade = entre as repetições com veredito válido do painel
(correct/incorrect), fração em que todos os votos válidos concordam (>= 2 votos válidos). Usa as regras de
resultado deste artigo (infraestrutura fora; voto com erro tratado como ausente; sem maioria fica fora).
Regredida no sd_outcome calculado com as mesmas regras. Células sem nenhuma repetição julgada ficam fora.

Sensibilidade (nota de rodapé): VSI pelos votos (fração das repetições no número modal de votos
favoráveis). Na nuvem, com os votos publicados (voto com erro do haiku contado como desfavorável) e com o
voto com erro tratado como ausente.

Entrada: data/derived/runs.csv e data/cloud-wiarc/ (resultado e votos publicados).
Saídas: data/derived/h3_cells.csv, data/derived/h3_fits.csv, paper/Tables/macros_h3.tex,
        paper/Figures/fig_h3.pdf
"""
import csv
import json
import math
from collections import Counter, defaultdict

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from scipy import stats  # noqa: E402

from common import CLOUD_RAW, DERIVED, FIGURES, TABLES  # noqa: E402

C_CLOUD, C_ONPREM = "#2a78d6", "#eb6834"
INK, MUTED, GRID = "#0b0b0b", "#52514e", "#dddcd7"


def pstdev(xs):
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def modal_share(xs):
    return Counter(xs).most_common(1)[0][1] / len(xs)


def pm(p):
    return "$<$0.001" if p < 0.001 else f"$=${p:.3f}"


def fit(x, y):
    lr = stats.linregress(x, y)
    n = len(x)
    tcrit = stats.t.ppf(0.975, n - 2)
    return dict(cells=n, intercept=lr.intercept, slope=lr.slope, r2=lr.rvalue ** 2,
                t=lr.slope / lr.stderr if lr.stderr else float("inf"), df=n - 2, p=lr.pvalue,
                slope_lo=lr.slope - tcrit * lr.stderr, slope_hi=lr.slope + tcrit * lr.stderr)


def main():
    # resultado e votos publicados na nuvem (o artigo original usou o veredito publicado)
    pub = {}
    for rd in CLOUD_RAW.iterdir():
        if not rd.is_dir():
            continue
        r = json.loads((rd / "response.json").read_text())
        m = json.loads((rd / "meta.json").read_text())
        favs = sum(1 for v in (r.get("judging") or {}).get("votes") or [] if v.get("verdict") == "correct")
        pub[m["run_name"]] = (r["summary"]["final_outcome"], favs)

    cells = defaultdict(list)
    with open(DERIVED / "runs.csv", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            camp = r["campaign"]
            key = (camp, r["translator"], "panel" if camp == "cloud" else r["judge"], r["scenario"])
            # classe de resultado deste artigo e unanimidade dos votos válidos
            rc = r["run_class"]
            nv, nf = int(r["n_valid_votes"] or 0), int(r["n_fav_valid"] or 0)
            judged = rc in ("correct", "incorrect")
            unan = judged and nv >= 2 and nf in (0, nv)
            if camp == "cloud":
                out, favs = pub[r["run_name"]]
                cls = {"correct": "correct", "semantic_incorrect": "incorrect"}.get(out, "pipeline_error")
                vote_pub = "PE" if cls == "pipeline_error" else str(favs)
            else:
                cls = {"correct": "correct", "incorrect": "incorrect"}.get(rc, "pipeline_error")
                vote_pub = "PE" if cls == "pipeline_error" else r["n_fav_valid"]
            vote_miss = f"{nf}/{nv}" if judged else "PE"
            # execução atingida pelo crédito esgotado da Anthropic (tradutor claude-opus fora ou voto do haiku com erro)
            credit = camp == "cloud" and (rc == "excluded_infra" or any(
                r[f"j{i}_model"] == "claude-haiku-4-5" and r[f"j{i}_error"] == "1" for i in (1, 2, 3)))
            cells[key].append(dict(cls=cls, vote_pub=vote_pub, vote_miss=vote_miss, rc=rc, judged=judged,
                                   unan=unan, credit=credit))

    rows = []
    for (camp, tr, jg, sc), rs in sorted(cells.items()):
        assert len(rs) == 10, (camp, tr, jg, sc, len(rs))
        binary = [int(x["cls"] == "correct") for x in rs]
        # regras deste artigo: infraestrutura e sem maioria fora
        art = [x for x in rs if x["rc"] not in ("excluded_infra", "excluded_no_majority")]
        jd = [x for x in art if x["judged"]]
        rows.append(dict(campaign=camp, translator=tr, judge=jg, scenario=sc, n=len(rs),
                         correct_rate=sum(binary) / len(rs), sd_outcome=pstdev(binary),
                         vsi_outcome=modal_share([x["cls"] for x in rs]),
                         vsi_votes=modal_share([x["vote_pub"] for x in rs]),
                         n_article=len(art),
                         sd_article=pstdev([int(x["rc"] == "correct") for x in art]) if art else "",
                         vsi_votes_missing=modal_share([x["vote_miss"] for x in art]) if art else "",
                         n_judged=len(jd),
                         unanimity=sum(x["unan"] for x in jd) / len(jd) if jd else ""))
    with open(DERIVED / "h3_cells.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # células da nuvem cujo resultado publicado varia só por causa das execuções atingidas pelo crédito esgotado
    var = [rs for (camp, *_), rs in cells.items() if camp == "cloud" and len({x["cls"] for x in rs}) > 1]
    only_credit = [rs for rs in var if len({x["cls"] for x in rs if not x["credit"]}) <= 1]
    credit_macros = {"HthreeCloudVaryingCells": str(len(var)), "HthreeCloudVaryingCreditOnly": str(len(only_credit))}

    fits, M = [], {}
    M.update(credit_macros)
    for camp, ck in (("cloud", "Cloud"), ("onprem", "Onprem")):
        rr = [r for r in rows if r["campaign"] == camp]
        specs = [("vsi_outcome", "sd_outcome", rr), ("vsi_votes", "sd_outcome", rr),
                 ("vsi_votes_missing", "sd_article", [r for r in rr if r["n_article"]]),
                 ("unanimity", "sd_article", [r for r in rr if r["n_judged"]])]
        res = {}
        for yname, xname, sub in specs:
            f = fit([r[xname] for r in sub], [r[yname] for r in sub])
            f.update(campaign=camp, y=yname, x=xname,
                     cells_constant=sum(1 for r in sub if r[xname] == 0),
                     cells_perfect=sum(1 for r in sub if r[yname] == 1.0))
            fits.append(f)
            res[yname] = (f, sub)
        f, _ = res["vsi_outcome"]
        if camp == "cloud":
            assert (round(f["intercept"], 3), round(f["slope"], 3), round(f["r2"], 3)) == (1.006, -0.652, 0.922), \
                "não reproduz a regressão publicada no artigo original"
        p = f"Hthree{ck}"
        M[p + "Cells"] = str(f["cells"])
        M[p + "Intercept"] = f"{f['intercept']:.3f}"
        M[p + "Slope"] = f"{f['slope']:.3f}".replace("-", "-")
        M[p + "SlopeLo"] = f"{f['slope_lo']:.3f}"
        M[p + "SlopeHi"] = f"{f['slope_hi']:.3f}"
        M[p + "Rsq"] = f"{f['r2']:.3f}"
        M[p + "T"] = f"{f['t']:.1f}"
        M[p + "Df"] = str(f["df"])
        M[p + "P"] = pm(f["p"])
        M[p + "Pmath"] = "<0.001" if f["p"] < 0.001 else f"={f['p']:.3f}"  # para uso dentro de matemática
        M[p + "ConstCells"] = str(f["cells_constant"])
        fv, _ = res["vsi_votes"]
        M[p + "VotesRsq"] = f"{fv['r2']:.3f}"
        M[p + "VotesP"] = pm(fv["p"])
        fm, _ = res["vsi_votes_missing"]
        M[p + "VotesMissRsq"] = f"{fm['r2']:.3f}"
        M[p + "VotesMissP"] = pm(fm["p"])
        fu, sub = res["unanimity"]
        M[p + "UnanCells"] = str(fu["cells"])
        M[p + "UnanRsq"] = f"{fu['r2']:.3f}"
        M[p + "UnanSlope"] = f"{fu['slope']:.3f}"
        M[p + "UnanP"] = pm(fu["p"])
        st = [r["unanimity"] for r in sub if r["sd_article"] == 0]
        un = [r["unanimity"] for r in sub if r["sd_article"] > 0]
        M[p + "UnanStable"] = f"{100 * sum(st) / len(st):.1f}\\%"
        M[p + "UnanUnstable"] = f"{100 * sum(un) / len(un):.1f}\\%"
        M[p + "UnanStableCells"] = str(len(st))
        M[p + "UnanUnstableCells"] = str(len(un))
        alljd = [x for k, rs in cells.items() if k[0] == camp for x in rs if x["judged"]]
        M[p + "UnanOverall"] = f"{100 * sum(x['unan'] for x in alljd) / len(alljd):.1f}\\%"

    # execuções da nuvem com voto de juiz com erro (registrado como desfavorável no pipeline original)
    with open(DERIVED / "runs.csv", encoding="utf-8") as fh:
        M["HthreeCloudJudgeErrRuns"] = str(sum(1 for r in csv.DictReader(fh)
                                               if r["campaign"] == "cloud" and r["judge_fault"] == "1"))

    with open(DERIVED / "h3_fits.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(fits[0]))
        w.writeheader()
        w.writerows(fits)
    with open(TABLES / "macros_h3.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/07_h3_stability.py. Não editar à mão.\n")
        for k, v in M.items():
            assert k.isalpha(), k
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    figure(rows, fits)

    for f in fits:
        print(f"{f['campaign']:7s} {f['y']:18s} ~ {f['x']:10s} células={f['cells']:3d} "
              f"y = {f['intercept']:.3f} {f['slope']:+.3f} x  R2={f['r2']:.3f}  t({f['df']})={f['t']:.1f}  "
              f"p={f['p']:.2g}  x=0 em {f['cells_constant']}  y=1 em {f['cells_perfect']}")
    for k, v in M.items():
        print(f"{k:32s} {v}")


def figure(rows, fits):
    plt.rcParams.update({"font.size": 8, "axes.edgecolor": MUTED, "axes.labelcolor": INK,
                         "xtick.color": MUTED, "ytick.color": MUTED})
    # painéis empilhados para caber numa coluna (corte de páginas)
    fig, axes = plt.subplots(2, 1, figsize=(3.4, 5.0), sharex=True)
    panels = [("vsi_outcome", "sd_outcome", "(a) VSI (modal outcome class)", "VSI"),
              ("unanimity", "sd_article", "(b) Unanimity of valid votes", "Unanimous runs (share)")]
    styles = [("cloud", C_CLOUD, "o", "Cloud (75 cells)"), ("onprem", C_ONPREM, "s", "On-premises (540 cells)")]
    for ax, (yname, xname, title, ylabel) in zip(axes, panels):
        for camp, col, mk, lab in styles:
            sub = [r for r in rows if r["campaign"] == camp and r[yname] != ""]
            cnt = Counter((round(r[xname], 3), round(r[yname], 3)) for r in sub)
            xs, ys, ss = zip(*[(x, y, n) for (x, y), n in cnt.items()])
            off = -0.006 if camp == "cloud" else 0.006
            ax.scatter([x + off for x in xs], ys, s=[6 + 8 * math.sqrt(n) for n in ss], color=col, marker=mk, alpha=0.5,
                       edgecolors="white", linewidths=0.6, label=lab, zorder=3)
            f = next(f for f in fits if f["campaign"] == camp and f["y"] == yname)
            ax.plot([0, 0.5], [f["intercept"], f["intercept"] + 0.5 * f["slope"]], color=col, lw=2, zorder=4)
        if yname == "vsi_outcome":
            xs = [i / 200 for i in range(101)]
            ax.plot(xs, [(1 + math.sqrt(max(0.0, 1 - 4 * x * x))) / 2 for x in xs], color=MUTED, lw=1,
                    ls=(0, (3, 2)), zorder=2, label="Two-class identity")
        ax.set_title(title, fontsize=8.5, color=INK, loc="left")
        if yname != "vsi_outcome":
            ax.set_xlabel("sd_outcome (10 repetitions)")
        ax.set_ylabel(ylabel)
        ax.set_xlim(-0.03, 0.53)
        ax.set_ylim(0.25 if yname == "vsi_outcome" else -0.05, 1.05)
        ax.grid(True, color=GRID, lw=0.6)
        ax.set_axisbelow(True)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    h, l = axes[0].get_legend_handles_labels()
    for hh in h[:2]:
        try:
            hh.set_sizes([30])
        except AttributeError:
            pass
    fig.legend(h, l, loc="upper center", ncol=2, frameon=False, bbox_to_anchor=(0.5, 1.0), fontsize=7)
    fig.tight_layout(rect=(0, 0, 1, 0.92))
    fig.savefig(FIGURES / "fig_h3.pdf", metadata={"CreationDate": None})
    plt.close(fig)


if __name__ == "__main__":
    main()
