"""Coleta de concursos municipais pelo Querido Diario.

Cobre a esfera que o DOU nao alcanca: os municipios, que sao mais da metade dos
concursos do Brasil. API aberta, sem chave, mantida pela Open Knowledge Brasil.

VERIFICADO EM 06/09/2026

  - `https://api.queridodiario.org.br/robots.txt` traz `User-agent: * / Allow: /`
    e a API responde 200 a User-Agent de robo identificado, ao contrario do DOU;
  - licenca CC-BY: exige creditar a fonte na interface (veja CREDITO);
  - `txt_url` entrega o texto do diario JA EXTRAIDO, o que elimina OCR;
  - `scraped_since` funciona como cursor incremental, o que resolve o atraso de
    coleta observado (o dado mais recente tinha cerca de 8 dias). E por causa
    desse atraso que a janela padrao e de 30 dias e nao de 1: uma janela curta
    demais termina ANTES do dado existir e devolve zero;
  - `offset` acima de 10.000 devolve HTTP 500: a janela precisa ser estreita o
    bastante para o resultado caber nesse teto.

PRECISAO MEDIDA, E POR QUE ISSO IMPORTA

Buscar "concurso publico" em diario municipal traz sobretudo atos que CITAM
concursos antigos. Em 634 trechos reais de julho e agosto de 2026:

    nomeacao e afins       37,2%
    resultado/homologacao  36,3%
    convocacao             18,6%
    retificacao             6,6%
    abertura                1,3%

Conferindo os 8 classificados como abertura, cerca de metade eram falsos
positivos (instrucao de prova, autorizacao administrativa). O trecho de 400
caracteres e curto demais para veredito, entao abertura sai daqui com
confianca BAIXA e precisa do texto integral para confirmacao.

Os demais tipos nao sao ruido a descartar: convocacao, retificacao e resultado
sao exatamente os eventos de ciclo de vida que a vigilancia do produto observa.
"""

import asyncio
import logging
import re
from datetime import date, timedelta
from typing import Dict, List, Optional

import httpx

from modules.sources.base import (
    CONFIANCA_ALTA,
    CONFIANCA_BAIXA,
    classificar_evento,
    TIPO_ABERTURA,
    TIPO_CONVOCACAO,
    TIPO_OUTRO,
    TIPO_RESULTADO,
    TIPO_RETIFICACAO,
    RawContest,
    register,
)

logger = logging.getLogger(__name__)

API_URL = "https://api.queridodiario.org.br"
GAZETTES_URL = f"{API_URL}/gazettes"

USER_AGENT = "BotConcurso/1.0 (+https://github.com/HugoCBB/bot-concurso)"

CREDITO = "Dados de diarios municipais: Querido Diario / Open Knowledge Brasil (CC-BY)"

TERMO_PADRAO = '"concurso público"'
OFFSET_MAXIMO = 10_000
PAGE_SIZE = 100

PAUSA_ENTRE_PAGINAS = 1.0

BACKOFF_SOBRECARGA = (5, 15, 30)
STATUS_SOBRECARGA = frozenset({429, 502, 503, 504})

REGRAS_TIPO = (
    (TIPO_RETIFICACAO, r"retifica|prorroga|altera[çc][ãa]o do edital|adiamento"),
    (TIPO_RESULTADO, r"homologa|resultado|classifica|gabarito|nota de corte"),
    (TIPO_CONVOCACAO, r"convoca"),
    (TIPO_OUTRO, r"nomea|posse|exonera|admiss[ãa]o|demiss|rescis"),
    (TIPO_ABERTURA, r"edital de abertura|abertura de inscri|estar[ãa]o abertas|"
                    r"torna p[úu]blic[ao] a abertura|abertura do concurso|abre inscri"),
)

_NUMERO_EDITAL_RE = re.compile(
    r"(?:concurso\s+p[úu]blico|edital)[^0-9]{0,45}?n?[ºo°.\s]{0,4}(\d{1,4})\s*/\s*(\d{4})",
    re.I,
)
_ESPACOS_RE = re.compile(r"\s+")


