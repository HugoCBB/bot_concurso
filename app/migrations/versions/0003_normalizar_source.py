"""Normaliza o nome da fonte antiga para o do adapter e evita duplicata.

O pipeline anterior gravava `source='pciconcursos'`; o SourceAdapter usa `pci`.
Sem esta migracao, o mesmo concurso coletado antes e depois conviveria como duas
linhas com fontes de nomes diferentes.

A colisao de fingerprint tambem e resolvida aqui: a chave nao depende do nome da
fonte, entao duas linhas do mesmo concurso colidem assim que o nome e unificado.

Revision ID: 0003_normalizar_source
Revises: 0002_stop_the_bleeding
Create Date: 2026-09-07
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "0003_normalizar_source"
down_revision: Union[str, None] = "0002_stop_the_bleeding"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

RENOMEACOES = {"pciconcursos": "pci"}


def _mesclar_colisoes(conn) -> int:
    """Funde linhas que passam a colidir pelo fingerprint apos a renomeacao.

    A linha de maior id sobrevive (foi vista por ultimo) e herda os documentos
    das demais. Documento repetido nao e movido, para nao violar a unicidade.
    """
    duplicados = conn.execute(
        sa.text(
            """
            SELECT fingerprint, array_agg(id ORDER BY id) AS ids
              FROM contests
             GROUP BY fingerprint
            HAVING count(*) > 1
            """
        )
    ).fetchall()

    mesclados = 0
    for linha in duplicados:
        ids = list(linha.ids)
        sobrevivente = max(ids)
        perdedores = [i for i in ids if i != sobrevivente]

        conn.execute(
            sa.text(
                """
                UPDATE editais
                   SET contest_id = :sobrevivente
                 WHERE id IN (
                     SELECT DISTINCT ON (p.s3_url) p.id
                       FROM editais p
                      WHERE p.contest_id IN :perdedores
                        AND NOT EXISTS (
                            SELECT 1 FROM editais s
                             WHERE s.contest_id = :sobrevivente
                               AND s.s3_url = p.s3_url
                        )
                      ORDER BY p.s3_url, p.id
                 )
                """
            ).bindparams(sa.bindparam("perdedores", expanding=True)),
            {"sobrevivente": sobrevivente, "perdedores": perdedores},
        )
        conn.execute(
            sa.text("DELETE FROM contests WHERE id IN :perdedores").bindparams(
                sa.bindparam("perdedores", expanding=True)
            ),
            {"perdedores": perdedores},
        )
        mesclados += len(perdedores)

    return mesclados


def upgrade() -> None:
    """Renomeia as fontes e funde as duplicatas resultantes."""
    conn = op.get_bind()

    renomeados = 0
    for antigo, novo in RENOMEACOES.items():
        resultado = conn.execute(
            sa.text("UPDATE contests SET source = :novo WHERE source = :antigo"),
            {"novo": novo, "antigo": antigo},
        )
        renomeados += resultado.rowcount or 0

    mesclados = _mesclar_colisoes(conn)

    if renomeados or mesclados:
        print(f"[0003] {renomeados} linhas renomeadas, {mesclados} duplicatas mescladas.")


def downgrade() -> None:
    """Restaura o nome antigo da fonte. As linhas mescladas nao voltam."""
    conn = op.get_bind()
    for antigo, novo in RENOMEACOES.items():
        conn.execute(
            sa.text("UPDATE contests SET source = :antigo WHERE source = :novo"),
            {"antigo": antigo, "novo": novo},
        )
