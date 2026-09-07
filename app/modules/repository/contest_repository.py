"""Acesso a dados de concursos. Nenhuma operacao aqui apaga historico."""

import logging
from datetime import date
from typing import List, Dict, Optional

from sqlalchemy import String, cast, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from infra.db import async_session
from modules.models.contest import Contest, Edital

logger = logging.getLogger(__name__)

_CONTEST_FIELDS = (
    "orgao",
    "uf",
    "info",
    "cargo",
    "nivel",
    "data_limite",
    "inscricao_inicio",
    "inscricao_fim",
    "link",
    "source",
)


def situacao_de(data_limite: str, inscricao_fim: Optional[date], hoje: Optional[date] = None) -> str:
    """Deriva o ciclo de vida do concurso a partir do prazo.

    Prazo desconhecido nunca vira 'encerrado': vira 'a_definir'. Tratar
    indeterminado como vencido era o caminho pelo qual concursos validos
    eram descartados.
    """
    hoje = hoje or date.today()

    if "suspenso" in (data_limite or "").lower():
        return "suspenso"
    if inscricao_fim is None:
        return "a_definir"
    if inscricao_fim < hoje:
        return "encerrado"
    return "aberto"


async def _upsert_editais(session: AsyncSession, contest_id: int, urls: List[str]) -> int:
    """Insere documentos novos e apenas renova last_seen_at nos ja conhecidos.

    Substitui a reatribuicao `contest.editais = [...]`, que com delete-orphan
    apagava e recriava todas as linhas a cada rodada, e zerava os documentos
    do concurso sempre que a coleta devolvia lista vazia por erro.
    """
    urls = [u for u in dict.fromkeys(urls) if u]
    if not urls:
        return 0

    stmt = (
        pg_insert(Edital)
        .values([{"contest_id": contest_id, "s3_url": url} for url in urls])
        .on_conflict_do_update(
            constraint="uq_editais_contest_s3url",
            set_={"last_seen_at": func.now()},
        )
    )
    await session.execute(stmt)
    return len(urls)


async def _apply_contest(session: AsyncSession, data: Dict) -> bool:
    """Insere ou atualiza um concurso pelo fingerprint. Devolve False se nao tem chave."""
    fp = data.get("fingerprint")
    if not fp:
        logger.warning("Concurso sem fingerprint, ignorado: %s", data.get("orgao"))
        return False

    result = await session.execute(select(Contest).where(Contest.fingerprint == fp))
    contest = result.scalar_one_or_none()

    if contest is None:
        contest = Contest(fingerprint=fp)
        session.add(contest)

    for field in _CONTEST_FIELDS:
        if field in data and data[field] is not None:
            setattr(contest, field, data[field])

    contest.situacao = situacao_de(contest.data_limite, contest.inscricao_fim)
    if contest.situacao != "encerrado":
        contest.archived_at = None

    await session.flush()
    await _upsert_editais(session, contest.id, data.get("edital_urls", []))
    return True


async def upsert_contest(data: Dict) -> bool:
    """Persiste um concurso imediatamente (salvamento incremental)."""
    async with async_session() as session:
        aplicado = await _apply_contest(session, data)
        if aplicado:
            await session.commit()
            logger.debug("Concurso salvo: %s", data.get("orgao"))
    return aplicado


async def archive_expired(hoje: Optional[date] = None) -> int:
    """Marca como encerrado todo concurso com prazo vencido. Nada e apagado.

    Substitui o antigo cleanup_expired, que deletava as linhas do Postgres e os
    PDFs do S3 -- destruindo o acervo historico, que e justamente o corpus do
    RAG e o unico ativo que um concorrente nao compra retroativamente.
    """
    hoje = hoje or date.today()

    async with async_session() as session:
        result = await session.execute(
            update(Contest)
            .where(
                Contest.inscricao_fim.is_not(None),
                Contest.inscricao_fim < hoje,
                Contest.archived_at.is_(None),
            )
            .values(situacao="encerrado", archived_at=func.now())
        )
        await session.commit()

    arquivados = result.rowcount or 0
    if arquivados:
        logger.info("Arquivados %d concursos com prazo vencido (nada foi deletado).", arquivados)
    return arquivados


