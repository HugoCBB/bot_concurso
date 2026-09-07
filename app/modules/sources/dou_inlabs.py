"""Transporte oficial do DOU: portal INLABS da Imprensa Nacional.

O INLABS e o canal sancionado para acesso automatizado ao Diario Oficial. A
propria pagina declara existir para "disponibilizar as informacoes publicadas no
Diario Oficial da Uniao em um formato proprio de dados abertos (XML),
facilitando e fomentando o processamento dos dados publicados".

Exige cadastro gratuito em https://inlabs.in.gov.br/acessar.php e as credenciais
em INLABS_EMAIL e INLABS_PASSWORD.

VERIFICADO EM 06/09/2026, com conta real

  - login por formulario, cookie de sessao e download do ZIP diario funcionam;
  - o pacote 2026-09-04-DO3.zip trouxe 2.534 materias, e TODOS os campos que o
    classificador consome vieram preenchidos: o mapeamento em ATRIBUTOS, que
    havia sido inferido da documentacao do formato, estava correto;
  - 23 das 2.534 materias eram sobre concurso -- mais que as ~16 observadas pelo
    site, porque aqui o texto vem integral e nao truncado em 400 caracteres;
  - o DOU nao publica em fim de semana: `discover` recua ate o ultimo dia util,
    senao um domingo pediria um pacote inexistente e pareceria falha de formato.

`verificar_formato()` continua no modulo e e chamado por
`python -m modules.workers.verificar_inlabs`: se a Imprensa Nacional mudar o
XML, ele aponta exatamente qual campo ajustar.

A camada de classificacao (modules/sources/dou.py) e independente do transporte
e foi calibrada contra 14.006 materias reais.
"""

import asyncio
import io
import logging
import zipfile
from datetime import date, timedelta
from typing import Dict, List, Optional
from xml.etree import ElementTree

import httpx

from modules.config.config import setting
from modules.sources.base import RawContest, register
from modules.sources.dou import SECOES, e_concurso, materia_para_raw

logger = logging.getLogger(__name__)

BASE_URL = "https://inlabs.in.gov.br"
LOGIN_URL = f"{BASE_URL}/logar.php"
DOWNLOAD_URL = f"{BASE_URL}/index.php"

USER_AGENT = "BotConcurso/1.0 (+https://github.com/HugoCBB/bot-concurso)"

PAUSA_ENTRE_SECOES = 2.0

BACKOFF_LOGIN = (15, 30, 60)

MAX_RECUOS = 3

ATRIBUTOS = {
    "artType": "artType",
    "pubDate": "pubDate",
    "pubName": "pubName",
    "numberPage": "numberPage",
    "editionNumber": "editionNumber",
    "id": "id",
    "name": "name",
}

CAMPOS_ESPERADOS = ("title", "content", "artType", "pubDate")


class CredenciaisAusentes(RuntimeError):
    """Levantada quando INLABS_EMAIL/INLABS_PASSWORD nao estao configurados."""


