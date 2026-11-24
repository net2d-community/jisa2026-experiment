"""Aplica no laboratório todas as CLIs distintas de Cisco ou Arista (as duas campanhas) e verifica o estado.

Uso: python3 run_exec.py cisco|arista
Fonte: data/derived/verifier_clis.csv (uma linha por CLI distinta por cenário).
Saída: results/exec_<vendor>.csv (uma linha por CLI; retomável) e results/exec/<cenário>/<sha12>.txt (log bruto)."""
import csv, json, os, sys, time
import pandas as pd
from exec_lib import Dev, check_state

vendor = sys.argv[1]
os.chdir(os.path.dirname(os.path.abspath(__file__)))
clis = pd.read_csv("../data/derived/verifier_clis.csv")
clis = clis[clis.scenario.str.startswith(vendor + "_")].sort_values(["scenario", "cli_sha256"])
out_csv = f"results/exec_{vendor}.csv"
done = set(pd.read_csv(out_csv).cli_sha256 + "|" + pd.read_csv(out_csv).scenario) if os.path.exists(out_csv) else set()
FIELDS = ["scenario", "cli_sha256", "n_lines", "n_rejected", "rejected", "exec_ok", "failed_reqs", "reqs_json", "secs"]
fh = open(out_csv, "a", newline=""); w = csv.DictWriter(fh, fieldnames=FIELDS)
if not done:
    w.writeheader()
dev = Dev(vendor)
for i, r in enumerate(clis.itertuples()):
    if f"{r.cli_sha256}|{r.scenario}" in done:
        continue
    it = json.load(open(f"../analyzer/scenarios/{r.scenario}.json"))["dsm"]["interface"]
    cli = [l for l in json.loads(r.cli_json) if l.strip()]
    t0 = time.time()
    for attempt in range(3):
        try:
            dev.reset(); res, log = dev.apply(cli); ok, raw = check_state(dev, it); break
        except Exception as e:  # sessão caiu: reconecta e repete
            print("retry", r.scenario, r.cli_sha256[:12], e, flush=True)
            try: dev.close()
            except Exception: pass
            time.sleep(10); dev = Dev(vendor)
    else:
        raise SystemExit("falhou 3 vezes")
    os.makedirs(f"results/exec/{r.scenario}", exist_ok=True)
    with open(f"results/exec/{r.scenario}/{r.cli_sha256[:12]}.txt", "w") as f:
        f.write("### CLI\n" + "\n".join(cli) + "\n### APPLY\n" + log + "\n### STATE\n" +
                json.dumps(ok, indent=1) + "\n### RAW\n" + json.dumps(raw, indent=1, default=str))
    rej = [f"{l} => {m}" for l, a, m in res if not a]
    w.writerow(dict(scenario=r.scenario, cli_sha256=r.cli_sha256, n_lines=len(cli), n_rejected=len(rej),
                    rejected=" | ".join(rej), exec_ok=int(all(ok.values())),
                    failed_reqs="|".join(k for k, v in ok.items() if not v), reqs_json=json.dumps(ok),
                    secs=round(time.time() - t0, 1)))
    fh.flush()
    print(i, r.scenario, r.cli_sha256[:12], "ok" if all(ok.values()) else "FAIL", len(rej), flush=True)
dev.reset(); dev.close()
print("FIM", vendor)
