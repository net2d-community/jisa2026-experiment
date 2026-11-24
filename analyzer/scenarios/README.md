# Cenários (DSM + device)

Gerados por `analysis/01_build_runs.py` a partir dos `request.json` das duas campanhas, que são a fonte de verdade: registram exatamente o que cada modelo recebeu. O script confere que cada cenário tem um único DSM em todas as 6.150 execuções.

Comparação feita em 08/11/2026: os 15 arquivos são idênticos (como objetos JSON) aos de
`net2d-community/dsm2cli-bench@a60b2ea347d48bda4ddd6b737e34003dcbe705c9/scenarios/` e aos de
`net2d-community/wiarc2026-experiment/frozen/scenarios/`.
