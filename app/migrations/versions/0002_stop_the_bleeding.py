"""Fase 0: soft delete, datas tipadas, identidade estavel e serie de execucoes.

Revision ID: 0002_stop_the_bleeding
Revises: 0001_initial
Create Date: 2026-09-06
"""
from typing import Sequence, Union, Optional, Tuple
import hashlib
import re
import unicodedata
from datetime import date, datetime

from alembic import op
import sqlalchemy as sa


revision: str = "0002_stop_the_bleeding"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


SITUACOES = ("aberto", "encerrado", "suspenso", "cancelado", "a_definir")
TIPOS_DOCUMENTO = ("abertura", "retificacao", "anexo", "convocacao", "resultado", "outro")

GRACE_DIAS = 60
DATE_PATTERN = r"\d{2}/\d{2}(?:/\d{4})?"
_INTERVALO_RE = re.compile(rf"({DATE_PATTERN})\s+a\s+({DATE_PATTERN})")
_DATA_RE = re.compile(DATE_PATTERN)
_UF_PREFIX_RE = re.compile(r"^([A-Z]{2}) - ")


def _normalize_text(value: str) -> str:
    """Copia congelada de transform.normalize_text.

    Migracao precisa produzir sempre o mesmo resultado, mesmo que o codigo da
    aplicacao evolua depois. Por isso e copia, nao import.
    """
    if not value:
        return ""
    sem_acento = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", sem_acento).strip().lower()


def _canonical_link(link: str) -> str:
    """Copia congelada de transform.canonical_link."""
    if not link:
        return ""
    link = link.strip().lower()
    link = re.sub(r"^https?://", "", link)
    link = re.sub(r"^www\.", "", link)
    link = link.split("#", 1)[0].split("?", 1)[0]
    return link.rstrip("/")


def _fingerprint(orgao: str, link: str) -> str:
    """Copia congelada de transform.make_fingerprint, sem o prazo na chave."""
    raw = f"{_normalize_text(orgao)}|{_canonical_link(link)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _tem_ano(fragmento: str) -> bool:
    """True quando o fragmento traz o ano explicito."""
    return len(fragmento.strip()) > 5


def _com_ano(d: date, ano: int) -> Optional[date]:
    """Reposiciona a data no ano informado, tolerando 29/02."""
    try:
        return d.replace(year=ano)
    except ValueError:
        return None


def _parse_single(fragmento: str, hoje: date) -> Optional[date]:
    """Copia congelada de transform._parse_single."""
    fragmento = fragmento.strip()
    if _tem_ano(fragmento):
        try:
            return datetime.strptime(fragmento, "%d/%m/%Y").date()
        except ValueError:
            return None
    try:
        candidata = datetime.strptime(f"{fragmento}/{hoje.year}", "%d/%m/%Y").date()
    except ValueError:
        return None
    if (hoje - candidata).days > GRACE_DIAS:
        return _com_ano(candidata, hoje.year + 1)
    return candidata


def _parse_date_range(raw: str, hoje: date) -> Tuple[Optional[date], Optional[date]]:
    """Copia congelada de transform.parse_date_range."""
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


