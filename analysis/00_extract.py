"""Extrai os 36 lotes válidos da campanha on-premises v2 para data/extracted/onprem-v2/.

Confere: exatamente os 36 sufixos do CLAUDE.md, nenhum lote excluído, 150 execuções
por lote com request/response/meta. Reexecutável: lotes já extraídos e completos são pulados.
"""
import re
import zipfile

from common import EXCLUDED_BATCHES, EXTRACTED, ONPREM_MODELS, ONPREM_ZIPS, VALID_BATCHES

PAT = re.compile(r"jisa_exp_v1_(.+?)-(.+?)_3judges__([0-9a-f]{8})\.zip$")


def main():
    EXTRACTED.mkdir(parents=True, exist_ok=True)
    found = {}
    for z in sorted(ONPREM_ZIPS.glob("*.zip")):
        m = PAT.search(z.name)
        assert m, f"nome de lote inesperado: {z.name}"
        tr, jg, suf = ONPREM_MODELS[m.group(1)][0], ONPREM_MODELS[m.group(2)][0], m.group(3)
        assert suf not in EXCLUDED_BATCHES, f"lote excluído presente: {z.name}"
        assert VALID_BATCHES.get((tr, jg)) == suf, f"lote fora da lista do CLAUDE.md: {z.name}"
        assert (tr, jg) not in found, f"par duplicado: {tr} -> {jg}"
        found[(tr, jg)] = z
    assert set(found) == set(VALID_BATCHES), "faltam lotes"

    for (tr, jg), z in sorted(found.items()):
        top = z.stem
        dest = EXTRACTED / top
        runs = list((dest / "raw").glob("*/response.json")) if dest.exists() else []
        if len(runs) != 150:
            with zipfile.ZipFile(z) as Z:
                Z.extractall(EXTRACTED)
        raw = dest / "raw"
        dirs = [d for d in raw.iterdir() if d.is_dir()]
        assert len(dirs) == 150, f"{top}: {len(dirs)} execuções"
        for d in dirs:
            for f in ("request.json", "response.json", "meta.json"):
                assert (d / f).exists(), f"{d}/{f} ausente"
        assert (dest / "summary.csv").exists() and (dest / "manifest.json").exists()
    print(f"OK: {len(found)} lotes x 150 execuções em {EXTRACTED}")


if __name__ == "__main__":
    main()
