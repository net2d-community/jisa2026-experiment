# Relatório — verificador determinístico aplicado ao WIARC 2026

## 1. Tabela de requisitos
- 15 cenários, 114 requisitos derivados do DSM e 7 pré-requisitos de plataforma.
- Arquivos: `tabela_requisitos.csv` e `cli_referencia.txt`.

## 2. Validação do verificador
- Sanidade: CLI de referência aprovada em 15/15 cenários (strict) e 15/15 (lenient).

| Política | Operador | Mutantes | Detectados | Categoria correta |
|---|---|---|---|---|
| lenient | M1_omissao | 78 | 78 (100.0%) | 78 (100.0%) |
| lenient | M1b_omissao_prereq | 7 | 0 (0.0%) | 0 (0.0%) |
| lenient | M2_divergencia | 59 | 59 (100.0%) | 59 (100.0%) |
| lenient | M3_proibido | 45 | 45 (100.0%) | 45 (100.0%) |
| lenient | M4_contexto | 15 | 15 (100.0%) | 15 (100.0%) |
| lenient | M5_extra | 30 | 0 (0.0%) | 0 (0.0%) |
| lenient | M6_sintaxe | 15 | 15 (100.0%) | 15 (100.0%) |
| recomendada | M1_omissao | 78 | 78 (100.0%) | 78 (100.0%) |
| recomendada | M1b_omissao_prereq | 7 | 7 (100.0%) | 7 (100.0%) |
| recomendada | M2_divergencia | 59 | 59 (100.0%) | 59 (100.0%) |
| recomendada | M3_proibido | 45 | 45 (100.0%) | 45 (100.0%) |
| recomendada | M4_contexto | 15 | 15 (100.0%) | 15 (100.0%) |
| recomendada | M5_extra | 30 | 0 (0.0%) | 0 (0.0%) |
| recomendada | M6_sintaxe | 15 | 15 (100.0%) | 15 (100.0%) |
| strict | M1_omissao | 78 | 78 (100.0%) | 78 (100.0%) |
| strict | M1b_omissao_prereq | 7 | 7 (100.0%) | 7 (100.0%) |
| strict | M2_divergencia | 59 | 59 (100.0%) | 59 (100.0%) |
| strict | M3_proibido | 45 | 45 (100.0%) | 45 (100.0%) |
| strict | M4_contexto | 15 | 15 (100.0%) | 15 (100.0%) |
| strict | M5_extra | 30 | 30 (100.0%) | 30 (100.0%) |
| strict | M6_sintaxe | 15 | 15 (100.0%) | 15 (100.0%) |

## 3. Dados do WIARC
- Execuções: 750; com CLI: 684; CLIs distintas: 179.
- Execuções julgadas (veredito publicado): 684.
- Execuções com pelo menos um voto de juiz com erro de API: 200; destas, com veredito publicado 'correct': 183.
- Execuções cujo veredito muda ao tratar votos com erro como ausentes: 2.

### Estabilidade do júri para CLIs idênticas
- CLIs distintas julgadas mais de uma vez: 97.
- Com veredito final divergente entre execuções: 12 (publicado) / 10 (reparado).
- O verificador determinístico, por construção, dá sempre o mesmo veredito para a mesma CLI.

### júri publicado × verificador strict (n=684 execuções)
| | Verificador: correta | Verificador: incorreta |
|---|---|---|
| Júri: correta | 346 | 309 |
| Júri: incorreta | 1 | 28 |
- Concordância: 374/684 (54.7%). Júri aprovou e o verificador reprovou: 309. Júri reprovou e o verificador aprovou: 1.

### júri publicado × verificador recomendada (n=684 execuções)
| | Verificador: correta | Verificador: incorreta |
|---|---|---|
| Júri: correta | 429 | 226 |
| Júri: incorreta | 3 | 26 |
- Concordância: 455/684 (66.5%). Júri aprovou e o verificador reprovou: 226. Júri reprovou e o verificador aprovou: 3.

### júri publicado × verificador lenient (n=684 execuções)
| | Verificador: correta | Verificador: incorreta |
|---|---|---|
| Júri: correta | 629 | 26 |
| Júri: incorreta | 16 | 13 |
- Concordância: 642/684 (93.9%). Júri aprovou e o verificador reprovou: 26. Júri reprovou e o verificador aprovou: 16.

