# Rejulgamento das CLIs armazenadas (ablação do prompt do juiz e rejulgamento da nuvem)

Script: `rejudge.py` (sem dependência do `dsm2cli`; reproduz a chamada do juiz da campanha on-premises v2).
Conjuntos: `sets/` (gerados por `rejudge.py build-sets`). Variantes do prompt: `prompts/`
(A = original da campanha local, `2d43801c`; B = A + instrução sobre pré-requisitos; C = B + lista de referência).
Resultados: `results/` (um JSONL por conjunto × modelo × variante; o script retoma de onde parou).

## Preparação de cada máquina (RTX 5080)

```bash
git clone https://github.com/marcpohl/jisa-dsm2cli.git && cd jisa-dsm2cli
python3 -m venv experiments/.venv && experiments/.venv/bin/pip install pydantic httpx anthropic
ollama --version                  # campanha: 0.34.0
ollama pull gpt-oss:20b           # máquina 1
ollama pull qwen3:14b             # máquina 2
experiments/.venv/bin/python experiments/rejudge.py check --model gpt-oss:20b
#   digest esperado (Tabela 2): gpt-oss 17052f91a42e..., qwen3 bdbd181c33f2...
```

## Ordem de execução

1. Validação (cerca de 1 h por modelo): os tokens de prompt devem ser idênticos aos do log em todas as chamadas.
   ```bash
   experiments/.venv/bin/python experiments/rejudge.py run --model gpt-oss:20b --set validation_gpt-oss --variant A
   ```
2. Experimento (179 CLIs distintas da nuvem × 3 variantes × 3 votos), em `tmux`:
   ```bash
   for v in A B C; do experiments/.venv/bin/python experiments/rejudge.py run --model gpt-oss:20b --set cloud_distinct --variant $v; done
   ```
   A variante A é também o rejulgamento das CLIs da nuvem pelos juízes locais (parecer da Aline, apontamento 5).
3. Opus 5.5 (só na ablação; chave em `ANTHROPIC_API_KEY` ou `ant auth login`, nunca no repositório):
   ```bash
   # 0) sem chave: teste offline (servidor simulado) e estimativa de custo
   experiments/.venv/bin/python experiments/tests/test_anthropic_offline.py
   experiments/.venv/bin/python experiments/rejudge.py batch-submit --model claude-opus-5-5 --set cloud_distinct --variant C --dry-run
   # 1) piloto direto, poucas chamadas (confere o formato da resposta real)
   experiments/.venv/bin/python experiments/rejudge.py run --backend anthropic --model claude-opus-5-5 --set cloud_distinct --variant C --slots 1 --effort high --limit 10
   # 2) lote pequeno (2 a 3 pedidos) para testar o ciclo envio/coleta; depois os três lotes
   for v in A B C; do experiments/.venv/bin/python experiments/rejudge.py batch-submit --model claude-opus-5-5 --set cloud_distinct --variant $v --effort high; done
   experiments/.venv/bin/python experiments/rejudge.py batch-collect --batch-id <id>   # repetir até "ended"; não duplica
   ```
   No lote, o padrão é 1 voto por CLI (`--slots 1`). O piloto grava no mesmo arquivo da variante C; o lote C pula
   as CLIs já julgadas só na coleta, então apague o arquivo do piloto antes de coletar o lote C, ou mantenha-o e
   aceite que as 10 primeiras CLIs ficam com o voto da chamada direta. Custo estimado (Batch API, metade do preço):
   US$ 2,4–7,9 por variante, conforme o tamanho do raciocínio.

Os arquivos `.jsonl` de `results/` voltam para este repositório e são analisados por `analysis/16_rejudge.py`.
