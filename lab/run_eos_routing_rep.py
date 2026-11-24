"""Item 2 do parecer: a SVI do EOS funciona sem 'ip routing' / 'ipv6 unicast-routing'?
Monta um vizinho na mesma VLAN (SVI do Nexus, 192.168.40.2 e 2001:db8:400::2), aplica no Arista a CLI de
referência do UC5 (dual-stack) e testa ping na própria sub-rede, antes e depois de habilitar o roteamento.
Saída: results/eos_routing_rep.txt"""
from nx import run
from run_eos import cli

NX = "clab-jisa-nxos01"
run(NX, ["rollback running-config checkpoint base"], wait=25)
nx_out = run(NX, ["configure terminal", "feature interface-vlan", "vlan 400", "interface Ethernet1/1",
                  "switchport access vlan 400", "no shutdown", "interface Vlan400",
                  "ip address 192.168.40.2/24", "ipv6 address 2001:db8:400::2/64", "no shutdown", "end"], wait=2)
cli(["configure replace flash:base.cfg"])
ref5 = [l for l in open("cli/arista_uc5_ref.txt").read().splitlines() if l]
a_cfg = cli(["configure terminal"] + ref5 + ["interface Ethernet1", "switchport access vlan 400", "end"])
import time; time.sleep(20)
checks = ["show running-config all | include ^no ip routing|^ip routing|ipv6 unicast-routing",
          "show ip interface brief", "show ipv6 interface brief",
          "ping 192.168.40.2 repeat 3", "ping ipv6 2001:db8:400::2 repeat 3",
          "show ip route connected", "show ipv6 route connected"]
before = cli(checks); time.sleep(15); before2 = cli(["ping 192.168.40.2 repeat 5", "show arp", "show ip arp"]); time.sleep(15); before3 = cli(["ping 192.168.40.2 repeat 5"])
cli(["configure terminal", "ip routing", "ipv6 unicast-routing", "end"]); time.sleep(5)
after = cli(checks)
cli(["configure replace flash:base.cfg"])
run(NX, ["rollback running-config checkpoint base"], wait=25)
open("results/eos_routing_rep.txt", "w").write("### NEXUS (vizinho)\n" + nx_out + "\n### ARISTA CONFIG\n" + a_cfg +
                                           "\n### SEM ip routing\n" + before + "\n### SEM ip routing (repeticao 2, apos 15 s)\n" + before2 + "\n### SEM ip routing (repeticao 3, apos 30 s)\n" + before3 + "\n### COM ip routing\n" + after)
print("=== SEM ip routing ===\n" + before[-3000:]); print("=== COM ip routing ===\n" + after[-1800:])
