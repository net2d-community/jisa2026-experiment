# dsm2cli-verifier — avaliador de referência determinístico

Avaliador sem LLM e sem humanos para traduções DSM→CLI do dsm2cli. Serve como referência para
medir a qualidade dos tradutores e a confiabilidade dos juízes LLM.

## Como funciona

1. **Requisitos (o que configurar):** derivados automaticamente dos DSMs. Cada campo folha vira um
   requisito com contexto (global, VLAN ou interface). São 114 requisitos nos 15 cenários do
   dsm2cli-bench, mais 7 pré-requisitos de plataforma. Ver `out/tabela_requisitos.csv`.
2. **Sintaxe (como configurar):** padrões aceitos por plataforma (NX-OS, EOS, VRP), baseados na
   documentação dos fabricantes, incluindo equivalências observadas nas 179 CLIs distintas do WIARC
   (máscara ou prefixo, `vlan batch`, `allowed vlan add`, porta hybrid no VRP etc.).
3. **Verificação:** a CLI é dividida em contextos (bloco de VLAN, bloco de interface) e cada
   requisito é checado no contexto correto. Saída: veredito, cobertura e achados classificados como
   omissão, divergência, estrutural ou extra.
4. **Política normativa:** a política do contrato vem dos prompts `translator_v1` e `judge_v1`
   (DSM normativo, sem defaults nem estado prévio, VLAN criada com nome, comandos de sessão proibidos).

## Chaves de política

| Chave | strict | recomendada | lenient | Fundamento |
|---|---|---|---|---|
| `require_platform_prereqs` | sim | sim | não | Sem estado prévio, `interface VlanN` falha no NX-OS sem `feature interface-vlan`; IPv6 no VRP exige `ipv6` global e `ipv6 enable` na interface |
| `huawei_vlan_description_as_name` (aceitar) | não | não | sim | No VRP, `name` define o nome da VLAN; `description` é outro atributo |
| `exit_quit_allowed` | não | sim | sim | O contrato proíbe `exit`; `quit` pode ser lido como navegação (regra 6) |
| `accept_quoted_description` | não | sim | sim | Incerto: em várias plataformas as aspas viram parte do texto |
| `unknown_lines_invalidate` | sim | não | não | Linhas não reconhecidas podem ser equivalências não previstas |
| `huawei_accept_hybrid` | não | sim | sim | Porta hybrid (pvid + untagged + tagged) realiza o comportamento de `mode=tagged` |

A política **recomendada** liga só as chaves com fundamento técnico verificável. As demais entram na
análise de sensibilidade (seção 7 do relatório), que mostra o efeito isolado de cada uma.

**Premissas documentadas:**
- troca implícita de contexto é aceita (uma nova linha `interface`/`vlan` entra no novo contexto
  sem `exit`/`quit`);
- `switchport` em portas Ethernet do NX-OS não é exigido (depende de `system default switchport`);
- linhas não reconhecidas são listadas para revisão (seção 9 do relatório).

## Validação do verificador (sem humanos)

- **Sanidade:** a CLI de referência gerada para cada cenário é aprovada em 15/15 cenários nas três políticas.
- **Mutação:** defeitos injetados automaticamente (remover linha, alterar valor, inserir comando
  proibido, tirar comando do contexto, inserir configuração extra, fundir VLAN e nome numa linha).
  Na política strict, 100% dos mutantes são detectados e classificados na categoria correta.
  Na lenient, mutantes de pré-requisito e de linha extra não são detectados, por definição da política.

## Arquivos

| Arquivo | Conteúdo |
|---|---|
| `dsm2cli_verifier.py` | núcleo: derivação de requisitos, sintaxe, parser, verificação, CLI de referência |
| `run_all.py` | tabela de requisitos, sanidade, mutação e reavaliação do WIARC |
| `avaliar_execucoes.py` | aplica o verificador a qualquer diretório de execuções (formato WIARC ou local) |
| `out/RELATORIO.md` | relatório completo com todas as tabelas |
| `out/tabela_requisitos.csv` | o "gabarito": requisitos por cenário com sintaxe aceita |
| `out/cli_referencia.txt` | CLI de referência gerada para os 15 cenários |
| `out/mutacao_detalhe.csv` | cada mutante e se foi detectado |
| `out/wiarc_clis_unicas.csv` | as 179 CLIs distintas do WIARC com vereditos |
| `out/wiarc_execucoes.csv` | as 750 execuções do WIARC com júri publicado, júri reparado e verificador |

## Uso

```bash
# reproduzir tudo com os dados do WIARC
git clone https://github.com/net2d-community/dsm2cli-bench.git
git clone https://github.com/net2d-community/wiarc2026-experiment.git
python run_all.py dsm2cli-bench/scenarios wiarc2026-experiment/data/raw out

# avaliar o experimento local (JISA)
python avaliar_execucoes.py dsm2cli-bench/scenarios <dir_do_batch>/raw resultado_local.csv
```

Requer apenas Python 3.9+ (biblioteca padrão).

## Limitações

O verificador checa aderência ao DSM segundo padrões de sintaxe definidos pelos autores; não executa
a CLI em equipamento. Cobre só as primitivas dos 5 UCs. Equivalências não previstas aparecem como
linhas não reconhecidas e devem ser consideradas na análise de sensibilidade.