def _alterar_schema() -> None:
    """Adiciona ciclo de vida em contests e torna editais cumulativo."""
    op.add_column("contests", sa.Column("uf", sa.String(length=2), nullable=False, server_default=""))
    op.add_column("contests", sa.Column("inscricao_inicio", sa.Date(), nullable=True))
    op.add_column("contests", sa.Column("inscricao_fim", sa.Date(), nullable=True))
    op.add_column(
        "contests",
        sa.Column("situacao", sa.String(length=20), nullable=False, server_default="aberto"),
    )
    op.add_column("contests", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint("ck_contests_situacao", "contests", sa.column("situacao").in_(SITUACOES))

    op.add_column("editais", sa.Column("origem_url", sa.String(length=1024), nullable=True))
    op.add_column("editais", sa.Column("sha256", sa.String(length=64), nullable=True))
    op.add_column(
        "editais", sa.Column("tipo", sa.String(length=20), nullable=False, server_default="outro")
    )
    op.add_column(
        "editais",
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.add_column(
        "editais",
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_check_constraint("ck_editais_tipo", "editais", sa.column("tipo").in_(TIPOS_DOCUMENTO))
    op.create_index("ix_editais_sha256", "editais", ["sha256"])


def _preparar_unicidade_editais(conn) -> None:
    """Remove duplicatas herdadas do ciclo de delete/recreate e cria a constraint.

    O upsert de documento passa a depender de UNIQUE(contest_id, s3_url).
    """
    conn.execute(
        sa.text(
            """
            DELETE FROM editais e
            USING editais menor
            WHERE e.contest_id = menor.contest_id
              AND e.s3_url = menor.s3_url
              AND e.id > menor.id
            """
        )
    )
    op.create_unique_constraint("uq_editais_contest_s3url", "editais", ["contest_id", "s3_url"])


def _situacao(data_limite: str, fim: Optional[date], hoje: date) -> str:
    """Copia congelada de contest_repository.situacao_de."""
    if "suspenso" in (data_limite or "").lower():
        return "suspenso"
    if fim is None:
        return "a_definir"
    if fim < hoje:
        return "encerrado"
    return "aberto"


def _backfill(conn, hoje: date) -> dict:
    """Preenche uf, datas tipadas e situacao, e devolve o fingerprint novo por id."""
    linhas = conn.execute(
        sa.text("SELECT id, orgao, info, link, data_limite FROM contests ORDER BY id")
    ).fetchall()

    novo_fp: dict = {}
    for row in linhas:
        uf_match = _UF_PREFIX_RE.match(row.info or "")
        uf = uf_match.group(1) if uf_match else ""
        inicio, fim = _parse_date_range(row.data_limite or "", hoje)
        situacao = _situacao(row.data_limite or "", fim, hoje)
        novo_fp[row.id] = _fingerprint(row.orgao or "", row.link or "")

        conn.execute(
            sa.text(
                """
                UPDATE contests
                   SET uf = :uf,
                       inscricao_inicio = CAST(:inicio AS date),
                       inscricao_fim = CAST(:fim AS date),
                       situacao = :situacao,
                       archived_at = CASE WHEN :arquivar THEN now() ELSE NULL END
                 WHERE id = :id
                """
            ),
            {
                "uf": uf,
                "inicio": inicio,
                "fim": fim,
                "situacao": situacao,
                "arquivar": situacao == "encerrado",
                "id": row.id,
            },
        )
    return novo_fp


def _mesclar_duplicatas(conn, novo_fp: dict) -> int:
    """Funde as linhas que a chave antiga duplicou e aplica o fingerprint novo.

    A chave antiga incluia o prazo, entao o mesmo concurso prorrogado virou N
    linhas. Com a chave estavel elas colidem: a mais recente sobrevive e herda
    os documentos das demais.

    O DISTINCT ON e necessario porque dois perdedores podem apontar para o mesmo
    s3_url: sem ele, ambos seriam movidos e violariam a unicidade entre si.
    """
    por_fp: dict = {}
    for contest_id, fp in novo_fp.items():
        por_fp.setdefault(fp, []).append(contest_id)

    mesclados = 0
    for fp, ids in por_fp.items():
        sobrevivente = max(ids)
        perdedores = [i for i in ids if i != sobrevivente]

        if perdedores:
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

        conn.execute(
            sa.text("UPDATE contests SET fingerprint = :fp WHERE id = :id"),
            {"fp": fp, "id": sobrevivente},
        )

    return mesclados


def _criar_indices_leitura() -> None:
    """Indices que substituem a paginacao em memoria e a ordenacao lexicografica."""
    op.create_index("ix_contests_uf", "contests", ["uf"])
    op.create_index("ix_contests_situacao", "contests", ["situacao"])
    op.create_index("ix_contests_inscricao_fim", "contests", ["inscricao_fim"])
    op.create_index(
        "ix_contests_ativos",
        "contests",
        ["inscricao_fim", "id"],
        postgresql_where=sa.text("archived_at IS NULL"),
    )


def _criar_scrape_runs() -> None:
    """Serie historica de volume por execucao.

    Existe por causa do modo de falha dominante deste sistema, que nao e excecao:
    e sucesso vazio. O site muda de layout, o job termina OK e grava zero.
    """
    op.create_table(
        "scrape_runs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source", sa.String(length=50), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("listados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("salvos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("documentos", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("erros", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("arquivados", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("ok", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("observacao", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_scrape_runs_source", "scrape_runs", ["source"])
    op.create_index("ix_scrape_runs_started_at", "scrape_runs", ["started_at"])


def upgrade() -> None:
    """Aplica o schema, faz o backfill e funde as duplicatas de prorrogacao."""
    conn = op.get_bind()
    hoje = date.today()

    _alterar_schema()
    _preparar_unicidade_editais(conn)
    novo_fp = _backfill(conn, hoje)
    mesclados = _mesclar_duplicatas(conn, novo_fp)
    _criar_indices_leitura()
    _criar_scrape_runs()

    if mesclados:
        print(f"[0002] {mesclados} duplicatas de prorrogacao mescladas.")


def downgrade() -> None:
    """Reverte o schema. O fingerprint antigo e as linhas mescladas nao voltam."""
    op.drop_index("ix_scrape_runs_started_at", table_name="scrape_runs")
    op.drop_index("ix_scrape_runs_source", table_name="scrape_runs")
    op.drop_table("scrape_runs")

    op.drop_index("ix_contests_ativos", table_name="contests")
    op.drop_index("ix_contests_inscricao_fim", table_name="contests")
    op.drop_index("ix_contests_situacao", table_name="contests")
    op.drop_index("ix_contests_uf", table_name="contests")

    op.drop_constraint("uq_editais_contest_s3url", "editais", type_="unique")
    op.drop_index("ix_editais_sha256", table_name="editais")
    op.drop_constraint("ck_editais_tipo", "editais", type_="check")
    op.drop_column("editais", "last_seen_at")
    op.drop_column("editais", "first_seen_at")
    op.drop_column("editais", "tipo")
    op.drop_column("editais", "sha256")
    op.drop_column("editais", "origem_url")

    op.drop_constraint("ck_contests_situacao", "contests", type_="check")
    op.drop_column("contests", "archived_at")
    op.drop_column("contests", "situacao")
    op.drop_column("contests", "inscricao_fim")
    op.drop_column("contests", "inscricao_inicio")
    op.drop_column("contests", "uf")
