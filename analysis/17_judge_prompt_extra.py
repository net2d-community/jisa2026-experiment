"""Experimentos complementares do juiz (experiments/rejudge.py), pedidos nos pareceres de 23/11:

1. deepseek-r1 sem prompt de sistema (Aline 12; PaperReview Q5): o mesmo prompt A com e sem a mensagem de sistema
   "You are DSM2CLI-JUDGE.", na mesma rodada, em 60 CLIs locais (30 corretas, 30 com erro de conteúdo) e nas 179 CLIs
   distintas da nuvem. Na campanha, o deepseek-r1 não deu nenhum voto desfavorável.
2. Prompt calibrado da nuvem nos juízes locais (PaperReview Q3): gpt-oss e qwen3 com o prompt local (A) e com o da
   nuvem (W, com as regras de calibração de UC2), na mesma rodada, em 76 CLIs locais (as 16 corretas de UC2, 30 de
   UC2 com erro e 30 de controle) e nas 179 CLIs da nuvem (W, comparado com a variante A de 16_rejudge.py).

Veredito: maioria simples dos 3 votos válidos; sem maioria, a CLI sai do denominador. CLIs da nuvem ponderadas pelo
número de execuções; amostras locais por CLI distinta.

Entradas: experiments/sets/{onprem_sample,onprem_uc2,cloud_distinct}.jsonl, experiments/results/*.jsonl
Saídas: paper/Tables/macros_judge_extra.tex
"""
import json
from collections import defaultdict

from common import ROOT, TABLES

EXP = ROOT / "experiments"
SETS, RES = EXP / "sets", EXP / "results"
macros = {}


def M(name, value):
    assert name not in macros and name.isalpha(), name
    macros[name] = value


def pct(x, d=1):
    return "--" if x is None else f"{100 * x:.{d}f}\\%"


def load(path):
    return [json.loads(line) for line in open(path)] if path.exists() else []


def panels(path, items):
    """Veredito por CLI (1, 0 ou None) e contagens de erros; None se o arquivo estiver incompleto."""
    recs = load(path)
    if not recs:
        return None
    by = defaultdict(list)
    for r in recs:
        by[r["item_id"]].append(r["verdict"] or "")
    if any(len(by[i["id"]]) < 3 for i in items):
        print(f"aviso: {path.name} incompleto; ignorado")
        return None
    out = {}
    for iid, v in by.items():
        fav, unf = v.count("correct"), v.count("incorrect")
        out[iid] = 1 if fav >= 2 else 0 if unf >= 2 else None
    errs = sum(1 for r in recs if not r["verdict"])
    length = sum(1 for r in recs if r.get("done_reason") == "length")
    return out, errs, length


def approval(items, verd, sel):
    num = den = 0
    for it in items:
        v = verd.get(it["id"])
        if sel(it) and v is not None:
            den += it["weight"]
            num += it["weight"] * v
    return (num / den if den else None), den


