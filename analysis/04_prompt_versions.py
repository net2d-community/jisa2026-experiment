"""Identifica as versões dos prompts usadas na campanha on-premises v2.

Tradutor: os logs registram translator_prompt_sha256 = SHA-256(system + "\\n\\n" + user). O script
reproduz o hash de cada execução com cada versão candidata do template.

Juiz: os logs não registram hash do prompt do juiz, só o número de tokens do prompt de cada chamada
(observed_generation.prompt_tokens). O script calibra a razão tokens/caractere de cada modelo nas
chamadas de tradutor (texto exato conhecido) e prevê o tamanho do prompt do juiz com cada versão
candidata; a versão usada é a que reproduz as contagens registradas.

Entrada: data/extracted/onprem-v2/ e docs/prompts/.
Saídas:
  - data/derived/prompt_version_check.csv (por modelo juiz: tokens observados e previstos por versão)
  - paper/Tables/macros_prompts.tex (macros usados no texto)
"""
import csv
import hashlib
import json
import statistics as st
from collections import defaultdict

from common import DERIVED, EXTRACTED, ROOT, TABLES

P = ROOT / "docs" / "prompts"
TRANSLATOR = {
    "onprem-v2 (df682f55)": (P / "onprem-v2-recuperado" / "translator_v1.txt").read_text(encoding="utf-8"),
    "main/cloud (14283ae2)": (P / "translator_v1.txt").read_text(encoding="utf-8"),
}
JUDGE = {
    "main (2d43801c)": (P / "judge_v1.txt").read_text(encoding="utf-8"),
    "cloud (28c1004e)": (P / "wiarc-dsm2cli-1d57a5e" / "judge_v1.txt").read_text(encoding="utf-8"),
}


def jdump(o):
    return json.dumps(o, indent=2, sort_keys=True, ensure_ascii=False)


def translator_text(tpl, dev, dsm):
    return "You are DSM2CLI-TRANSLATOR.\n\n" + tpl.replace("{{DEVICE_SPEC}}", jdump(dev)).replace(
        "{{DSM_JSON}}", jdump(dsm))


def judge_text(tpl, role, dev, dsm, cli):
    numbered = "\n".join(f"{i}: {line}" for i, line in enumerate(cli, start=1))
    return "You are DSM2CLI-JUDGE.\n\n" + (tpl.replace("{{JUDGE_ROLE}}", role)
                                           .replace("{{DEVICE_SPEC}}", jdump(dev))
                                           .replace("{{DSM_JSON}}", jdump(dsm))
                                           .replace("{{CLI_LINES_NUMBERED}}", numbered))


def main():
    hash_hits = defaultdict(int)
    hash_total = 0
    runs_total = 0
    tr_ratio = defaultdict(list)
    judge_obs = defaultdict(list)  # tag -> [(chars por versão), tokens]
    tr_tpl = TRANSLATOR["onprem-v2 (df682f55)"]
    for f in sorted(EXTRACTED.glob("*/raw/*/response.json")):
        r = json.loads(f.read_text())
        dev, dsm = r["input"]["device"], r["input"]["dsm"]
        target = (r["translation"].get("artifacts") or {}).get("translator_prompt_sha256")
        runs_total += 1
        if target:
            hash_total += 1
            for name, tpl in TRANSLATOR.items():
                if hashlib.sha256(translator_text(tpl, dev, dsm).encode("utf-8")).hexdigest() == target:
                    hash_hits[name] += 1
        calls = {m["where"]: m for m in r["provenance"]["models"]}
        og = calls["translator"].get("observed_generation") or {}
        if og.get("prompt_tokens"):
            tr_ratio[calls["translator"]["requested_tag"]].append(
                og["prompt_tokens"] / len(translator_text(tr_tpl, dev, dsm)))
        cli = r["translation"].get("cli") or []
        for v in r.get("votes") or []:
            c = calls.get("judge:" + v["judge_role"]) or {}
            og = c.get("observed_generation") or {}
            if cli and og.get("prompt_tokens"):
                chars = {name: len(judge_text(tpl, v["judge_role"], dev, dsm, cli)) for name, tpl in JUDGE.items()}
                judge_obs[c["requested_tag"]].append((chars, og["prompt_tokens"]))

    assert hash_hits["onprem-v2 (df682f55)"] == hash_total, "hash do tradutor não reproduzido"
    assert hash_hits["main/cloud (14283ae2)"] == 0

    rows, dev_by_version = [], defaultdict(list)
    for tag in sorted(judge_obs):
        ratio = st.mean(tr_ratio[tag])
        row = {"judge_model": tag, "tokens_per_char_translator": f"{ratio:.4f}",
               "n_calls": len(judge_obs[tag]),
               "mean_observed_tokens": f"{st.mean(t for _, t in judge_obs[tag]):.0f}"}
        for name in JUDGE:
            pred = [ch[name] * ratio for ch, _ in judge_obs[tag]]
            dev = st.mean(abs(p - t) / t for p, (_, t) in zip(pred, judge_obs[tag]))
            row[f"mean_predicted_{name}"] = f"{st.mean(pred):.0f}"
            row[f"mean_abs_rel_dev_{name}"] = f"{dev:.4f}"
            dev_by_version[name].append(dev)
        rows.append(row)

    best = min(dev_by_version, key=lambda n: max(dev_by_version[n]))
    assert best == "main (2d43801c)", f"versão do juiz inesperada: {best}"
    assert max(dev_by_version[best]) < min(dev_by_version["cloud (28c1004e)"]) / 3

    DERIVED.mkdir(parents=True, exist_ok=True)
    with open(DERIVED / "prompt_version_check.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    pct = lambda x: f"{100 * x:.0f}\\%"
    macros = {
        "PromptTranslatorHashHits": f'{hash_hits["onprem-v2 (df682f55)"]:,}',
        "PromptTranslatorHashTotal": f"{hash_total:,}",
        # execuções sem hash: o tradutor não devolveu saída (parou no limite de saída)
        "PromptTranslatorNoOutput": str(runs_total - hash_total),
        "PromptJudgeDevMainMax": pct(max(dev_by_version["main (2d43801c)"])),
        "PromptJudgeDevCloudMin": pct(min(dev_by_version["cloud (28c1004e)"])),
        "PromptJudgeModels": str(len(rows)),
    }
    with open(TABLES / "macros_prompts.tex", "w", encoding="utf-8") as fh:
        fh.write("% Gerado por analysis/04_prompt_versions.py. Não editar à mão.\n")
        for k, v in macros.items():
            fh.write(f"\\newcommand{{\\{k}}}{{{v}}}\n")

    print(f"tradutor: hash reproduzido em {hash_hits['onprem-v2 (df682f55)']}/{hash_total} execuções com df682f55")
    for r in rows:
        print(r)
    print(macros)


if __name__ == "__main__":
    main()
