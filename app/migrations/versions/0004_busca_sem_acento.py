"""Habilita busca insensivel a acento.

O usuario digita "policia" e a base guarda "Polícia"; digita "nivel medio" e o
edital diz "nível médio". Sem normalizar os dois lados, a busca simplesmente
nao casa -- foi o que aconteceu na primeira execucao da interface.

Revision ID: 0004_busca_sem_acento
Revises: 0003_normalizar_source
Create Date: 2026-09-07
"""
from typing import Sequence, Union

from alembic import op


revision: str = "0004_busca_sem_acento"
down_revision: Union[str, None] = "0003_normalizar_source"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Instala unaccent e pg_trgm.

    `unaccent` remove os acentos na comparacao. `pg_trgm` da o indice GIN que
    torna o ILIKE com curinga a esquerda viavel quando a base crescer.
    """
    op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_contests_orgao_trgm "
        "ON contests USING GIN (orgao gin_trgm_ops)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_contests_cargo_trgm "
        "ON contests USING GIN (cargo gin_trgm_ops)"
    )


def downgrade() -> None:
    """Remove os indices. As extensoes ficam: outras coisas podem depender delas."""
    op.execute("DROP INDEX IF EXISTS ix_contests_cargo_trgm")
    op.execute("DROP INDEX IF EXISTS ix_contests_orgao_trgm")
