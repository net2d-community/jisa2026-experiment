# Prompts do dsm2cli (tradutor e juiz)

Cópias dos prompts `translator_v1.txt` e `judge_v1.txt`, com a proveniência de cada versão. Levantamento feito em 08/11/2026.

| Arquivo | SHA-256 (16 primeiros) | Origem | Usado em |
|---|---|---|---|
| `translator_v1.txt` | `14283ae2a1a972bc` | `net2d-community/dsm2cli`, `main` @ `8f26308` | — (versão atual do `main`) |
| `judge_v1.txt` | `2d43801c64c3c9ee` | `net2d-community/dsm2cli`, `main` @ `8f26308` | — (versão atual do `main`) |
| `wiarc-dsm2cli-1d57a5e/translator_v1.txt` | `14283ae2a1a972bc` | `dsm2cli` @ `1d57a5e` (branch `sbrc26-wiarc`) | **Nuvem (WIARC)**; commit registrado em `wiarc2026-experiment/reproducibility/versions.md` |
| `wiarc-dsm2cli-1d57a5e/judge_v1.txt` | `28c1004eba7be1c4` | `dsm2cli` @ `1d57a5e` | **Nuvem (WIARC)** |
| `onprem-v2-recuperado/translator_v1.txt` | `df682f55997830c5` | cópia local do código (`~/Downloads/jisa/dsm2cli-main`, depois movida para a Lixeira); **não existe em nenhum ref público** | **On-premises v2**, confirmado por hash (ver abaixo) |
| `onprem-v2-recuperado/judge_v1.txt` | `2d43801c64c3c9ee` | mesma cópia local (igual ao `main`) | **On-premises v2**, identificado pelas contagens de tokens (ver abaixo) |

## Como a versão da v2 foi confirmada

Os logs da v2 registram `translation.artifacts.translator_prompt_sha256` = SHA-256 de `system + "\n\n" + user`, sendo `system = "You are DSM2CLI-TRANSLATOR."` e `user` o template com `{{DEVICE_SPEC}}` e `{{DSM_JSON}}` substituídos (`json.dumps(indent=2, sort_keys=True, ensure_ascii=False)`). Os 15 hashes distintos (um por cenário) são reproduzidos **15/15** com `onprem-v2-recuperado/translator_v1.txt` e **0/15** com a versão do `main`.

Os logs **não** registram hash do prompt do juiz, mas registram os tokens do prompt de cada chamada (`observed_generation.prompt_tokens`). O script `analysis/04_prompt_versions.py` calibra a razão tokens/caractere de cada modelo nas chamadas de tradutor (texto exato conhecido) e prevê o tamanho do prompt do juiz com cada versão candidata (renderizado como no `dsm2cli/judge/llm_judge.py` da cópia local: `system = "You are DSM2CLI-JUDGE."`, CLI numerada `i: linha`). Resultado (10/11/2026), nos 6 modelos juízes:

| Versão do juiz | Tamanho | Desvio médio entre tokens previstos e registrados |
|---|---|---|
| `2d43801c` (`main`) | 5.496 caracteres | 4,6% a 5,5% |
| `28c1004e` (nuvem) | 8.216 caracteres | 36,9% a 38,2% |
| `f2c69f82` (antiga) | 2.924 caracteres | muito abaixo (não testada em detalhe) |

Conclusão: a v2 usou o juiz `2d43801c`. É uma identificação por tamanho, não por hash; uma versão desconhecida de tamanho parecido não pode ser descartada, mas a cópia local de código, cujo tradutor reproduz o hash 15/15, contém exatamente essa versão do juiz.

## Diferenças entre as versões

- **Tradutor, nuvem → v2:** a v2 acrescenta a "CONFIGURATION PAYLOAD RULE" e proíbe explicitamente `system-view`, `conf t`, `quit`, `return` e `display` (a versão da nuvem proíbe `exit`, mas não cita `quit`).
- **Juiz, nuvem (`28c1004e`) → `main`/v2 (`2d43801c`):** a versão da nuvem tem seções de calibração que o `main` não tem: "INTERFACE / VLAN SEMANTIC CALIBRATION", "SEMANTIC RULE FOR TAGGED + UNTAGGED" (aceita a VLAN nativa também na lista de permitidas), "EVIDENCE THRESHOLD FOR DIVERGENCE" e "OMISSION CALIBRATION". São as refinações de UC2 citadas na seção 3.8 do artigo original. O `main` não descende de `1d57a5e`.