@register
class QueridoDiarioAdapter:
    """Descobre eventos de concurso em diarios oficiais municipais."""

    name = "querido_diario"

    def __init__(
        self,
        termo: str = TERMO_PADRAO,
        janela_dias: int = 30,
        page_size: int = PAGE_SIZE,
        max_paginas: int = 20,
        timeout: float = 60.0,
        max_retries: int = 3,
    ):
        self.termo = termo
        self.janela_dias = janela_dias
        self.page_size = page_size
        self.max_paginas = max_paginas
        self.timeout = timeout
        self.max_retries = max_retries

    async def discover(self, dia: Optional[date] = None) -> List[RawContest]:
        """Coleta o que o Querido Diario RASPOU na janela que termina no dia.

        O corte e por `scraped_at`, nao por data de publicacao, de proposito: a
        coleta deles tem atraso variavel, e cortar por publicacao faria o job
        perder diarios que chegaram depois.
        """
        ate = dia or date.today()
        desde = ate - timedelta(days=self.janela_dias)

        diarios = await self._buscar_tudo(desde, ate)

        encontrados: List[RawContest] = []
        vistos = set()

        for diario in diarios:
            for raw in diario_para_raws(diario):
                if raw.identidade in vistos:
                    continue
                vistos.add(raw.identidade)
                encontrados.append(raw)

        logger.info(
            "Querido Diario %s a %s: %d diarios, %d eventos de concurso. %s",
            desde, ate, len(diarios), len(encontrados), CREDITO,
        )

        return encontrados

    async def fetch_full_text(self, raw: RawContest) -> Optional[str]:
        """Busca o texto do diario, que o Querido Diario ja entrega extraido."""
        if not raw.texto_url:
            return None

        async with self._sessao() as client:
            try:
                resposta = await self._get(client, raw.texto_url)
            except Exception as e:
                logger.error("Falha ao buscar texto de %s: %s", raw.texto_url, e)
                return None

        return resposta.text or None

    def _sessao(self) -> httpx.AsyncClient:
        """Cliente HTTP com User-Agent que identifica o robo honestamente."""
        return httpx.AsyncClient(
            timeout=self.timeout,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    async def _buscar_tudo(self, desde: date, ate: date) -> List[Dict]:
        """Pagina os resultados respeitando o teto de offset e o ritmo da API.

        Ha uma pausa entre paginas de proposito: disparar sete requisicoes em
        rajada contra uma API publica e gratuita e o caminho mais curto para
        tomar 503 -- e para atrapalhar todo mundo que depende dela.
        """
        diarios: List[Dict] = []

        async with self._sessao() as client:
            try:
                primeira = await self._buscar_pagina(client, desde, ate, offset=0)
            except Exception as e:
                logger.error("Querido Diario indisponivel na primeira pagina: %s", e)
                return []

            total = primeira.get("total_gazettes") or 0
            diarios.extend(primeira.get("gazettes") or [])

            alcancavel = min(total, OFFSET_MAXIMO)
            if total > OFFSET_MAXIMO:
                logger.warning(
                    "Querido Diario: %d diarios na janela, mas a API so pagina ate %d. "
                    "Reduza janela_dias para nao perder resultado.",
                    total, OFFSET_MAXIMO,
                )

            offsets = list(range(self.page_size, alcancavel, self.page_size))[: self.max_paginas - 1]

            for offset in offsets:
                await asyncio.sleep(PAUSA_ENTRE_PAGINAS)
                try:
                    pagina = await self._buscar_pagina(client, desde, ate, offset)
                except Exception as e:
                    logger.error("Falha na pagina offset=%d: %s", offset, e)
                    continue
                diarios.extend(pagina.get("gazettes") or [])

            if len(offsets) + 1 < (alcancavel + self.page_size - 1) // self.page_size:
                logger.warning(
                    "Querido Diario: parei em %d de %d diarios (max_paginas=%d).",
                    len(diarios), alcancavel, self.max_paginas,
                )

        return diarios

    async def _buscar_pagina(
        self, client: httpx.AsyncClient, desde: date, ate: date, offset: int
    ) -> Dict:
        """Uma pagina de resultados da API."""
        resposta = await self._get(
            client,
            GAZETTES_URL,
            params={
                "querystring": self.termo,
                "scraped_since": desde.isoformat(),
                "scraped_until": ate.isoformat(),
                "size": self.page_size,
                "offset": offset,
                "number_of_excerpts": 3,
                "excerpt_size": 500,
                "sort_by": "descending_date",
            },
        )
        return resposta.json()

    async def _get(self, client: httpx.AsyncClient, url: str, params: Optional[Dict] = None):
        """GET com retry, recuando de verdade quando a API sinaliza sobrecarga.

        Esta e uma API publica e gratuita mantida por uma organizacao sem fins
        lucrativos. 429 e 5xx significam "vá mais devagar", nao "tente de novo
        rapido": insistir com backoff de 1s piora a situacao de quem serve e
        derruba a coleta de todo mundo.
        """
        ultima: Optional[Exception] = None

        for tentativa in range(1, self.max_retries + 1):
            try:
                resposta = await client.get(url, params=params)
                resposta.raise_for_status()
                return resposta
            except httpx.HTTPStatusError as e:
                ultima = e
                sobrecarga = e.response.status_code in STATUS_SOBRECARGA
                espera = self._espera(tentativa, sobrecarga)
                if espera is None:
                    break
                logger.warning(
                    "Querido Diario respondeu %s (tentativa %d/%d). Aguardando %ds.",
                    e.response.status_code, tentativa, self.max_retries, espera,
                )
                await asyncio.sleep(espera)
            except Exception as e:
                ultima = e
                espera = self._espera(tentativa, sobrecarga=False)
                if espera is None:
                    break
                logger.warning(
                    "Querido Diario %s falhou (tentativa %d/%d): %s. Retentando em %ds",
                    url, tentativa, self.max_retries, e, espera,
                )
                await asyncio.sleep(espera)

        raise ultima

    def _espera(self, tentativa: int, sobrecarga: bool) -> Optional[float]:
        """Segundos ate a proxima tentativa, ou None quando nao ha mais."""
        if tentativa >= self.max_retries:
            return None
        if sobrecarga:
            return BACKOFF_SOBRECARGA[min(tentativa - 1, len(BACKOFF_SOBRECARGA) - 1)]
        return 2 ** (tentativa - 1)


def classificar_tipo(trecho: str) -> str:
    """Classifica o evento pelo trecho, usando o classificador comum as fontes."""
    return classificar_evento(trecho)


def extrair_numero_edital(trecho: str) -> str:
    """Extrai 'numero/ano' do edital citado no trecho. Extraivel em ~64% dos casos."""
    achado = _NUMERO_EDITAL_RE.search(trecho or "")
    if not achado:
        return ""
    return f"{int(achado.group(1)):03d}/{achado.group(2)}"


def limpar(trecho: str) -> str:
    """Colapsa espacos e quebras do trecho devolvido pela API."""
    return _ESPACOS_RE.sub(" ", trecho or "").strip()


def diario_para_raws(diario: Dict) -> List[RawContest]:
    """Converte um diario municipal nos eventos de concurso que ele contem.

    Um diario e o jornal inteiro do municipio no dia e pode citar varios
    concursos. Cada trecho vira um evento, agrupado pelo numero do edital
    quando ele aparece.
    """
    territorio = str(diario.get("territory_id") or "")
    municipio = diario.get("territory_name") or ""
    uf = diario.get("state_code") or ""
    publicado = _parse_date(diario.get("date"))
    trechos = [limpar(t) for t in (diario.get("excerpts") or []) if limpar(t)]

    if not trechos:
        return []

    orgao = f"Prefeitura de {municipio}" if municipio else "Prefeitura"

    por_edital: Dict[str, Dict] = {}
    for trecho in trechos:
        numero = extrair_numero_edital(trecho)
        chave = numero or f"__{len(por_edital)}"
        alvo = por_edital.setdefault(chave, {"numero": numero, "trechos": []})
        alvo["trechos"].append(trecho)

    eventos = []
    for grupo in por_edital.values():
        junto = " ".join(grupo["trechos"])
        tipo = classificar_tipo(junto)
        numero = grupo["numero"]

        eventos.append(
            RawContest(
                source=QueridoDiarioAdapter.name,
                external_id=f"{territorio}:{diario.get('date')}:{numero or 's-n'}",
                orgao=orgao,
                titulo=f"Concurso Público {numero}".strip() if numero else "Concurso Público",
                link=diario.get("url") or "",
                publicado_em=publicado,
                tipo=tipo,
                resumo=junto[:2000],
                uf=uf,
                hierarquia=f"{municipio}/{uf}" if municipio else uf,
                identidade=f"{territorio}|{numero}" if numero else f"{territorio}|{diario.get('url')}",
                confianca=CONFIANCA_BAIXA if tipo == TIPO_ABERTURA else CONFIANCA_ALTA,
                texto_url=diario.get("txt_url") or "",
                documento_url=diario.get("url") or "",
                payload={
                    "territory_id": territorio,
                    "municipio": municipio,
                    "edicao": diario.get("edition"),
                    "edicao_extra": diario.get("is_extra_edition"),
                    "numero_edital": numero,
                    "scraped_at": diario.get("scraped_at"),
                    "licenca": CREDITO,
                },
            )
        )

    return eventos


def _parse_date(valor: Optional[str]) -> Optional[date]:
    """Converte a data ISO devolvida pela API."""
    if not valor:
        return None
    try:
        return date.fromisoformat(valor)
    except ValueError:
        logger.debug("Data invalida no Querido Diario: %r", valor)
        return None
