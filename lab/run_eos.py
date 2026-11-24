"""Testes no Arista cEOS-lab 4.34 do laboratório containerlab.
Cada teste: substitui a configuração pela de fábrica salva (flash:base.cfg), aplica a CLI, coleta verificações.
Para SVIs, um passo extra (fora da CLI testada) coloca Ethernet1, ligada ao Nexus, na VLAN, para a SVI poder
ficar ativa, e coleta o estado de roteamento. Saída: results/eos_<teste>.txt e results/eos_resumo.csv."""
import csv, re, subprocess

def cli(cmds):
    script = "\n".join(cmds)
    r = subprocess.run(["sg", "docker", "-c", "docker exec -i clab-jisa-arista01 Cli -p 15"],
                       input=script, capture_output=True, text=True)
    return r.stdout + r.stderr

ref = {u: [l for l in open(f"cli/arista_uc{u}_ref.txt").read().splitlines() if l] for u in range(1, 6)}
def svi(v): return ["show running-config interfaces Vlan%d" % v, "show ip interface brief", "show ipv6 interface brief",
                    "show running-config all | include ip routing|ipv6 unicast-routing", "show ip route connected",
                    "show ipv6 route connected"]
TESTS = [("REF_uc1", ref[1], ["show running-config interfaces Ethernet2", "show vlan id 20"], None),
         ("REF_uc2", ref[2], ["show running-config interfaces Ethernet3", "show interfaces Ethernet3 trunk"], None),
         ("REF_uc3", ref[3], svi(200), 200),
         ("REF_uc4", ref[4], svi(300), 300),
         ("REF_uc5", ref[5], svi(400), 400),
         ("A_vlan_nome_mesma_linha", ["vlan 20 name experimento"], ["show vlan id 20"], None),
         ("A_descricao_com_aspas", ["interface Ethernet2", 'description "host-access experimento"'],
          ["show running-config interfaces Ethernet2", "show interfaces Ethernet2 description"], None)]
ERR = re.compile(r"(% ?Invalid|% Incomplete|% Error|not supported|% Ambiguous)", re.I)

if __name__ == "__main__":
    print(cli(["copy running-config flash:base.cfg"])[-200:])
    rows = []
    for name, c, shows, vid in TESTS:
        cli(["configure replace flash:base.cfg"])
        out_cfg = cli(["configure terminal"] + c + ["end"])
        extra = ""
        if vid:
            extra = cli(["configure terminal", "interface Ethernet1", "switchport access vlan %d" % vid, "end"])
        out_show = cli(shows)
        open(f"results/eos_{name}.txt", "w").write("### CONFIG\n" + out_cfg + "\n### EXTRA (porta na VLAN)\n" + extra +
                                                    "\n### SHOW\n" + out_show)
        errs = [l.strip() for l in out_cfg.splitlines() if ERR.search(l)]
        rows.append(dict(teste=name, linhas=len(c), erros=len(errs), mensagens=" | ".join(errs)[:400]))
        print(f"{name:26s} erros={len(errs)}  {(' | '.join(errs))[:200]}")
    cli(["configure replace flash:base.cfg"])
    with open("results/eos_resumo.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)
