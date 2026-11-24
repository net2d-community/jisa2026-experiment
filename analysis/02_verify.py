"""Aplica o analisador determinístico (analyzer/dsm2cli_verifier.py, sem alterações) às duas campanhas.

Entrada: data/derived/runs.csv (01_build_runs.py) e analyzer/scenarios/.
Saídas:
  - data/derived/verifier_clis.csv: um registro por (cenário, CLI distinta), com veredito, cobertura,
    categorias, achados e linhas não reconhecidas nas três políticas
  - results/analyzer_runs.csv (VERSIONADO): uma linha por execução, com tradutor, juiz, cenário,
    repetição, hash da CLI, veredito do analisador nas três políticas e vereditos dos juízes
"""
import csv
import json

from common import DERIVED, POLICIES, RESULTS, SCENARIOS
from dsm2cli_verifier import POLICIES as VPOL
from dsm2cli_verifier import platform_of, verify

assert set(POLICIES) == set(VPOL)


def main():
    scen = {p.stem: json.loads(p.read_text()) for p in sorted(SCENARIOS.glob("*.json"))}
    with open(DERIVED / "runs.csv", encoding="utf-8") as fh:
        runs = list(csv.DictReader(fh))

    cache = {}
    for r in runs:
        if r["has_cli"] != "1":
            continue
        key = (r["scenario"], r["cli_sha256"])
        if key in cache:
            continue
        sc = scen[r["scenario"]]
        plat = platform_of(sc["device"]["manufacturer"])
        assert plat == r["vendor"]
        cli = json.loads(r["cli_json"])
        cache[key] = (cli, {pn: verify(sc["dsm"], plat, cli, VPOL[pn]) for pn in POLICIES})

    with open(DERIVED / "verifier_clis.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["scenario", "cli_sha256", "cli_json"]
                   + [f"{x}_{pn}" for pn in POLICIES for x in ("correct", "coverage", "categories", "findings")]
                   + ["unknown_lines"])
        for (sid, sha), (cli, res) in sorted(cache.items()):
            row = [sid, sha, json.dumps(cli, ensure_ascii=False)]
            for pn in POLICIES:
                a = res[pn]
                row += [int(a.correct), f"{a.coverage:.3f}", "|".join(a.categories),
                        " ; ".join(f"[{f.category}] {f.detail}" for f in a.findings)]
            row.append(" | ".join(res["recomendada"].unknown_lines))
            w.writerow(row)

    RESULTS.mkdir(parents=True, exist_ok=True)
    cols = ["campaign", "batch_id", "run_name", "translator", "judge", "is_self", "scenario", "vendor", "uc",
            "round", "repetition", "translator_status", "pipeline_error_type", "error_origin", "cli_sha256",
            "translator_output_sha256"] \
        + [f"analyzer_{pn}" for pn in POLICIES] \
        + ["j1_model", "j1_verdict", "j2_model", "j2_verdict", "j3_model", "j3_verdict",
           "judge_fault", "panel_verdict", "run_class"]
    with open(RESULTS / "analyzer_runs.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in runs:
            out = dict(r)
            for pn in POLICIES:
                if r["has_cli"] == "1":
                    out[f"analyzer_{pn}"] = "correct" if cache[(r["scenario"], r["cli_sha256"])][1][pn].correct \
                        else "incorrect"
                else:
                    out[f"analyzer_{pn}"] = "no_cli"
            w.writerow(out)
    print(f"{len(runs)} execuções; {len(cache)} pares (cenário, CLI) distintos verificados.")
    print(f"-> {DERIVED / 'verifier_clis.csv'}\n-> {RESULTS / 'analyzer_runs.csv'}")


if __name__ == "__main__":
    main()
