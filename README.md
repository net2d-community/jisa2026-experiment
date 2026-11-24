# jisa2026-experiment

Data, code and analysis artifacts for the extended journal version (JISA) of
*"A Reproducible Semantic Benchmark for Multivendor DSM-to-CLI Translation"* (WIARC 2026).

The extended study adds an **on-premises campaign** with six open-weight LLMs served locally with
Ollama. Every model acts both as translator and as judge (6 × 6 matrix, 36 translator → judge
combinations, 5,400 runs). The study also re-analyses the **cloud campaign** of the original paper
(750 runs) with a deterministic verifier, validates the verifier by executing the CLIs on emulated
devices, and re-judges the stored cloud CLIs with ablated judge prompts.

Related repositories:
[`dsm2cli`](https://github.com/net2d-community/dsm2cli) (translator/judge pipeline),
[`dsm2cli-bench`](https://github.com/net2d-community/dsm2cli-bench) (benchmark harness and scenarios),
[`wiarc2026-experiment`](https://github.com/net2d-community/wiarc2026-experiment) (original cloud campaign).

> Some internal notes, docstrings and comments are in Portuguese; the paper and this README are in English.

## Layout

```
data/
  onpremisses-v2/   36 zips, one per translator → judge combination (150 runs each):
                    summary.csv, manifest.json, raw/<run>/{request,response,meta}.json
  cloud-wiarc/      750 runs of the original cloud campaign: {request,response,meta}.json (+ cli.txt)
analyzer/           deterministic verifier (dsm2cli_verifier.py) and the 15 scenario DSMs (scenarios/)
analysis/           numbered scripts that produce every number, table and figure of the paper
results/            analyzer_runs.csv (verifier and judge verdicts per run), lab_execution.csv,
                    requirements_table.csv
lab/                execution-based validation (containerlab: Nexus 9000v NX-OS 9.3(14), cEOS-lab 4.34.9.2M);
                    scripts, topology and raw outputs for the 406 distinct Cisco/Arista CLIs
experiments/        judge re-judging and prompt ablation (rejudge.py), prompt variants, item sets and
                    raw results (local judges via Ollama; Claude Opus 5.5 via the Anthropic API)
docs/prompts/       translator and judge prompts of both campaigns, with provenance (README.md)
docs/               Huawei VRP rule checks on real hardware (results and command script)
paper/Tables, paper/Figures   outputs of analysis/ (as used in the manuscript)
```

## On-premises campaign (summary)

| Item | Value |
|---|---|
| Models | `gpt-oss:20b`, `qwen3:14b`, `deepseek-r1:14b`, `gemma4:e4b`, `ministral-3:14b`, `cogito:14b` |
| Design | 6 translators × 6 judges; the three judge slots of a combination use the same model; simple-majority verdict |
| Scenarios | 3 vendors (Cisco NX-OS, Huawei VRP, Arista EOS) × 5 use cases × 10 repetitions |
| Sampling | temperature 0.2 (translator) / 0.0 (judges); seed 2026; `num_ctx` 16,384; `num_predict` 12,288 |
| Runtime | Ollama 0.34.0, one NVIDIA GeForce RTX 5080 (16 GB), all calls fully GPU-resident |
| Dates | 2026-11-01 to 2026-11-03 |

The batch ids of the 36 valid combinations are listed in `analysis/common.py` (`VALID_BATCHES`).

## Reproducing the analysis

Requirements: Python 3.12 and the packages in `requirements.txt` (analysis only needs
pandas, numpy, scipy and matplotlib).

```bash
pip install -r requirements.txt
for s in analysis/[0-9]*.py; do python3 "$s" || break; done
```

The scripts run in numeric order (about 30 s in total). They extract the zips to `data/extracted/`,
write intermediate files to `data/derived/` (both git-ignored), and regenerate `results/`,
`paper/Tables/*.tex` and `paper/Figures/*.pdf`. Starting from a clean clone, the regenerated tables are
byte-identical to the committed ones.

Scripts that need external resources (their stored outputs are committed, so the analysis does not):

- `lab/run_exec.py`: re-executes the CLIs; needs the containerlab topology `lab/jisa.clab.yml` and the
  vendor images (not redistributable). See `lab/README.md`.
- `experiments/rejudge.py`: re-judges stored CLIs; needs an Ollama 0.34.0 server with the model digests of
  the campaign, or an Anthropic API key for the Opus 5.5 arm. See `experiments/README.md`.
  `experiments/tests/test_anthropic_offline.py` exercises the API path without a key.

## Classification rules used in the analysis

- **Translator failures** (`translator:*` pipeline errors, refusals, invalid JSON, reasoning without
  content) count as incorrect translations.
- **Judge failures**: if the valid votes still form a majority, the verdict stands (judge fault);
  otherwise the run leaves the denominator.
- **Infrastructure errors** (provider outage in the cloud campaign) leave the denominator.
- **Verifier policy**: *recommended* (main; missing platform prerequisites count as errors),
  *lenient* and *strict* as sensitivity analyses.

## Notes

- The on-premises v1 campaign (temperature not fixed) was discarded and is not included.
- The `host` field of `experiments/results/*.jsonl` (client machine name) was replaced by a generic value.
- Device credentials in `lab/` are the lab images' factory defaults.

## License

Apache License 2.0 (see `LICENSE`), the same license as `dsm2cli` and `dsm2cli-bench`.
