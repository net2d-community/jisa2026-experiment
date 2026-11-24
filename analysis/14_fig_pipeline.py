"""Figura 1 (pipeline de avaliação), antes em paper/Figures/make_figs.py (revisão de 21/11, apontamento 39).

O número de requisitos vem de results/requirements_table.csv.
Saída: paper/Figures/fig_pipeline.pdf
"""
import csv

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

from common import FIGURES, RESULTS  # noqa: E402

INK, INK2, MUTED = "#0b0b0b", "#52514e", "#8a8984"
ORANGE = "#eb6834"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "pdf.fonttype": 42})
n_req = sum(1 for _ in csv.DictReader(open(RESULTS / "requirements_table.csv", encoding="utf-8")))


def pipeline():
    """versão de uma coluna (corte de páginas): tradutor no topo, júri e verificador no meio, vereditos embaixo."""
    fig, ax = plt.subplots(figsize=(3.45, 2.75))
    ax.set_xlim(-2, 102); ax.set_ylim(1, 79); ax.axis("off")

    def box(x, y, w, h, title, sub=None, strong=False):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.4,rounding_size=1.2",
                                    fc="white", ec=INK if strong else MUTED, lw=1.3 if strong else 0.8))
        ax.text(x + w / 2, y + h / 2 + (2.6 if sub else 0), title, ha="center", va="center",
                fontsize=6.6, color=INK, weight="bold")
        if sub:
            ax.text(x + w / 2, y + h / 2 - 3.0, sub, ha="center", va="center", fontsize=5.4,
                    color=INK2, linespacing=1.05)

    def arrow(x0, y0, x1, y1, **kw):
        ax.annotate("", xy=(x1, y1), xytext=(x0, y0),
                    arrowprops=dict(arrowstyle=kw.get("style", "-|>"), color=kw.get("c", INK2), lw=kw.get("lw", 0.8),
                                    ls=kw.get("ls", "-"), shrinkA=0, shrinkB=0))
    box(0, 60, 26, 16, "DSM", "intent + device\nmetadata")
    box(32, 60, 36, 16, "Translator LLM", "cloud or\non-premises", strong=True)
    box(74, 60, 26, 16, "Vendor CLI", "NX-OS / EOS /\nVRP")
    arrow(26.6, 68, 31.4, 68); arrow(68.6, 68, 73.4, 68)
    box(6, 32, 38, 16, "LLM judge panel", "3 votes per run")
    box(56, 32, 38, 16, "Verifier", f"deterministic, requirement\ntable ({n_req} checks)")
    arrow(81, 59.4, 32, 48.6); arrow(86, 59.4, 77, 48.6)
    box(6, 4, 38, 16, "Majority", "verdict")
    box(56, 4, 38, 16, "Verdicts", "strict / recom. / lenient")
    arrow(25, 31.4, 25, 20.6); arrow(75, 31.4, 75, 20.6)
    arrow(44.8, 12, 55.2, 12, style="<|-|>", c=ORANGE, lw=1.0, ls="--")
    ax.text(50, 24.5, "judge\nvalidity", fontsize=5.6, color=INK2, ha="center", va="center")
    fig.savefig(FIGURES / "fig_pipeline.pdf", bbox_inches="tight", metadata={"CreationDate": None})
    plt.close(fig)

if __name__ == "__main__":
    pipeline()
