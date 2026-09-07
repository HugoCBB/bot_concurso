"""Normalizacao dos dados brutos de um portal para o modelo canonico."""

from typing import List, Dict, Optional, Tuple
import hashlib
import logging
import re
import unicodedata
from datetime import date, datetime

logger = logging.getLogger(__name__)

GRACE_DIAS = 60

DATE_PATTERN = r"\d{2}/\d{2}(?:/\d{4})?"
_INTERVALO_RE = re.compile(rf"({DATE_PATTERN})\s+a\s+({DATE_PATTERN})")
_DATA_RE = re.compile(DATE_PATTERN)


def clean_contest(contest: List[str]) -> List[Dict]:
    """Converte os cards brutos do portal em dicts canonicos.

    Concurso vencido NAO e descartado aqui: quem decide o ciclo de vida e o
    repositorio, arquivando (soft delete). Descartar na coleta era o que fazia
    o historico nunca comecar a existir.
    """
    clean_data = []
    descartados = 0

    for item in contest:
        parts = [p.strip() for p in item.split("\n") if p.strip()]

        if len(parts) < 4:
            descartados += 1
            continue

        middle_parts = parts[1:-1]

        if middle_parts and len(middle_parts[0]) == 2 and middle_parts[0].isalpha() and middle_parts[0].isupper():
            uf = middle_parts[0]
            middle_parts = middle_parts[1:]
        else:
            uf = ""

        info = middle_parts[0] if middle_parts else ""
        if uf:
            info = f"{uf} - {info}"

        cargo = middle_parts[1] if len(middle_parts) > 1 else ""
        nivel = middle_parts[2] if len(middle_parts) > 2 else ""

        orgao = parts[0]
        link = parts[-1]

        data_limite_str = get_clean_data(parts)
        inscricao_inicio, inscricao_fim = parse_date_range(data_limite_str)

        clean_data.append(
            {
                "fingerprint": make_fingerprint(orgao, link),
                "orgao": orgao,
                "uf": uf,
                "info": info,
                "cargo": cargo,
                "nivel": nivel,
                "data_limite": data_limite_str,
                "inscricao_inicio": inscricao_inicio,
                "inscricao_fim": inscricao_fim,
                "link": link,
            }
        )

    if descartados:
        logger.info("clean_contest: %d cards ignorados por terem menos de 4 campos.", descartados)

    return dedupe(clean_data)


def normalize_text(value: str) -> str:
    """Minusculas, sem acento e com espacos colapsados -- base estavel para hash."""
    if not value:
        return ""
    sem_acento = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def canonical_link(link: str) -> str:
    """Remove variacoes que nao mudam o recurso apontado (esquema, querystring, barra final)."""
    if not link:
        return ""
    link = link.strip().lower()
    link = re.sub(r"^https?://", "", link)
    link = re.sub(r"^www\.", "", link)
    link = link.split("#", 1)[0].split("?", 1)[0]
    return link.rstrip("/")


def make_fingerprint(orgao: str, link: str) -> str:
    """Identidade estavel de um concurso.

    Deliberadamente NAO inclui o prazo. Antes incluia, e por isso toda prorrogacao
    de inscricao -- o evento mais comum no dominio -- gerava um hash novo e inseria
    uma duplicata em vez de atualizar a linha existente.
    """
    raw = f"{normalize_text(orgao)}|{canonical_link(link)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def dedupe(contests: List[Dict]) -> List[Dict]:
    """Remove repetidos pelo fingerprint, preservando a ordem de chegada."""
    seen = set()
    unique = []
    for c in contests:
        fp = c["fingerprint"]
        if fp in seen:
            continue
        seen.add(fp)
        unique.append(c)
    return unique


def get_clean_data(clean_parts: List[str]) -> str:
    """Extrai o texto do prazo do card, preservado como veio (para auditoria)."""
    raw_date = " ".join(clean_parts[1:-1]).lower()

    if "suspenso" in raw_date:
        return "Suspenso"

    intervalo = _INTERVALO_RE.search(raw_date)
    if intervalo:
        return intervalo.group(0)

    encontradas = _DATA_RE.findall(raw_date)
    if encontradas:
        return encontradas[-1]

    return "A definir"


def parse_date_range(raw: str, hoje: Optional[date] = None) -> Tuple[Optional[date], Optional[date]]:
    """Converte o texto do prazo em (inicio, fim) tipados.

    Devolve None quando a data nao e determinavel ("Suspenso", "A definir", lixo).
    None significa "sem prazo conhecido" -- nunca "vencido".

    Resolve a virada de ano, que antes causava perda silenciosa de dados: um prazo
    "05/01" lido em dezembro virava 05/01 do ano CORRENTE (uma data no passado), o
    concurso era descartado na coleta e apagado do banco e do S3.
    """
    hoje = hoje or date.today()

    if not raw:
        return None, None

    intervalo = _INTERVALO_RE.search(raw)
    if intervalo:
        inicio = _parse_single(intervalo.group(1), hoje)
        fim = _parse_single(intervalo.group(2), hoje)
        if inicio and fim and fim < inicio and not _tem_ano(intervalo.group(2)):
            fim = _com_ano(fim, fim.year + 1)
        return inicio, fim

    encontradas = _DATA_RE.findall(raw)
    if encontradas:
        return None, _parse_single(encontradas[-1], hoje)

    return None, None


def _tem_ano(fragmento: str) -> bool:
    """True quando o fragmento traz o ano explicito (dd/mm/aaaa)."""
    return len(fragmento.strip()) > 5


def _com_ano(d: date, ano: int) -> Optional[date]:
    """Reposiciona a data no ano informado, tolerando 29/02 em ano nao bissexto."""
    try:
        return d.replace(year=ano)
    except ValueError:
        return None


def _parse_single(fragmento: str, hoje: date) -> Optional[date]:
    """Converte um unico dd/mm ou dd/mm/aaaa, inferindo o ano quando ausente.

    Sem ano explicito, uma data que resolva para mais de GRACE_DIAS no passado
    e assumida como do ano seguinte.
    """
    fragmento = fragmento.strip()

    if _tem_ano(fragmento):
        try:
            return datetime.strptime(fragmento, "%d/%m/%Y").date()
        except ValueError:
            logger.debug("Data invalida ignorada: %r", fragmento)
            return None

    try:
        candidata = datetime.strptime(f"{fragmento}/{hoje.year}", "%d/%m/%Y").date()
    except ValueError:
        logger.debug("Data invalida ignorada: %r", fragmento)
        return None

    if (hoje - candidata).days > GRACE_DIAS:
        return _com_ano(candidata, hoje.year + 1)

    return candidata


def sort_key(inscricao_fim: Optional[date]) -> date:
    """Chave de ordenacao: sem prazo conhecido vai para o fim da lista, nunca some."""
    return inscricao_fim or date.max
