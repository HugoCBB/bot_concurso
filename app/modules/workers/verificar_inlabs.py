"""Diagnostico do transporte INLABS: `python -m modules.workers.verificar_inlabs`.

Roda o fluxo real (login, download do ZIP, leitura dos XML) e diz se o parser
casa com o XML que o portal entrega. O mapeamento de atributos foi inferido da
documentacao do formato, nao observado -- este comando existe para confirmar ou
apontar exatamente o que ajustar.
"""

import asyncio
import logging
import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from modules.config.config import setting
from modules.sources.dou import e_concurso
from modules.sources.dou_inlabs import (
    CredenciaisAusentes,
    DouInlabsAdapter,
    verificar_formato,
)

logging.basicConfig(level=logging.INFO, format="%(levelname)-7s %(message)s")
logger = logging.getLogger(__name__)


def ultimo_dia_util(hoje: date | None = None) -> date:
    """O DOU nao publica em fim de semana."""
    dia = hoje or date.today()
    while dia.weekday() >= 5:
        dia -= timedelta(days=1)
    return dia


async def main() -> int:
    """Executa o diagnostico e devolve o codigo de saida."""
    print("=" * 66)
    print("DIAGNOSTICO DO TRANSPORTE INLABS")
    print("=" * 66)

    if not setting.inlabs_email or not setting.inlabs_password:
        print("\nFALTA CREDENCIAL")
        print("  Cadastre-se em https://inlabs.in.gov.br/acessar.php e defina")
        print("  INLABS_EMAIL e INLABS_PASSWORD em app/.env")
        return 1

    print(f"\n  conta      : {setting.inlabs_email}")
    dia = ultimo_dia_util()
    print(f"  dia alvo   : {dia} ({'util' if dia.weekday() < 5 else 'fim de semana'})")

    adapter = DouInlabsAdapter(secoes=("do3",))

    print("\n  [1/3] login e download do pacote da secao do3...")
    try:
        async with adapter._sessao() as client:
            materias = await adapter._baixar_secao(client, dia, "do3")
    except CredenciaisAusentes as e:
        print(f"        FALHOU: {e}")
        return 1
    except Exception as e:
        print(f"        FALHOU: {type(e).__name__}: {e}")
        print("        Confira usuario e senha, e se o pacote do dia ja foi publicado.")
        return 1

    print(f"        ok: {len(materias)} materias lidas do ZIP")

    print("\n  [2/3] o XML casa com o que o parser espera?")
    relatorio = verificar_formato(materias)
    print(f"        materias           : {relatorio.get('materias')}")
    print(f"        campos sempre vazios: {relatorio.get('campos_sempre_vazios') or 'nenhum'}")
    for campo, amostra in (relatorio.get("amostra") or {}).items():
        print(f"          {campo:10s} = {amostra!r}")

    if not relatorio.get("ok"):
        print("\n        FORMATO DIVERGENTE")
        print("        Ajuste ATRIBUTOS/_texto_de em modules/sources/dou_inlabs.py")
        print("        para os nomes que aparecem acima.")
        return 2

    print("        ok: todos os campos que o classificador consome vieram preenchidos")

    print("\n  [3/3] classificacao")
    concursos = [m for m in materias if e_concurso(m)]
    print(f"        {len(concursos)} de {len(materias)} materias sao sobre concurso")
    for m in concursos[:5]:
        print(f"          [{m.get('artType')}] {(m.get('title') or '')[:60]}")

    print("\n" + "=" * 66)
    print("TRANSPORTE INLABS VERIFICADO. Rode a descoberta completa com:")
    print("  python -m modules.workers.run_discovery_job")
    print("=" * 66)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
