from datetime import date, datetime
from typing import Optional

from sqlalchemy import String, ForeignKey, DateTime, Date, Integer, Boolean, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from infra.db import Base

# Ciclo de vida de um concurso. Nada e deletado: vencido vira 'encerrado'.
SITUACOES = ("aberto", "encerrado", "suspenso", "cancelado", "a_definir")

TIPOS_DOCUMENTO = ("abertura", "retificacao", "anexo", "convocacao", "resultado", "outro")


class Contest(Base):
    __tablename__ = "contests"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    fingerprint: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(50), default="pciconcursos", index=True)

    orgao: Mapped[str] = mapped_column(String(255))
    uf: Mapped[str] = mapped_column(String(2), default="", index=True)
    info: Mapped[str] = mapped_column(String(255), default="")
    cargo: Mapped[str] = mapped_column(String(255), default="")
    nivel: Mapped[str] = mapped_column(String(100), default="")

    data_limite: Mapped[str] = mapped_column(String(50), default="")
    
    inscricao_inicio: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    inscricao_fim: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)

    link: Mapped[str] = mapped_column(String(1024))

    situacao: Mapped[str] = mapped_column(String(20), default="aberto", index=True)
    archived_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    editais: Mapped[list["Edital"]] = relationship(
        back_populates="contest",
        
        cascade="save-update, merge",
        lazy="selectin",
    )


class Edital(Base):
    __tablename__ = "editais"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    contest_id: Mapped[int] = mapped_column(ForeignKey("contests.id", ondelete="CASCADE"), index=True)
    s3_url: Mapped[str] = mapped_column(String(1024))

    origem_url: Mapped[Optional[str]] = mapped_column(String(1024), nullable=True)
    sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    tipo: Mapped[str] = mapped_column(String(20), default="outro")

    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    contest: Mapped["Contest"] = relationship(back_populates="editais")


class ScrapeRun(Base):
    """Uma execucao do pipeline, por fonte.

    Existe por causa do modo de falha dominante deste sistema, que nao e excecao:
    e sucesso vazio -- o site muda de layout, o job termina OK e grava zero.
    So uma serie historica de volume detecta isso.
    """

    __tablename__ = "scrape_runs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(50), index=True)

    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    listados: Mapped[int] = mapped_column(Integer, default=0)
    salvos: Mapped[int] = mapped_column(Integer, default=0)
    documentos: Mapped[int] = mapped_column(Integer, default=0)
    erros: Mapped[int] = mapped_column(Integer, default=0)
    arquivados: Mapped[int] = mapped_column(Integer, default=0)

    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    observacao: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