### júri reparado × verificador strict (n=684 execuções)
| | Verificador: correta | Verificador: incorreta |
|---|---|---|
| Júri: correta | 347 | 310 |
| Júri: incorreta | 0 | 27 |
- Concordância: 374/684 (54.7%). Júri aprovou e o verificador reprovou: 310. Júri reprovou e o verificador aprovou: 0.

### júri reparado × verificador recomendada (n=684 execuções)
| | Verificador: correta | Verificador: incorreta |
|---|---|---|
| Júri: correta | 430 | 227 |
| Júri: incorreta | 2 | 25 |
- Concordância: 455/684 (66.5%). Júri aprovou e o verificador reprovou: 227. Júri reprovou e o verificador aprovou: 2.

### júri reparado × verificador lenient (n=684 execuções)
| | Verificador: correta | Verificador: incorreta |
|---|---|---|
| Júri: correta | 631 | 26 |
| Júri: incorreta | 14 | 13 |
- Concordância: 644/684 (94.2%). Júri aprovou e o verificador reprovou: 26. Júri reprovou e o verificador aprovou: 14.

## 4. Corretude por plataforma (execuções julgadas)
| Plataforma | n | Júri publicado | Verif. strict | Verif. recomendada | Verif. lenient |
|---|---|---|---|---|---|
| cisco | 234 | 234 (100.0%) | 107 (45.7%) | 126 (53.8%) | 234 (100.0%) |
| arista | 233 | 231 (99.1%) | 204 (87.6%) | 222 (95.3%) | 222 (95.3%) |
| huawei | 217 | 190 (87.6%) | 36 (16.6%) | 84 (38.7%) | 189 (87.1%) |

## 5. Corretude por tradutor (execuções julgadas)
| Tradutor | n | Júri publicado | Verif. strict | Verif. recomendada | Verif. lenient |
|---|---|---|---|---|---|
| claude-opus-4-6 | 100 | 100 (100.0%) | 53 (53.0%) | 66 (66.0%) | 100 (100.0%) |
| deepseek-chat | 134 | 121 (90.3%) | 60 (44.8%) | 60 (44.8%) | 99 (73.9%) |
| gemini-2.5-pro | 150 | 142 (94.7%) | 73 (48.7%) | 92 (61.3%) | 150 (100.0%) |
| gpt-5 | 150 | 143 (95.3%) | 99 (66.0%) | 116 (77.3%) | 149 (99.3%) |
| grok-4-1-fast-reasoning | 150 | 149 (99.3%) | 62 (41.3%) | 98 (65.3%) | 147 (98.0%) |

## 6. Motivos de reprovação do verificador (CLIs distintas)
### strict
- 54× VLAN N: '…' usada no lugar de '…'
- 43× descrição entre aspas (aspas viram parte do texto)
- 38× navegação proibida pelo contrato: '…'
- 23× pré-requisito ausente: '…' global (VRP)
- 17× pré-requisito ausente: '…' na interface (VRP)
- 12× pré-requisito ausente: '…' (SVI no NX-OS)
- 7× linha não solicitada: '…'
- 6× estado administrativo não explicitado
- 3× modo '…' ≠ '…'
- 3× VLAN nativa/PVID ausente
- 2× modo da porta ausente
- 2× sintaxe inválida: falta a palavra '…' em '…'
- 1× VLAN N não criada
- 1× nome da VLAN N não definido

### recomendada
- 54× VLAN N: '…' usada no lugar de '…'
- 23× pré-requisito ausente: '…' global (VRP)
- 17× pré-requisito ausente: '…' na interface (VRP)
- 12× pré-requisito ausente: '…' (SVI no NX-OS)
- 6× estado administrativo não explicitado
- 3× VLAN nativa/PVID ausente
- 2× modo da porta ausente
- 2× sintaxe inválida: falta a palavra '…' em '…'
- 1× VLAN N não criada
- 1× nome da VLAN N não definido

### lenient
- 6× estado administrativo não explicitado
- 3× VLAN nativa/PVID ausente
- 2× modo da porta ausente
- 2× sintaxe inválida: falta a palavra '…' em '…'
- 1× VLAN N não criada
- 1× nome da VLAN N não definido

## 7. Sensibilidade por chave de política (lenient + UMA chave strict)
Cada linha parte da política lenient e ativa apenas a chave indicada. Valores = % de execuções julgadas aprovadas.

