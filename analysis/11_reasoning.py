"""Raciocínio dos modelos locais: tokens de saída e caracteres de raciocínio por modelo e papel, chamadas
cortadas pelo limite de saída e o caso do cogito (único modelo sem raciocínio com chamada cortada).

Entrada: data/extracted/onprem-v2/ (00_extract.py).
Saídas: paper/Tables/tab_reasoning.tex, paper/Tables/macros_reasoning.tex
"""
import json
import re
import statistics as st
from collections import defaultdict

from common import EXTRACTED, ONPREM_MODELS, TABLES, VENDORS

ORDER = list(ONPREM_MODELS.values())  # (curto, tag)
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def key(s):
    return "".join(ch for ch in s.title() if ch.isalpha())


def main():
    calls = defaultdict(lambda: defaultdict(list))
    cut_calls = []
    for b in sorted(EXTRACTED.iterdir()):
        for rd in (b / "raw").iterdir():
            r = json.loads((rd / "response.json").read_text())
            for c in r["provenance"]["models"]:
                og = c.get("observed_generation") or {}
                role = "translator" if c["where"] == "translator" else "judge"
                d = calls[(c["requested_tag"], role)]
                d["out"].append(og.get("completion_tokens") or 0)
                d["think"].append(og.get("thinking_chars") or 0)
                d["reason"].append(bool(og.get("thinking_returned")))
                cut = og.get("done_reason") == "length"
                d["cut"].append(cut)
                if cut:
                    cut_calls.append((c["requested_tag"], role, bool(og.get("thinking_returned")), r, rd.name))

    reasoning = {}
    for short, tag in ORDER:
        rs = calls[(tag, "translator")]["reason"] + calls[(tag, "judge")]["reason"]
        assert all(rs) or not any(rs), tag
        reasoning[short] = all(rs)

    out = ["% Gerado por analysis/11_reasoning.py. Não editar à mão.",
           "\\begin{table}[!htp]", "\\centering", "\\small",
           "\\caption{Output of the on-premises models per call and role: mean output tokens (reasoning included), "
           "mean characters of reasoning content, and calls that reached the output limit of 12,288 tokens.}",
           "\\label{tab:reasoning}", "\\setlength{\\tabcolsep}{3pt}", "\\adjustbox{max width=\\linewidth}{",
           "\\begin{tabular}{lcrrrrrr}", "\\toprule",
           " & & \\multicolumn{3}{c}{\\textbf{Translator}} & \\multicolumn{3}{c}{\\textbf{Judge}} \\\\",
           "\\cmidrule(lr){3-5}\\cmidrule(lr){6-8}",
           "\\textbf{Model} & \\textbf{Reasons} & \\textbf{Tokens} & \\textbf{Reas. chars} & \\textbf{Cut} & "
           "\\textbf{Tokens} & \\textbf{Reas. chars} & \\textbf{Cut} \\\\", "\\midrule"]
    for short, tag in ORDER:
        cells = []
        for role in ("translator", "judge"):
            d = calls[(tag, role)]
            mo, mt, nc = st.mean(d["out"]), st.mean(d["think"]), sum(d["cut"])
            cells += [f"{mo:,.0f}", f"{mt:,.0f}" if reasoning[short] else "--", str(nc)]
            k = "Rs" + key(short) + key(role)
            M(k + "Tokens", f"{mo:,.0f}")
            M(k + "Cut", str(nc))
        out.append(f"\\texttt{{{short}}} & {'yes' if reasoning[short] else 'no'} & " + " & ".join(cells) + " \\\\")
    out += ["\\bottomrule", "\\end{tabular}", "}", "\\end{table}"]
    (TABLES / "tab_reasoning.tex").write_text("\n".join(out) + "\n", encoding="utf-8")

    for role in ("translator", "judge"):
        r_ = [st.mean(calls[(t, role)]["out"]) for s, t in ORDER if reasoning[s]]
        n_ = [st.mean(calls[(t, role)]["out"]) for s, t in ORDER if not reasoning[s]]
        k = "Rs" + key(role)
        M(k + "ReasonMin", f"{min(r_):,.0f}")
        M(k + "ReasonMax", f"{max(r_):,.0f}")
        M(k + "NoReasonMin", f"{min(n_):,.0f}")
        M(k + "NoReasonMax", f"{max(n_):,.0f}")
    M("RsCutTotal", str(len(cut_calls)))
    M("RsCutReasoning", str(sum(1 for c in cut_calls if c[2])))

    # o caso do modelo sem raciocínio
    nr = [c for c in cut_calls if not c[2]]
    assert len(nr) == 1 and nr[0][0].startswith("cogito") and nr[0][1] == "translator"
    err = nr[0][3]["translation"]["error"]["message"]
    m = re.search(r"line (\d+) column \d+ \(char (\d+)\)", err)
    M("RsCogitoLine", f"{int(m.group(1)):,}")
    M("RsCogitoChars", f"{int(m.group(2)):,}")
    vend, uc = nr[0][4].split("_")[1:3]
    M("RsCogitoScenario", f"{VENDORS[vend]} {uc.upper()}")  # ex.: Cisco NX-OS UC3

    with open(TABLES / "macros_reasoning.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/11_reasoning.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")
    for k, v in macros.items():
        print(f"{k:34s} {v}")


if __name__ == "__main__":
    main()
