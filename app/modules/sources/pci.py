"""Coleta da listagem de concursos do PCI Concursos.

O PCI e agregador, nao fonte primaria: o dado dele e copia derivada do DOU e dos
diarios oficiais. Fica aqui como CANARIO DE COBERTURA -- se um concurso aparece
no PCI e nao aparece no DOU nem no Querido Diario, isso e um sinal de lacuna na
coleta, nao uma linha melhor.

VERIFICADO EM 06/09/2026

  - `robots.txt` do site permite `/concursos/` (o `Allow: /` geral) e proibe
    explicitamente `/*.pdf` e `/*.php`;
  - a listagem NAO precisa de JavaScript: httpx puro devolve os 454 cards, com
    os mesmos seletores `.da/.ea/.na`. O Playwright/Firefox que o pipeline
    antigo usava era custo sem contrapartida;
  - os PDFs de edital NAO sao coletados daqui, por dois motivos somados: o
    `robots.txt` os proibe e o site passou a servi-los atras de Cloudflare
    Turnstile, com `href="javascript:void(0)"` e `rel="nofollow"`. O documento
    equivalente esta na origem oficial, de graca.
"""

import asyncio
import logging
from datetime import date
from typing import Dict, List, Optional

import httpx
from selectolax.parser import HTMLParser

from modules.sources.base import TIPO_ABERTURA, RawContest, register
from modules.scraping.transform import clean_contest

logger = logging.getLogger(__name__)

LISTAGEM_URL = "https://www.pciconcursos.com.br/concursos/"

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

SELETOR_CARDS = "div.da, div.ea, div.na"


@register
class PciAdapter:
    """Le a listagem publica de concursos abertos do PCI."""

    name = "pci"

    def __init__(self, timeout: float = 45.0, max_retries: int = 3):
        self.timeout = timeout
        self.max_retries = max_retries

    async def discover(self, dia: Optional[date] = None) -> List[RawContest]:
        """Baixa a listagem, normaliza e devolve os concursos abertos.

        O parametro `dia` existe para cumprir o contrato de SourceAdapter, mas a
        listagem do PCI e sempre o estado atual: nao ha consulta por data.
        """
        async with self._sessao() as client:
            resposta = await self._get(client, LISTAGEM_URL)

        cards = extrair_cards(resposta.text)

        if not cards:
            logger.error(
                "A listagem do PCI devolveu ZERO cards. Seletores %s provavelmente mudaram.",
                SELETOR_CARDS,
            )
            return []

        concursos = clean_contest(cards)

        encontrados = [para_raw(c) for c in concursos]
        logger.info("PCI: %d cards lidos, %d concursos normalizados.", len(cards), len(encontrados))

        return encontrados

    async def fetch_full_text(self, raw: RawContest) -> Optional[str]:
        """O PCI nao expoe o documento: os PDFs estao atras de Turnstile e do robots."""
        return None

    def _sessao(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    async def _get(self, client: httpx.AsyncClient, url: str, params: Optional[Dict] = None):
        """GET com retry e backoff exponencial."""
        ultima: Optional[Exception] = None

        for tentativa in range(1, self.max_retries + 1):
            try:
                resposta = await client.get(url, params=params)
                resposta.raise_for_status()
                return resposta
            except Exception as e:
                ultima = e
                if tentativa < self.max_retries:
                    espera = 2 ** (tentativa - 1)
                    logger.warning(
                        "PCI %s falhou (tentativa %d/%d): %s. Retentando em %ds",
                        url, tentativa, self.max_retries, e, espera,
                    )
                    await asyncio.sleep(espera)

        raise ultima


def extrair_cards(html: str) -> List[str]:
    """Extrai os cards no formato "texto\\nlink" que clean_contest consome.

    Reaproveita a normalizacao ja testada em modules/scraping/transform.py em vez
    de duplicar o parsing posicional das linhas do card.
    """
    arvore = HTMLParser(html)
    cards = []

    for no in arvore.css(SELETOR_CARDS):
        link = no.attributes.get("data-url")
        if not link:
            continue

        texto = no.text(separator="\n", strip=True)
        cards.append(f"{texto}\n{link}")

    return cards


def para_raw(concurso: Dict) -> RawContest:
    """Converte o dict normalizado do transform para o modelo comum de fonte."""
    return RawContest(
        source=PciAdapter.name,
        external_id=concurso["fingerprint"],
        orgao=concurso["orgao"],
        titulo=concurso.get("cargo") or concurso["orgao"],
        link=concurso["link"],
        tipo=TIPO_ABERTURA,
        resumo=concurso.get("info", ""),
        uf=concurso.get("uf", ""),
        hierarquia=concurso.get("info", ""),
        identidade=concurso["link"],
        campos={
            "cargo": concurso.get("cargo", ""),
            "nivel": concurso.get("nivel", ""),
            "data_limite": concurso.get("data_limite", ""),
            "inscricao_inicio": concurso.get("inscricao_inicio"),
            "inscricao_fim": concurso.get("inscricao_fim"),
        },
    )
