"""Testes no Nexus 9000v (NX-OS 9.3(14)) do laboratório containerlab.
Cada teste: volta ao checkpoint 'base' (estado de fábrica), aplica a CLI em modo de configuração,
coleta comandos de verificação. Saída: results/nxos_<teste>.txt e results/nxos_resumo.csv."""
import csv, re, time
from nx import run

HOST = "clab-jisa-nxos01"
ref = {u: [l for l in open(f"cli/cisco_uc{u}_ref.txt").read().splitlines() if l] for u in range(1, 6)}
no_feat = lambda u: [l for l in ref[u] if l != "feature interface-vlan"]
SHOW_SVI = ["show running-config interface Vlan{v}", "show ip interface brief", "show ipv6 interface brief",
            "show feature | include interface-vlan"]
TESTS = [
    ("C1_uc3_sem_feature", no_feat(3), [s.format(v=200) for s in SHOW_SVI]),
    ("M_uc4_sem_feature", no_feat(4), [s.format(v=300) for s in SHOW_SVI]),
    ("M_uc5_sem_feature", no_feat(5), [s.format(v=400) for s in SHOW_SVI]),
    ("REF_uc1", ref[1], ["show running-config interface Ethernet1/2", "show vlan id 20"]),
    ("REF_uc2", ref[2], ["show running-config interface Ethernet1/3", "show interface Ethernet1/3 trunk", "show vlan brief"]),
    ("REF_uc3", ref[3], [s.format(v=200) for s in SHOW_SVI]),
    ("REF_uc4", ref[4], [s.format(v=300) for s in SHOW_SVI] + ["show ipv6 interface Vlan300"]),
    ("REF_uc5", ref[5], [s.format(v=400) for s in SHOW_SVI] + ["show ipv6 interface Vlan400"]),
    ("C4_vlan_nome_mesma_linha", ["vlan 20 name experimento"], ["show vlan id 20"]),
    ("C5_descricao_com_aspas", ["interface Ethernet1/2", 'description "host-access experimento"'],
     ["show running-config interface Ethernet1/2"]),
]
ERR = re.compile(r"(% ?Invalid|Invalid command|ERROR|Error:|% Incomplete|not allowed|Cannot)", re.I)

rows = []
for name, cli, shows in TESTS:
    run(HOST, ["rollback running-config checkpoint base"], wait=25)
    out_cfg = run(HOST, ["configure terminal"] + cli + ["end"], wait=1.5)
    out_show = run(HOST, shows, wait=1.5)
    (open(f"results/nxos_{name}.txt", "w")).write("### CONFIG\n" + out_cfg + "\n### SHOW\n" + out_show)
    errs = [l.strip() for l in out_cfg.splitlines() if ERR.search(l)]
    rows.append(dict(teste=name, linhas=len(cli), erros=len(errs), mensagens=" | ".join(errs)[:400]))
    print(f"{name:28s} erros={len(errs)}  {(' | '.join(errs))[:200]}")
run(HOST, ["rollback running-config checkpoint base"], wait=25)
with open("results/nxos_resumo.csv", "w", newline="") as fh:
    w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