def main():
    cloud = load(SETS / "cloud_distinct.jsonl")

    def inc(i):
        return i["verifier_recomendada"] == 0

    def cor(i):
        return i["verifier_recomendada"] == 1

    # ---------------------------------------------------------------- 1. deepseek-r1 com e sem prompt de sistema
    sample = load(SETS / "onprem_sample.jsonl")
    for tag, suffix in (("Sys", ""), ("NoSys", "_nosys")):
        r = panels(RES / f"onprem_sample__deepseek-r1_14b{suffix}__A.jsonl", sample)
        if r:
            v, errs, length = r
            M(f"DkLoc{tag}Fpr", pct(approval(sample, v, inc)[0]))
            M(f"DkLoc{tag}Fnr", pct(1 - approval(sample, v, cor)[0]))
            M(f"DkLoc{tag}Errors", f"{errs}")
            M(f"DkLoc{tag}Length", f"{length}")
            M(f"DkLoc{tag}NoMaj", f"{sum(1 for x in v.values() if x is None)}")
            print(f"deepseek-r1 local {tag}: FPR {macros[f'DkLoc{tag}Fpr']} FNR {macros[f'DkLoc{tag}Fnr']} "
                  f"erros {errs} cortes {length}")
        r = panels(RES / f"cloud_distinct__deepseek-r1_14b{suffix}__A.jsonl", cloud)
        if r:
            v, errs, length = r
            M(f"DkCloud{tag}Fpr", pct(approval(cloud, v, inc)[0]))
            M(f"DkCloud{tag}Fnr", pct(1 - approval(cloud, v, cor)[0]))
            M(f"DkCloud{tag}Plat", pct(approval(cloud, v, lambda i: i["error_kind"].startswith("platform"))[0]))
            M(f"DkCloud{tag}Content", pct(approval(cloud, v, lambda i: i["error_kind"] == "content")[0]))
            M(f"DkCloud{tag}Errors", f"{errs}")
            M(f"DkCloud{tag}Length", f"{length}")
            print(f"deepseek-r1 nuvem {tag}: FPR {macros[f'DkCloud{tag}Fpr']} FNR {macros[f'DkCloud{tag}Fnr']} "
                  f"plataforma {macros[f'DkCloud{tag}Plat']} conteúdo {macros[f'DkCloud{tag}Content']}")
    M("DkLocN", f"{len(sample)}")

    # ---------------------------------------------------------------- 2. prompt calibrado da nuvem (W)
    uc2 = load(SETS / "onprem_uc2.jsonl")
    M("CalUcTwoCorrectN", f"{sum(1 for i in uc2 if i['stratum'] == 'uc2_correct')}")
    M("CalUcTwoIncorrectN", f"{sum(1 for i in uc2 if i['stratum'] == 'uc2_incorrect')}")
    M("CalOtherN", f"{sum(1 for i in uc2 if i['stratum'].startswith('other'))}")
    for fname, short in (("gpt-oss_20b", "Gptoss"), ("qwen3_14b", "Qwen")):
        for var in ("A", "W"):
            r = panels(RES / f"onprem_uc2__{fname}__{var}.jsonl", uc2)
            if r:
                v, errs, length = r
                for st, key in (("uc2_correct", "UcTwoFnr"), ("other_correct", "OtherFnr")):
                    a = approval(uc2, v, lambda i, st=st: i["stratum"] == st)[0]
                    M(f"Cal{short}{var}{key}", pct(None if a is None else 1 - a))
                for st, key in (("uc2_incorrect", "UcTwoFpr"), ("other_incorrect", "OtherFpr")):
                    M(f"Cal{short}{var}{key}", pct(approval(uc2, v, lambda i, st=st: i["stratum"] == st)[0]))
                M(f"Cal{short}{var}Errors", f"{errs}")
                print(f"{short} {var} (local UC2): FNR UC2 {macros[f'Cal{short}{var}UcTwoFnr']} "
                      f"FPR UC2 {macros[f'Cal{short}{var}UcTwoFpr']} FNR outros {macros[f'Cal{short}{var}OtherFnr']} "
                      f"FPR outros {macros[f'Cal{short}{var}OtherFpr']}")
        r = panels(RES / f"cloud_distinct__{fname}__W.jsonl", cloud)
        if r:
            v, errs, length = r
            M(f"Cal{short}CloudWFpr", pct(approval(cloud, v, inc)[0]))
            M(f"Cal{short}CloudWFnr", pct(1 - approval(cloud, v, cor)[0]))
            M(f"Cal{short}CloudWPlat",
              pct(approval(cloud, v, lambda i: i["error_kind"].startswith("platform"))[0]))
            a = approval(cloud, v, lambda i: cor(i) and i["scenario"].endswith("uc2"))[0]
            M(f"Cal{short}CloudWUcTwoFnr", pct(None if a is None else 1 - a))
            print(f"{short} W (nuvem): FPR {macros[f'Cal{short}CloudWFpr']} FNR {macros[f'Cal{short}CloudWFnr']} "
                  f"plataforma {macros[f'Cal{short}CloudWPlat']} FNR UC2 {macros[f'Cal{short}CloudWUcTwoFnr']}")

    out = ["% gerado por analysis/17_judge_prompt_extra.py; não editar"]
    out += [f"\\newcommand{{\\{k}}}{{{v}}}" for k, v in macros.items()]
    (TABLES / "macros_judge_extra.tex").write_text("\n".join(out) + "\n")


if __name__ == "__main__":
    main()
