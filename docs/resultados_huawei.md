# Testes das regras do VRP em equipamento real

Executados em 22/11/2026 pelo autor num **Huawei S5735-L24P4S-A1, VRP V200R021C00SPC100** (mesma família do equipamento dos cenários, S5735-L48T4X-A1). Partida: `ipv6` global desligado. Nome do equipamento omitido. Comandos em `docs/comandos_huawei.txt`; nada foi salvo (`save`) e a configuração foi desfeita no fim.

| Teste | Comandos | Resultado | Regra do verificador |
|---|---|---|---|
| H1 | `ipv6 address 2001:db8:300::1 64` na Vlanif300, sem nenhuma habilitação | **recusado**: `Error: Unrecognized command found at '^' position.` | pré-requisito confirmado |
| H2 | `ipv6 enable` na Vlanif300, sem o `ipv6` global | gravado, com aviso `Info: Please enable IPv6 function in system view.` | o `ipv6 enable` depende do global |
| H3 | `ipv6` global, sem `ipv6 enable` na interface; depois `ipv6 address ...` | **recusado**: `Error: Unrecognized command found at '^' position.` | `ipv6 enable` na interface também é pré-requisito |
| H4 | CLI de referência do UC4 (`ipv6` global + `ipv6 enable` + endereço) | tudo aceito; endereço `2001:DB8:300::1/64` na interface (estado DOWN e TENTATIVE por não haver porta ativa na VLAN) | referência aceita |
| H5 | `name experimento` e `description experimento` na VLAN 20 | campos separados em `display vlan 20 verbose` (`VLAN Name` e `Description`) | `name` × `description` confirmado |
| H6 | `vlan-name experimento` dentro da VLAN 20 | **recusado**: `Unrecognized command` | `vlan-name` inválido confirmado |
| H7 | `vlan 20 name experimento` numa linha | **recusado**: `Error:Too many parameters found at '^' position.` | forma numa linha inválida |
| H8 | porta híbrida (PVID 20, tagged 10 30, untagged 20) | aceito; `display port vlan`: hybrid, PVID 20, tagged 10 30 | equivalência híbrida aceita pela recomendada confirmada |
| H9 | `description "host-access experimento"` | gravado **com as aspas** | regra das aspas (strict) confirmada |
| H10 | SVI IPv4 (Vlanif200, `ip address 192.168.20.1 24`) sem habilitação global | aceito | sem pré-requisito para IPv4, como no verificador |

Observações:
- `undo shutdown` na Vlanif é redundante (`Info: Interface Vlanif300 is not shutdown.`): a Vlanif nasce ligada, como as interfaces do EOS no laboratório.
- Para H8, a porta GE0/0/3 (desligada, sem uso) foi devolvida ao padrão antes e restaurada depois; H9 usou a GE0/0/2.

Conclusão: no VRP, o endereço IPv6 só é aceito com **as duas** habilitações (`ipv6` global e `ipv6 enable` na interface); ambas são pré-requisitos de parser, como o `feature interface-vlan` do NX-OS, e não habilitação de encaminhamento, como o `ip routing` do EOS. As regras da política recomendada para o VRP ficam como estão; o efeito no ranking da nuvem apontado no parecer não se aplica.