@register
class DouInlabsAdapter:
    """Baixa o DOU em XML pelo canal oficial e devolve os atos sobre concurso."""

    name = "dou"

    def __init__(
        self,
        secoes: tuple = SECOES,
        timeout: float = 300.0,
        max_retries: int = 3,
        dias: int = 1,
    ):
        self.secoes = secoes
        self.timeout = timeout
        self.max_retries = max_retries
        self.dias = dias

    async def discover(self, dia: Optional[date] = None) -> List[RawContest]:
        """Baixa as secoes dos ultimos dias uteis e devolve os atos sobre concurso.

        O DOU nao publica em fim de semana: pedir o pacote de um sabado devolve
        vazio, e tratar isso como falha de formato seria alarme falso. Por isso a
        data e recuada ate o ultimo dia util.

        `dias` permite recuperar dias uteis anteriores quando uma execucao falha.
        Cada dia sao ~100 MB por secao, entao o padrao e 1.

        Se o pacote do dia alvo vier vazio, recua para o dia util anterior. Um
        pacote vazio nao significa erro: pode ser feriado nacional (o calendario
        de dias uteis nao os conhece), pode ser que a edicao do dia ainda nao
        tenha sido publicada, ou o relogio do processo pode estar num fuso
        adiantado em relacao a Brasilia e pedir o pacote de amanha.
        """
        alvo = ultimo_dia_util(dia or date.today())

        encontrados: List[RawContest] = []
        vistos = set()
        tentativas = 0

        while len(encontrados) == 0 and tentativas < MAX_RECUOS:
            for d in dias_uteis_ate(alvo, self.dias):
                for raw in await self._coletar_dia(d):
                    if raw.external_id in vistos:
                        continue
                    vistos.add(raw.external_id)
                    encontrados.append(raw)

            if encontrados:
                break

            tentativas += 1
            anterior = ultimo_dia_util(alvo - timedelta(days=1))
            logger.info(
                "INLABS: pacote de %s vazio (feriado, edicao nao publicada ou fuso "
                "adiantado). Tentando %s.",
                alvo, anterior,
            )
            alvo = anterior

        return encontrados

    async def _coletar_dia(self, dia: date) -> List[RawContest]:
        """Baixa e classifica as secoes de um unico dia util.

        Autentica UMA vez e baixa as secoes em sequencia, com pausa entre elas.
        Tres logins simultaneos da mesma conta fazem o portal responder 502, e
        uma rajada de tentativas provoca bloqueio temporario (medido: ~20s para
        liberar). Sequencial tambem e mais educado com um servidor publico: cada
        secao passa de 100 MB e paralelizar nao reduz o tempo, que e dominado
        pela banda.
        """
        pacotes = []

        async with self._sessao() as client:
            try:
                await self._autenticar(client)
            except Exception as e:
                logger.error("Falha no login do INLABS: %s", e)
                return []

            for i, secao in enumerate(self.secoes):
                if i:
                    await asyncio.sleep(PAUSA_ENTRE_SECOES)
                try:
                    pacotes.append(await self._baixar_secao(client, dia, secao))
                except Exception as e:
                    pacotes.append(e)

        encontrados: List[RawContest] = []
        vistos = set()
        total = 0

        for secao, resultado in zip(self.secoes, pacotes):
            if isinstance(resultado, Exception):
                logger.error("Falha ao baixar %s de %s: %s", secao, dia, resultado)
                continue

            total += len(resultado)
            for materia in resultado:
                if not e_concurso(materia):
                    continue

                raw = materia_para_raw(materia, secao)
                if not raw.external_id or raw.external_id in vistos:
                    continue

                vistos.add(raw.external_id)
                encontrados.append(raw)

        logger.info(
            "INLABS %s: %d materias em %d secoes, %d sobre concurso.",
            dia, total, len(self.secoes), len(encontrados),
        )

        if total == 0:
            logger.warning("INLABS %s: pacote vazio.", dia)

        return encontrados

    async def fetch_full_text(self, raw: RawContest) -> Optional[str]:
        """O texto integral ja vem no XML da listagem, em `resumo`."""
        return raw.resumo or None

    def _sessao(self) -> httpx.AsyncClient:
        """Cria o cliente HTTP que carrega o cookie de sessao do INLABS."""
        if not setting.inlabs_email or not setting.inlabs_password:
            raise CredenciaisAusentes(
                "INLABS_EMAIL e INLABS_PASSWORD nao configurados. "
                "Cadastre-se gratuitamente em https://inlabs.in.gov.br/acessar.php"
            )

        return httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=self.timeout,
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )

    async def _autenticar(self, client: httpx.AsyncClient) -> None:
        """Faz login uma vez e deixa o cookie de sessao no cliente.

        O portal limita logins repetidos: tentativas em sequencia passam a
        responder 502 e o bloqueio dura dezenas de segundos (medido). Por isso o
        backoff aqui e longo, e nao os 1-2s do retry comum -- e por isso o login
        acontece UMA vez por execucao, com a sessao reaproveitada entre secoes.
        """
        ultima: Optional[Exception] = None

        for tentativa, espera in enumerate((0, *BACKOFF_LOGIN), start=1):
            if espera:
                logger.warning(
                    "INLABS recusou o login (tentativa %d/%d). Aguardando %ds: "
                    "o portal bloqueia tentativas em rajada.",
                    tentativa - 1, len(BACKOFF_LOGIN), espera,
                )
                await asyncio.sleep(espera)

            try:
                resposta = await client.post(
                    LOGIN_URL,
                    data={"email": setting.inlabs_email, "password": setting.inlabs_password},
                )
                resposta.raise_for_status()
            except Exception as e:
                ultima = e
                continue

            if client.cookies:
                return

            ultima = RuntimeError("INLABS nao devolveu cookie de sessao: credenciais invalidas?")

        raise ultima

    async def _baixar_secao(self, client: httpx.AsyncClient, dia: date, secao: str) -> List[Dict]:
        """Baixa e descompacta o pacote XML de uma secao do dia.

        Pressupoe sessao ja autenticada: quem chama faz o login uma unica vez.
        """
        nome = f"{dia.isoformat()}-{secao.upper()}.zip"
        resposta = await self._get(client, DOWNLOAD_URL, params={"p": dia.isoformat(), "dl": nome})

        return list(ler_pacote(resposta.content))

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
                        "INLABS %s falhou (tentativa %d/%d): %s. Retentando em %ds",
                        url, tentativa, self.max_retries, e, espera,
                    )
                    await asyncio.sleep(espera)

        raise ultima


