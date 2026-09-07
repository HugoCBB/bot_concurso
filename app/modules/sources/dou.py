"""Classificacao de atos do Diario Oficial da Uniao.

Esta camada e independente de transporte: recebe o dict de uma materia e decide
se ela trata de concurso e de que tipo de ato se trata. Serve tanto ao XML do
INLABS quanto a qualquer outra forma de obter as materias.

POR QUE O TRANSPORTE NAO ESTA AQUI

O endpoint `in.gov.br/leiturajornal` devolve o dia inteiro em JSON e seria o
caminho mais simples, mas foi descartado apos verificacao em 06/09/2026:

  - `https://www.in.gov.br/robots.txt` e `User-agent: * / Disallow: /`,
    ou seja, o site proibe rastreamento automatizado por completo;
  - o WAF derruba a conexao para qualquer User-Agent que se identifique como
    robo, inclusive a string exata do Googlebot. So responde a User-Agent de
    navegador.

Usa-lo exigiria ignorar um `Disallow` explicito e se passar por navegador --
exatamente o que este projeto decidiu nao fazer com o Turnstile do PCI. O canal
sancionado para acesso automatizado ao DOU e o INLABS (modules/sources/
dou_inlabs.py), que declara existir para "facilitar e fomentar o processamento
dos dados publicados".

A classificacao abaixo foi calibrada contra 14.006 materias reais de 6 dias.
"""

import logging
import re
import unicodedata
from datetime import date, datetime
from typing import Dict, Optional

from modules.sources.base import (
    TIPO_ABERTURA,
    TIPO_CONVOCACAO,
    TIPO_RESULTADO,
    TIPO_RETIFICACAO,
    RawContest,
    classificar_evento,
)

logger = logging.getLogger(__name__)

SOURCE_NAME = "dou"
PERMALINK = "https://www.in.gov.br/web/dou/-/{slug}"

SECOES = ("do1", "do2", "do3")

ARTTYPES_NAO_CONCURSO = frozenset(
    {
        "edital de citacao",
        "edital de intimacao",
        "edital de notificacao",
        "edital de leilao",
        "edital de credenciamento",
        "edital de chamamento publico",
    }
)

ARTTYPES_CONCURSO = frozenset(
    {
        "edital de concurso publico",
        "edital de processo seletivo",
        "resultado de concurso publico",
    }
)

_TERMO_FORTE_RE = re.compile(r"concurso\s+p[uú]blico", re.I)
_TERMO_FRACO_RE = re.compile(r"processo\s+seletivo", re.I)
_CONTEXTO_VAGA_RE = re.compile(r"\b(cargo|vaga|candidat|inscri|provimento|classificaç)", re.I)


def normalizar(valor: Optional[str]) -> str:
    """Minusculas e sem acento, para comparar com os conjuntos de classificacao."""
    if not valor:
        return ""
    sem_acento = unicodedata.normalize("NFKD", valor).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def e_concurso(materia: Dict) -> bool:
    """Decide se a materia trata de concurso ou processo seletivo.

    Combina dois sinais porque nenhum basta sozinho, o que foi medido em 14.006
    materias de 6 dias: o artType oficial 'Edital de Concurso Publico' apareceu
    apenas 7 vezes, enquanto o casamento textual pegou outras 75 que ele perdia.
    Confiar so na taxonomia perderia cerca de 90% dos concursos.

    A lista de exclusao vem primeiro porque 'Edital de Notificacao' e
    'Edital de Intimacao' estao entre os artTypes mais frequentes do DOU (388 em
    6 dias) e nada tem a ver com concurso.
    """
    arttype = normalizar(materia.get("artType"))

    if arttype in ARTTYPES_NAO_CONCURSO:
        return False

    if arttype in ARTTYPES_CONCURSO:
        return True

    texto = f"{materia.get('title') or ''} {materia.get('content') or ''}"

    if _TERMO_FORTE_RE.search(texto):
        return True

    if _TERMO_FRACO_RE.search(texto) and _CONTEXTO_VAGA_RE.search(texto):
        return True

    return False


def classificar_tipo(materia: Dict) -> str:
    """Classifica o ato: abertura, retificacao, convocacao, resultado ou outro.

    A taxonomia oficial do DOU decide quando e explicita. Quando nao e -- e na
    maioria das vezes nao e, porque artType generico como 'Edital', 'Portaria' e
    'Ato' domina -- cai no classificador por texto, comum as duas fontes.

    O default NAO pode ser abertura. As Secoes 1 e 2 sao atos normativos e de
    pessoal: portarias de nomeacao que citam o concurso de origem. Tratar tudo
    como abertura enchia o catalogo de concurso que nao existe.
    """
    arttype = normalizar(materia.get("artType"))

    if "retificacao" in arttype:
        return TIPO_RETIFICACAO
    if "convocacao" in arttype:
        return TIPO_CONVOCACAO
    if "resultado" in arttype or "homologacao" in arttype:
        return TIPO_RESULTADO
    if arttype == "edital de concurso publico":
        return TIPO_ABERTURA

    return classificar_evento(f"{materia.get('title') or ''} {materia.get('content') or ''}")


def orgao_de(hierarquia: str) -> str:
    """Devolve o orgao mais especifico da hierarquia do DOU.

    'Ministerio da Justica e Seguranca Publica/Policia Federal' vira
    'Policia Federal', que e o nome pelo qual o candidato procura.
    """
    if not hierarquia:
        return ""
    return hierarquia.split("/")[-1].strip()


def parse_pub_date(valor: Optional[str]) -> Optional[date]:
    """Converte a data de publicacao (dd/mm/aaaa) do DOU."""
    if not valor:
        return None
    try:
        return datetime.strptime(valor.strip(), "%d/%m/%Y").date()
    except ValueError:
        logger.debug("Data de publicacao invalida no DOU: %r", valor)
        return None


def materia_para_raw(materia: Dict, secao: str = "") -> RawContest:
    """Mapeia uma materia do DOU para o modelo comum de fonte.

    Cargo, nivel e prazo ficam vazios de proposito: a materia do DOU nao os
    traz de forma estruturada, e deduzi-los por heuristica produziria dado
    errado com aparencia de dado bom. A extracao com ancora de pagina e
    trabalho da Fase 3.
    """
    slug = materia.get("urlTitle", "")
    hierarquia = materia.get("hierarchyStr", "")

    return RawContest(
        source=SOURCE_NAME,
        external_id=slug or materia.get("id", ""),
        orgao=orgao_de(hierarquia) or materia.get("pubName", "DOU"),
        titulo=(materia.get("title") or "").strip(),
        link=PERMALINK.format(slug=slug) if slug else "",
        publicado_em=parse_pub_date(materia.get("pubDate")),
        tipo=classificar_tipo(materia),
        resumo=(materia.get("content") or "").strip(),
        hierarquia=hierarquia,
        payload={
            "secao": secao,
            "artType": materia.get("artType"),
            "numberPage": materia.get("numberPage"),
            "editionNumber": materia.get("editionNumber"),
            "pubName": materia.get("pubName"),
        },
    )