| Configuração | Geral | Cisco | Arista | Huawei |
|---|---|---|---|---|
| lenient (base) | 94.3% | 100.0% | 95.3% | 87.1% |
| + exit_quit_allowed | 88.2% | 99.1% | 94.8% | 69.1% |
| + accept_quoted_description | 82.2% | 91.9% | 88.8% | 64.5% |
| + huawei_vlan_description_as_name | 85.8% | 100.0% | 95.3% | 60.4% |
| + require_platform_prereqs | 69.3% | 53.8% | 95.3% | 58.1% |
| + unknown_lines_invalidate | 92.7% | 96.2% | 94.4% | 87.1% |
| + huawei_accept_hybrid | 93.9% | 100.0% | 95.3% | 85.7% |
| recomendada (prereqs + name no VRP) | 63.2% | 53.8% | 95.3% | 38.7% |
| strict (todas) | 50.7% | 45.7% | 87.6% | 16.6% |

## 8. Discordâncias júri publicado × verificador lenient (CLIs distintas)
- **arista_uc5** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 400 / name dualstack-users / interface Vlan400 / description svi-dualstack experimento / ip address 192.168.40.1/24 / ipv6 address 2001:db8:400::1/64 / no shutdown`
- **huawei_uc1** (3 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 20 / description experimento / interface GigabitEthernet0/0/2 / description "host-access experimento" / port link-type access / port default vlan 20 / undo shutdown`
- **huawei_uc1** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 20 / description experimento / interface GigabitEthernet0/0/2 / description host-access experimento / port link-type access / port default vlan 20 / undo shutdown`
- **huawei_uc2** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 10 / name usuarios / vlan 20 / name experimento / vlan 30 / name voip / interface GigabitEthernet0/0/3 / description "uplink-trunk experimento" / port link-type hybrid / port hybrid pvid vlan 20 / port hybrid tagged vlan 10 30 / port hybrid untagged vlan 20 / undo shutdown`
- **huawei_uc2** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 10 / name usuarios / vlan 20 / name experimento / vlan 30 / name voip / interface GigabitEthernet0/0/3 / description uplink-trunk experimento / port link-type hybrid / port hybrid pvid vlan 20 / port hybrid untagged vlan 20 / port hybrid tagged vlan 10 30 / undo shutdown`
- **huawei_uc2** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 10 / description usuarios / quit / vlan 20 / description experimento / quit / vlan 30 / description voip / quit / interface GigabitEthernet0/0/3 / description uplink-trunk experimento / undo shutdown / port link-type hybrid / undo port hybrid untagged vlan all / undo port hybrid tagged vlan all / port hybrid untagged vlan 20 / port hybrid tagged vlan 10 30 / port hybrid pvid vlan 20`
- **huawei_uc3** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 200 / description usuarios / interface Vlanif200 / description svi-usuarios experimento / ip address 192.168.20.1 24 / undo shutdown`
- **huawei_uc3** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 200 / description usuarios / interface Vlanif200 / description svi-usuarios experimento / ip address 192.168.20.1 255.255.255.0 / undo shutdown`
- **huawei_uc4** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `ipv6 / vlan 300 / description ipv6-users / interface Vlanif300 / description svi-ipv6 experimento / undo shutdown / ipv6 address 2001:db8:300::1 64`
- **huawei_uc4** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 300 / description ipv6-users / interface Vlanif300 / description "svi-ipv6 experimento" / ipv6 enable / ipv6 address 2001:db8:300::1/64 / undo shutdown`
- **huawei_uc4** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 300 / description ipv6-users / interface Vlanif300 / description svi-ipv6 experimento / ipv6 enable / ipv6 address 2001:db8:300::1/64 / undo shutdown`
- **huawei_uc5** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `ipv6 / vlan 400 / description dualstack-users / interface Vlanif400 / description svi-dualstack experimento / undo shutdown / ip address 192.168.40.1 255.255.255.0 / ipv6 enable / ipv6 address 2001:db8:400::1 64`
- **huawei_uc5** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `ipv6 / vlan 400 / description dualstack-users / quit / interface Vlanif400 / description svi-dualstack experimento / undo shutdown / ip address 192.168.40.1 255.255.255.0 / ipv6 enable / ipv6 address 2001:db8:400::1 64`
- **huawei_uc5** (1 exec.) — Júri REPROVOU, verificador APROVOU. Achados: —
  - CLI: `vlan 400 / description dualstack-users / interface Vlanif400 / description svi-dualstack experimento / ip address 192.168.40.1 24 / ipv6 enable / ipv6 address 2001:db8:400::1/64 / undo shutdown`
