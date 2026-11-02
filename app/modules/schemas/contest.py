"""Contratos da API.

Sao a fonte do OpenAPI e, por consequencia, dos tipos do frontend. Enquanto a
rota devolvia `Page[dict]`, o cliente nao tinha contrato nenhum para gerar.
"""

from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field


class EditalOut(BaseModel):
    """Documento arquivado de um concurso."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    s3_url: str
    tipo: str
    origem_url: Optional[str] = None


class ContestOut(BaseModel):
    """Concurso como a API o expoe.

    Campos vazios sao vazios de verdade: nenhuma fonte fornece cargo, nivel ou
    prazo para todo concurso, e preencher por heuristica produziria dado errado
    com aparencia de dado bom.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    fingerprint: str
    source: str

    orgao: str
    uf: str
    info: str
    cargo: str
    nivel: str

    data_limite: str
    inscricao_inicio: Optional[date] = None
    inscricao_fim: Optional[date] = None

    situacao: str
    link: str

    created_at: datetime
    updated_at: datetime

    editais: List[EditalOut] = Field(default_factory=list)


class PaginaContests(BaseModel):
    """Pagina de resultados, com o total para o frontend montar a paginacao."""

    items: List[ContestOut]
    total: int
    page: int
    size: int
    pages: int

class PaginaContestsRequest(BaseModel):
    uf: Optional[str] = Field(None, min_length=2, max_length=2, description="Sigla do estado")
    situacao: Optional[str] = Field(None, description="aberto, encerrado, suspenso, a_definir")
    source: Optional[str] = Field(None, description="pci, querido_diario, dou")
    nivel: Optional[str] = Field(None, description="Escolaridade exigida")
    q: Optional[str] = Field(None, min_length=2, description="Busca em orgao, cargo e info")
    incluir_arquivados: bool = Field(False)
    page: int = Field(1, ge=1)
    size: int = Field(20, ge=1, le=100)

class FiltrosDisponiveis(BaseModel):
    """Valores que existem no banco, para o frontend montar os filtros.

    Evita que a interface ofereca uma UF sem nenhum concurso.
    """

    ufs: List[str]
    situacoes: List[str]
    fontes: List[str]
    niveis: List[str]


class ContagemPorSituacao(BaseModel):
    """Resumo para a tela inicial."""

    situacao: str
    total: int


class Resumo(BaseModel):
    """Numeros gerais da base."""

    total: int
    abertos: int
    por_situacao: List[ContagemPorSituacao]
    por_fonte: List[ContagemPorSituacao]
    atualizado_em: Optional[datetime] = None