async def get_all_contests(incluir_arquivados: bool = False) -> List[Dict]:
    """Lista concursos ordenados por prazo real.

    A ordenacao usa `inscricao_fim` (DATE). Antes era `ORDER BY data_limite`
    sobre VARCHAR, ordenacao lexicografica que colocava "02/01" antes de
    "15/12" na tela do usuario.
    """
    stmt = select(Contest).order_by(
        Contest.inscricao_fim.asc().nullslast(),
        Contest.id.asc(),
    )
    if not incluir_arquivados:
        stmt = stmt.where(Contest.archived_at.is_(None))

    async with async_session() as session:
        result = await session.execute(stmt)
        contests = result.scalars().all()

        return [
            {
                "id": c.id,
                "fingerprint": c.fingerprint,
                "source": c.source,
                "orgao": c.orgao,
                "uf": c.uf,
                "info": c.info,
                "cargo": c.cargo,
                "nivel": c.nivel,
                "data_limite": c.data_limite,
                "inscricao_inicio": c.inscricao_inicio.isoformat() if c.inscricao_inicio else None,
                "inscricao_fim": c.inscricao_fim.isoformat() if c.inscricao_fim else None,
                "situacao": c.situacao,
                "link": c.link,
                "edital_urls": [e.s3_url for e in c.editais],
            }
            for c in contests
        ]


async def buscar_contests(
    uf: Optional[str] = None,
    situacao: Optional[str] = None,
    source: Optional[str] = None,
    nivel: Optional[str] = None,
    q: Optional[str] = None,
    incluir_arquivados: bool = False,
    page: int = 1,
    size: int = 20,
) -> Dict:
    """Lista concursos com filtro e paginacao NO BANCO.

    Antes a API lia a lista inteira do Redis e fatiava em memoria com
    fastapi_pagination.paginate(): pedir a pagina 1 transferia e desserializava
    todos os concursos a cada requisicao, e nao havia como filtrar.

    A busca textual passa os dois lados por `unaccent`: sem isso, procurar
    "policia" nao encontra "Polícia" e o usuario conclui que a base esta vazia.
    """
    filtros = []

    if not incluir_arquivados:
        filtros.append(Contest.archived_at.is_(None))
    if uf:
        filtros.append(Contest.uf == uf.upper())
    if situacao:
        filtros.append(Contest.situacao == situacao)
    if source:
        filtros.append(Contest.source == source)
    if nivel:
        filtros.append(Contest.nivel.ilike(f"%{nivel}%"))
    if q:
        termo = func.unaccent(f"%{q}%")
        filtros.append(
            or_(
                func.unaccent(Contest.orgao).ilike(termo),
                func.unaccent(Contest.cargo).ilike(termo),
                func.unaccent(Contest.info).ilike(termo),
            )
        )

    page = max(page, 1)
    size = min(max(size, 1), 100)

    async with async_session() as session:
        total = await session.scalar(
            select(func.count()).select_from(Contest).where(*filtros)
        ) or 0

        resultado = await session.execute(
            select(Contest)
            .where(*filtros)
            .order_by(Contest.inscricao_fim.asc().nullslast(), Contest.id.asc())
            .offset((page - 1) * size)
            .limit(size)
        )
        items = resultado.scalars().all()

    return {
        "items": items,
        "total": total,
        "page": page,
        "size": size,
        "pages": (total + size - 1) // size if size else 0,
    }


async def get_contest(contest_id: int) -> Optional[Contest]:
    """Busca um concurso pelo id, com seus documentos."""
    async with async_session() as session:
        return await session.get(Contest, contest_id)


async def filtros_disponiveis() -> Dict:
    """Valores presentes no banco, para o frontend nao oferecer filtro vazio."""
    async with async_session() as session:
        async def distintos(coluna):
            resultado = await session.execute(
                select(coluna)
                .where(Contest.archived_at.is_(None), coluna.is_not(None), coluna != "")
                .distinct()
                .order_by(coluna)
            )
            return [v for v in resultado.scalars().all() if v]

        return {
            "ufs": await distintos(Contest.uf),
            "situacoes": await distintos(Contest.situacao),
            "fontes": await distintos(Contest.source),
            "niveis": await distintos(Contest.nivel),
        }


async def resumo() -> Dict:
    """Contagens gerais para a tela inicial."""
    async with async_session() as session:
        total = await session.scalar(select(func.count()).select_from(Contest)) or 0
        abertos = await session.scalar(
            select(func.count()).select_from(Contest).where(
                Contest.archived_at.is_(None), Contest.situacao == "aberto"
            )
        ) or 0

        por_situacao = (await session.execute(
            select(Contest.situacao, func.count())
            .group_by(Contest.situacao)
            .order_by(func.count().desc())
        )).all()

        por_fonte = (await session.execute(
            select(Contest.source, func.count())
            .group_by(Contest.source)
            .order_by(func.count().desc())
        )).all()

        atualizado = await session.scalar(select(func.max(Contest.updated_at)))

    return {
        "total": total,
        "abertos": abertos,
        "por_situacao": [{"situacao": s, "total": n} for s, n in por_situacao],
        "por_fonte": [{"situacao": f, "total": n} for f, n in por_fonte],
        "atualizado_em": atualizado,
    }
