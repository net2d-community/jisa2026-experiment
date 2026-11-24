"""Constantes, caminhos e regras compartilhadas pelos scripts de analysis/.

As regras de classificação seguem o CLAUDE.md (seção 5, decisões fechadas) e valem
para as duas campanhas (nuvem e on-premises v2).
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ONPREM_ZIPS = DATA / "onpremisses-v2"
CLOUD_RAW = DATA / "cloud-wiarc"
EXTRACTED = DATA / "extracted" / "onprem-v2"
DERIVED = DATA / "derived"
RESULTS = ROOT / "results"
TABLES = ROOT / "paper" / "Tables"
FIGURES = ROOT / "paper" / "Figures"
ANALYZER = ROOT / "analyzer"
SCENARIOS = ANALYZER / "scenarios"

sys.path.insert(0, str(ANALYZER))

# Modelos locais: chave do nome do lote -> (nome curto, tag Ollama)
ONPREM_MODELS = {
    "gpt_oss_20b": ("gpt-oss", "gpt-oss:20b"),
    "qwen_3_14b": ("qwen3", "qwen3:14b"),
    "deepseek_r1_14b": ("deepseek-r1", "deepseek-r1:14b"),
    "gemma4_e4b": ("gemma4", "gemma4:e4b"),
    "ministral_3_14b": ("ministral3", "ministral-3:14b"),
    "cogito_14b": ("cogito", "cogito:14b"),
}
ONPREM_ORDER = [v[0] for v in ONPREM_MODELS.values()]
TAG_TO_SHORT = {tag: short for short, tag in ONPREM_MODELS.values()}

# 36 lotes válidos (CLAUDE.md, seção 3.4): (tradutor, juiz) -> sufixo do batch_id
VALID_BATCHES = {
    ("gpt-oss", "gpt-oss"): "309378d5", ("gpt-oss", "qwen3"): "d45f8c83",
    ("gpt-oss", "deepseek-r1"): "dfd2f6c4", ("gpt-oss", "gemma4"): "46a9d868",
    ("gpt-oss", "ministral3"): "82add0a6", ("gpt-oss", "cogito"): "0f9fde23",
    ("qwen3", "gpt-oss"): "fde66f8b", ("qwen3", "qwen3"): "2680b320",
    ("qwen3", "deepseek-r1"): "51301a37", ("qwen3", "gemma4"): "50059b6e",
    ("qwen3", "ministral3"): "d581f0b3", ("qwen3", "cogito"): "0e1950ac",
    ("deepseek-r1", "gpt-oss"): "069c5b38", ("deepseek-r1", "qwen3"): "e878cda1",
    ("deepseek-r1", "deepseek-r1"): "47b93b75", ("deepseek-r1", "gemma4"): "8cb5fa50",
    ("deepseek-r1", "ministral3"): "bdea2c4a", ("deepseek-r1", "cogito"): "c4fbd38e",
    ("gemma4", "gpt-oss"): "d238432e", ("gemma4", "qwen3"): "0e5e2038",
    ("gemma4", "deepseek-r1"): "df6be283", ("gemma4", "gemma4"): "9d49ab92",
    ("gemma4", "ministral3"): "e9c86659", ("gemma4", "cogito"): "caaf9b6d",
    ("ministral3", "gpt-oss"): "e7c9b5d2", ("ministral3", "qwen3"): "de332583",
    ("ministral3", "deepseek-r1"): "c2ea9979", ("ministral3", "gemma4"): "cfd101e1",
    ("ministral3", "ministral3"): "19895b0a", ("ministral3", "cogito"): "6ab476c1",
    ("cogito", "gpt-oss"): "7c9c7af2", ("cogito", "qwen3"): "f11acbf0",
    ("cogito", "deepseek-r1"): "93550da3", ("cogito", "gemma4"): "83631bd8",
    ("cogito", "ministral3"): "fd0c86b1", ("cogito", "cogito"): "2fce6867",
}
EXCLUDED_BATCHES = {"a8d3251a"}  # gpt-oss -> gpt-oss com model_seed 2025

# Nuvem: perfil -> nome curto do tradutor. Painel fixo de juízes (gpt-5-mini, não gpt-5.4-mini).
CLOUD_TRANSLATORS = {
    "p01_openai": "gpt-5", "p02_anthropic": "claude-opus-4-6", "p03_gemini": "gemini-2.5-pro",
    "p04_deepseek": "deepseek-chat", "p05_xai": "grok-4-1-fast-reasoning",
}
CLOUD_ORDER = list(CLOUD_TRANSLATORS.values())
CLOUD_JUDGES = ["gpt-5-mini", "claude-haiku-4-5", "gemini-2.5-flash-lite"]

VENDORS = {"cisco": "Cisco NX-OS", "huawei": "Huawei VRP", "arista": "Arista EOS"}
VENDOR_ORDER = ["cisco", "huawei", "arista"]
UC_ORDER = ["uc1", "uc2", "uc3", "uc4", "uc5"]
POLICIES = ["recomendada", "strict", "lenient"]  # recomendada = referência principal

# Origem dos erros de pipeline
TRANSLATOR_ERRORS = {
    "translator:status_unsupported_no_detail", "translator:reasoning_without_content",
    "translator:json_invalid", "invalid_output",
}
JUDGE_ERRORS = {"judge:reasoning_without_content", "judge:json_invalid"}
INFRA_ERRORS = {"provider_error"}


def error_origin(pipeline_error_type: str | None) -> str:
    if not pipeline_error_type:
        return ""
    if pipeline_error_type in TRANSLATOR_ERRORS:
        return "translator"
    if pipeline_error_type in JUDGE_ERRORS:
        return "judge"
    if pipeline_error_type in INFRA_ERRORS:
        return "infra"
    raise ValueError(f"tipo de erro de pipeline sem origem definida: {pipeline_error_type}")


def classify(has_cli: bool, origin: str, votes: list[tuple[str, bool]]) -> tuple[str, str]:
    """Aplica as regras do CLAUDE.md a uma execução.

    votes: lista de (veredito, erro) por slot de juiz.
    Retorna (veredito_do_painel, classe), com classe em:
      correct | incorrect | translator_failure | excluded_no_majority | excluded_infra
    """
    if not has_cli:
        if origin == "infra":
            return "", "excluded_infra"
        return "", "translator_failure"
    valid = [v for v, err in votes if not err]
    fav = sum(1 for v in valid if v == "correct")
    unfav = sum(1 for v in valid if v == "incorrect")
    if fav >= 2:
        return "correct", "correct"
    if unfav >= 2:
        return "incorrect", "incorrect"
    return "", "excluded_no_majority"


def wilson(k: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))
