# Validação em laboratório (containerlab)

Versão mínima da validação por execução sugerida pelo orientador e pelo parecer: as CLIs de referência do verificador, os mutantes sem pré-requisito do NX-OS e o estado de roteamento do EOS. Rodada em 22/11/2026.

## Ambiente

| Nó | Imagem | Versão |
|---|---|---|
| `nxos01` | Cisco Nexus 9000v (`vrnetlab/cisco_n9kv:9300-9.3.14`) | NX-OS 9.3(14), a mesma dos cenários |
| `arista01` | Arista cEOS-lab (`ceos:4.34.9.2M`) | EOS 4.34.9.2M (os cenários citam vEOS-lab, EOS 4.34) |

Topologia: `jisa.clab.yml` (três enlaces Nexus–Arista, nas interfaces dos cenários). Subir: `sg clab_admins -c "containerlab deploy -t jisa.clab.yml"`; derrubar: `... containerlab destroy -t jisa.clab.yml`.

Scripts: `nx.py` (SSH no Nexus), `run_nxos.py`, `run_eos.py`, `run_eos_routing.py` e `run_eos_routing_rep.py`. CLIs de referência em `cli/` (geradas por `reference_cli` do verificador). Saídas brutas em `results/`.

Procedimento: cada teste parte do estado de fábrica (Nexus: `rollback running-config checkpoint base`; Arista: `configure replace flash:base.cfg`), aplica a CLI em modo de configuração e registra os comandos recusados e as verificações (`show`).

## Resultados

### Cisco NX-OS 9.3(14)

| Teste | Resultado |
|---|---|
| Estado de fábrica | `interface-vlan` **desligada** |
| UC3, UC4 e UC5 **sem** `feature interface-vlan` | `interface VlanN` **recusado** (`% Invalid command`); a descrição e os endereços que vêm depois também são recusados; a SVI não existe |
| CLIs de referência UC1 a UC5 (com o pré-requisito nas SVIs) | todas aceitas, sem nenhum erro |
| `vlan 20 name experimento` numa linha | recusado |
| `description "host-access experimento"` | aceito; as aspas ficam na configuração |

### Arista EOS 4.34

| Teste | Resultado |
|---|---|
| Estado de fábrica | `no ip routing` e `no ipv6 unicast-routing` |
| CLIs de referência UC1 a UC5 | todas aceitas, sem nenhum erro |
| SVI do UC5 sem `ip routing` | interface **up/up**, IPv4 e IPv6 ativos, rotas conectadas instaladas; ping a um vizinho na mesma VLAN: IPv4 5/5 (a primeira rodada perdeu 3/3 por resolução ARP; as duas seguintes, 5/5 e 5/5) e IPv6 3/3 |
| SVI do UC5 com `ip routing` e `ipv6 unicast-routing` | igual (ping 3/3 nos dois) |
| `vlan 20 name experimento` numa linha | recusado |
| `description "host-access experimento"` | aceito; as aspas aparecem como parte da descrição (`show interfaces description`) |

## Leitura

- **NX-OS:** o `feature interface-vlan` é um pré-requisito de parser. Sem ele, a SVI não pode nem ser criada. Isso sustenta em equipamento a regra da política recomendada.
- **EOS:** `ip routing` e `ipv6 unicast-routing` não são necessários para a SVI existir nem para funcionar na própria sub-rede; servem para rotear entre sub-redes. O verificador está certo em não cobrá-los para o que o DSM declara (uma SVI com endereço).
- **VRP:** não testado aqui (sem imagem). O teste em equipamento real (`docs/testes_equipamento_real.md`, H1 a H4) decide se o `ipv6` global é pré-requisito de parser, como o `feature` do NX-OS, ou habilitação de encaminhamento, como o `ip routing` do EOS.
- **Aspas:** nos dois fabricantes, as aspas viram parte do texto, o que sustenta a regra da política strict.

## Validação completa por execução (22/11/2026)

Todas as **406 CLIs distintas** de Cisco (184) e Arista (222) das duas campanhas foram aplicadas a partir do estado de fábrica (`run_exec.py`, biblioteca `exec_lib.py`). O oráculo de execução lê o estado em JSON e compara cada campo com o DSM (VLANs e nomes, modo, VLAN de acesso ou nativa, lista permitida exata, endereços, descrição, estado administrativo). Saídas: `results/exec_{cisco,arista}.csv`, logs em `results/exec/`. Análise: `analysis/12_execution.py` (tabela `paper/Tables/tab_execution.tex`, macros `macros_exec.tex`, consolidado `results/lab_execution.csv`).

- Corretas na execução: 97 de 406 (Cisco 20,7%, Arista 26,6%); sem nenhum comando recusado: 46,1%.
- Verificador × execução (por CLI): strict 89,9% (κ 0,69), **recomendada 89,2% (κ 0,71)**, lenient 80,3% (κ 0,53).
- Lenient no Cisco: 36 CLIs de SVI aceitas sem `feature interface-vlan` falham na execução (a SVI não existe).
- 44 divergências da recomendada: 21 descrição com aspas (o equipamento guarda as aspas); 4 `allowed vlan add` num trunk novo (a lista continua ALL); 1 linha posterior que desfaz a anterior (`no switchport trunk native vlan tag` volta a nativa para 1, Arista); 17 CLIs que dependem do padrão de fábrica (sem `no shutdown` ou sem `switchport mode access`; o verificador exige estado explícito); 1 linha recusada sem efeito no estado.
- Com aspas toleradas e lista que contém o DSM: recomendada 93,6% (κ 0,84), 1 falsa aceitação.
- Juízes × execução: júri da nuvem FPR 99,3% (FNR 0%); júri local FPR 58,4% (FNR 11,7%); os FPR por juiz ficam próximos dos medidos contra a recomendada.
