"""Contrato comum entre as fontes de concurso e o pipeline.

Adicionar uma fonte passa a ser: uma classe que implementa SourceAdapter, um
registro em SOURCES e uma fixture. O pipeline nao muda.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, List, Optional, Protocol, runtime_checkable

from modules.scraping.transform import make_fingerprint

TIPO_ABERTURA = "abertura"
TIPO_RETIFICACAO = "retificacao"
TIPO_CONVOCACAO = "convocacao"
TIPO_RESULTADO = "resultado"
TIPO_OUTRO = "outro"

CONFIANCA_ALTA = "alta"
CONFIANCA_BAIXA = "baixa"

REGRAS_EVENTO = (
    (TIPO_RETIFICACAO, r"retifica|prorroga|altera[çc][ãa]o do edital|adiamento"),
    (TIPO_RESULTADO, r"homologa|resultado|classifica|gabarito|nota de corte"),
    (TIPO_CONVOCACAO, r"convoca"),
    (TIPO_OUTRO, r"nomea|posse|exonera|admiss[ãa]o|demiss|rescis|designa|aposentad"),
    (TIPO_ABERTURA, r"edital de abertura|abertura de inscri|estar[ãa]o abertas|"
                    r"torna p[úu]blic[ao] a abertura|abertura do concurso|abre inscri|"
                    r"para provimento de|destinado ao provimento"),
)


def classificar_evento(texto: str) -> str:
    """Classifica um ato de concurso pelo texto, do mais especifico ao mais generico.

    A ordem foi validada contra dados reais das duas fontes e existe por causa de
    casos concretos: "RETIFICACAO DO EDITAL DE ABERTURA" e retificacao, nao
    abertura; "RESULTADO do concurso aberto pelo Edital de Abertura n 004/2026" e
    resultado. Verificar abertura por ultimo evita que a mencao ao edital
    original capture o ato inteiro.

    "aprovados" NAO entra na regra de resultado: aparece em convocacao e nomeacao
    com a mesma frequencia ("convoca os candidatos aprovados").
    """
    alvo = (texto or "").lower()

    for tipo, padrao in REGRAS_EVENTO:
        if re.search(padrao, alvo):
            return tipo

    return TIPO_OUTRO


@dataclass(frozen=True)
class RawContest:
    """Um concurso como a fonte o entrega, antes de qualquer enriquecimento.

    Campos que a fonte nao fornece ficam vazios de proposito. Preencher cargo ou
    prazo por heuristica produziria dado errado com aparencia de dado bom, que e
    o pior resultado possivel num dominio onde uma data equivocada custa um
    concurso ao usuario.
    """

    source: str
    external_id: str
    orgao: str
    titulo: str
    link: str
    publicado_em: Optional[date] = None
    tipo: str = TIPO_OUTRO
    resumo: str = ""
    uf: str = ""
    hierarquia: str = ""
    identidade: str = ""
    confianca: str = CONFIANCA_ALTA
    texto_url: str = ""
    documento_url: str = ""
    campos: Dict = field(default_factory=dict)
    payload: Dict = field(default_factory=dict)

    def to_canonical(self) -> Dict:
        """Converte para o dict que o repositorio persiste.

        Usa `identidade` no fingerprint quando a fonte sabe identificar o
        certame (ex.: municipio + numero do edital). Sem ela, cai no link, que
        identifica o documento e nao o concurso.

        `campos` sobrescreve os vazios: e por onde uma fonte que REALMENTE
        fornece cargo, nivel ou prazo os entrega. Fonte que nao fornece deixa
        vazio, porque deduzir por heuristica produz dado errado com cara de
        dado bom.
        """
        dado = {
            "fingerprint": make_fingerprint(self.orgao, self.identidade or self.link),
            "source": self.source,
            "orgao": self.orgao,
            "uf": self.uf,
            "info": self.hierarquia or self.titulo,
            "cargo": "",
            "nivel": "",
            "data_limite": "",
            "inscricao_inicio": None,
            "inscricao_fim": None,
            "link": self.link,
            "edital_urls": [],
        }
        dado.update({k: v for k, v in self.campos.items() if k in dado})
        return dado


@runtime_checkable
class SourceAdapter(Protocol):
    """Interface que toda fonte precisa implementar."""

    name: str

    async def discover(self, dia: date) -> List[RawContest]:
        """Lista os concursos publicados no dia informado."""
        ...

    async def fetch_full_text(self, raw: RawContest) -> Optional[str]:
        """Busca o texto integral do ato. None quando a fonte nao expoe."""
        ...


SOURCES: Dict[str, type] = {}


def register(classe: type) -> type:
    """Registra a CLASSE da fonte no catalogo consultado pelo pipeline.

    Guarda a classe, nao uma instancia, porque cada adapter recebe configuracao
    propria na construcao (secoes, timeout, retries).
    """
    SOURCES[classe.name] = classe
    return classe


def get_adapter(nome: str, **kwargs) -> SourceAdapter:
    """Instancia a fonte registrada sob o nome informado."""
    if nome not in SOURCES:
        raise KeyError(f"Fonte desconhecida: {nome!r}. Registradas: {sorted(SOURCES)}")
    return SOURCES[nome](**kwargs)