def ler_pacote(conteudo: bytes):
    """Percorre os XML de um ZIP do INLABS, devolvendo uma materia por arquivo."""
    with zipfile.ZipFile(io.BytesIO(conteudo)) as pacote:
        for nome in pacote.namelist():
            if not nome.lower().endswith(".xml"):
                continue
            try:
                yield xml_para_materia(pacote.read(nome))
            except ElementTree.ParseError as e:
                logger.error("XML invalido no pacote INLABS (%s): %s", nome, e)


def xml_para_materia(bruto: bytes) -> Dict:
    """Converte um XML de artigo do DOU no dict que o classificador consome.

    Mapeia para as MESMAS chaves usadas pela camada de classificacao, de forma
    que `e_concurso` e `classificar_tipo` funcionem sem saber de onde o dado veio.
    """
    raiz = ElementTree.fromstring(bruto)
    artigo = raiz if raiz.tag == "article" else (raiz.find(".//article") or raiz)

    materia = {destino: artigo.get(origem, "") for destino, origem in ATRIBUTOS.items()}

    identifica = _texto_de(artigo, ".//Identifica")
    titulo = _texto_de(artigo, ".//Titulo")
    subtitulo = _texto_de(artigo, ".//SubTitulo")
    corpo = _texto_de(artigo, ".//Texto")

    materia["title"] = identifica or titulo or subtitulo
    materia["content"] = corpo
    materia["hierarchyStr"] = _texto_de(artigo, ".//hierarchyStr") or artigo.get("artCategory", "")
    materia["urlTitle"] = artigo.get("name", "") or artigo.get("id", "")

    return materia


def _texto_de(artigo, caminho: str) -> str:
    """Texto limpo de um elemento, ou string vazia."""
    import html
    import re

    elemento = artigo.find(caminho)
    if elemento is None:
        return ""

    bruto = "".join(elemento.itertext())
    bruto = re.sub(r"<[^>]+>", " ", html.unescape(bruto))
    return re.sub(r"\s+", " ", bruto).strip()


def verificar_formato(materias: List[Dict]) -> Dict:
    """Confere se o XML que chegou tem os campos que o parser espera.

    Chame na primeira execucao com credenciais reais. O mapeamento em ATRIBUTOS
    foi inferido da documentacao do formato, nao observado -- este relatorio diz
    exatamente o que precisa ser ajustado.
    """
    if not materias:
        return {"ok": False, "motivo": "nenhuma materia lida do pacote"}

    faltando = {
        campo: sum(1 for m in materias if not m.get(campo))
        for campo in CAMPOS_ESPERADOS
    }
    vazios = {campo: n for campo, n in faltando.items() if n == len(materias)}

    return {
        "ok": not vazios,
        "materias": len(materias),
        "campos_sempre_vazios": sorted(vazios),
        "amostra": {c: (materias[0].get(c) or "")[:120] for c in CAMPOS_ESPERADOS},
    }


def ultimo_dia_util(dia: date) -> date:
    """Recua ate o ultimo dia util: o DOU nao publica sabado nem domingo."""
    while dia.weekday() >= 5:
        dia -= timedelta(days=1)
    return dia


def dias_uteis_ate(fim: date, quantidade: int) -> List[date]:
    """Os N ultimos dias uteis terminando em `fim`, do mais antigo ao mais novo."""
    dias = []
    atual = ultimo_dia_util(fim)

    while len(dias) < max(quantidade, 1):
        dias.append(atual)
        atual = ultimo_dia_util(atual - timedelta(days=1))

    return list(reversed(dias))