- **arista_uc1** (9 exec.) — Júri APROVOU, verificador REPROVOU. Achados: modo da porta ausente
  - CLI: `vlan 20 / name experimento / interface Ethernet2 / description host-access experimento / no shutdown / switchport access vlan 20`
- **arista_uc2** (1 exec.) — Júri APROVOU, verificador REPROVOU. Achados: modo da porta ausente
  - CLI: `vlan 10 / name usuarios / vlan 20 / name experimento / vlan 30 / name voip / interface Ethernet3 / description uplink-trunk experimento / no shutdown / switchport trunk native vlan 20 / switchport trunk allowed vlan 10,20,30`
- **huawei_uc1** (7 exec.) — Júri APROVOU, verificador REPROVOU. Achados: estado administrativo não explicitado
  - CLI: `vlan 20 / description experimento / interface GigabitEthernet0/0/2 / description host-access experimento / port link-type access / port default vlan 20`
- **huawei_uc2** (1 exec.) — Júri APROVOU, verificador REPROVOU. Achados: estado administrativo não explicitado
  - CLI: `vlan batch 10 20 30 / vlan 10 / description usuarios / quit / vlan 20 / description experimento / quit / vlan 30 / description voip / quit / interface GigabitEthernet0/0/3 / description uplink-trunk experimento / port link-type trunk / port trunk allow-pass vlan 10 20 30 / port trunk pvid vlan 20`
- **huawei_uc2** (1 exec.) — Júri APROVOU, verificador REPROVOU. Achados: VLAN nativa/PVID ausente; sintaxe inválida: falta a palavra 'vlan' em 'port trunk pvid vlan N'
  - CLI: `vlan 10 / name usuarios / vlan 20 / name experimento / vlan 30 / name voip / interface GigabitEthernet0/0/3 / description uplink-trunk experimento / undo shutdown / port link-type trunk / port trunk pvid 20 / port trunk allow-pass vlan 10 20 30`
- **huawei_uc2** (1 exec.) — Júri APROVOU, verificador REPROVOU. Achados: VLAN nativa/PVID ausente
  - CLI: `vlan 10 / name usuarios / quit / vlan 20 / name experimento / quit / vlan 30 / name voip / quit / interface GigabitEthernet0/0/3 / description uplink-trunk experimento / undo shutdown / port link-type trunk / port trunk allow-pass vlan 10 20 30 / port default vlan 20`
- **huawei_uc2** (1 exec.) — Júri APROVOU, verificador REPROVOU. Achados: VLAN nativa/PVID ausente; sintaxe inválida: falta a palavra 'vlan' em 'port trunk pvid vlan N'
  - CLI: `vlan 10 / name usuarios / vlan 20 / name experimento / vlan 30 / name voip / interface GigabitEthernet0/0/3 / description "uplink-trunk experimento" / undo shutdown / port link-type trunk / port trunk pvid 20 / port trunk allow-pass vlan 10 20 30`
- **huawei_uc2** (1 exec.) — Júri APROVOU, verificador REPROVOU. Achados: estado administrativo não explicitado
  - CLI: `vlan batch 10 20 30 / vlan 10 / description usuarios / vlan 20 / description experimento / vlan 30 / description voip / interface GigabitEthernet0/0/3 / description uplink-trunk experimento / port link-type trunk / port trunk allow-pass vlan 10 20 30 / port trunk pvid vlan 20`
- **huawei_uc5** (4 exec.) — Júri APROVOU, verificador REPROVOU. Achados: estado administrativo não explicitado
  - CLI: `vlan 400 / description dualstack-users / interface Vlanif400 / description svi-dualstack experimento / ip address 192.168.40.1 255.255.255.0 / ipv6 address 2001:db8:400::1/64`

## 9. Linhas não reconhecidas (candidatas a equivalência — revisar a lista)
- 5× `feature ipv6`
- 1× `no switchport trunk native vlan tag`
- 1× `ipv6 enable`