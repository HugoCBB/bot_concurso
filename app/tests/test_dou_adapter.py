"""Testes da classificacao de atos do DOU.

A fixture `listagem_do3_2026-09-04.json` traz 22 materias REAIS do Diario
Oficial de 04/09/2026: 11 concursos e 11 negativos escolhidos entre os artTypes
que mais confundem (notificacao, intimacao, licitacao, extrato de contrato).

O classificador e independente de transporte: vale tanto para o XML do INLABS
quanto para qualquer outra forma de obter as materias.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from modules.sources.base import (
    TIPO_ABERTURA,
    TIPO_CONVOCACAO,
    TIPO_RETIFICACAO,
    RawContest,
)
from modules.sources.dou import (
    classificar_tipo,
    e_concurso,
    materia_para_raw,
    normalizar,
    orgao_de,
    parse_pub_date,
)

FIXTURES = Path(__file__).parent / "fixtures" / "dou"


@pytest.fixture
def materias():
    dados = json.loads((FIXTURES / "listagem_do3_2026-09-04.json").read_text(encoding="utf-8"))
    return dados["jsonArray"]


class TestFixtureReal:
    def test_a_fixture_tem_materias_reais_do_dou(self, materias):
        assert len(materias) == 22

    def test_campos_que_o_classificador_consome(self, materias):
        for campo in ("title", "content", "artType", "urlTitle", "pubDate", "hierarchyStr"):
            assert campo in materias[0]

    def test_classifica_a_fixture_real(self, materias):
        assert sum(1 for m in materias if e_concurso(m)) == 11

    def test_o_resumo_da_listagem_e_truncado(self, materias):
        """~400 caracteres. Por isso extrair prazo daqui e impossivel."""
        assert max(len(m.get("content") or "") for m in materias) <= 500


class TestEConcurso:
    def test_reconhece_pelo_arttype_oficial(self):
        assert e_concurso({"artType": "Edital de Concurso Público", "title": "", "content": ""})

    def test_reconhece_pelo_texto_quando_o_arttype_e_generico(self):
        """O caso majoritario: 75 dos 86 concursos de 6 dias caem aqui."""
        materia = {
            "artType": "Edital",
            "title": "EDITAL Nº 45 - PF",
            "content": "CONCURSO PÚBLICO PARA PROVIMENTO DE VAGAS",
        }
        assert e_concurso(materia)

    def test_aceita_com_acento_e_sem_acento(self):
        assert e_concurso({"artType": "Edital", "title": "", "content": "concurso publico"})
        assert e_concurso({"artType": "Edital", "title": "", "content": "Concurso Público"})

    @pytest.mark.parametrize(
        "arttype",
        [
            "Edital de Notificação",
            "Edital de Intimação",
            "Edital de Citação",
            "Edital de Leilão",
            "Edital de Credenciamento",
        ],
    )
    def test_exclui_editais_que_nada_tem_a_ver_com_concurso(self, arttype):
        """Estao entre os artTypes mais frequentes do DOU: 388 em 6 dias."""
        assert not e_concurso({"artType": arttype, "title": "EDITAL", "content": "texto"})

    def test_exclusao_vence_o_texto(self):
        """Uma notificacao que cite concurso continua nao sendo um concurso."""
        materia = {
            "artType": "Edital de Notificação",
            "title": "",
            "content": "notifica o candidato do concurso público",
        }
        assert not e_concurso(materia)

    def test_processo_seletivo_exige_contexto_de_vaga(self):
        assert e_concurso({"artType": "Edital", "title": "", "content": "processo seletivo para o cargo de"})
        assert not e_concurso({"artType": "Aviso", "title": "", "content": "processo seletivo de fornecedores"})

    def test_licitacao_nao_e_concurso(self):
        materia = {"artType": "Aviso de Licitação", "title": "PREGÃO", "content": "aquisição de material"}
        assert not e_concurso(materia)

    def test_materia_vazia_nao_quebra(self):
        assert not e_concurso({})


class TestClassificarTipo:
    def test_retificacao_pelo_arttype(self):
        assert classificar_tipo({"artType": "Retificação (de Edital)"}) == TIPO_RETIFICACAO

    def test_retificacao_pelo_titulo(self):
        assert classificar_tipo({"artType": "Edital", "title": "RETIFICAÇÃO DO EDITAL Nº 1"}) == TIPO_RETIFICACAO

    def test_convocacao(self):
        assert classificar_tipo({"artType": "Edital de Convocação"}) == TIPO_CONVOCACAO

    def test_abertura_e_o_padrao(self):
        assert classificar_tipo({"artType": "Edital de Concurso Público"}) == TIPO_ABERTURA

    def test_retificacao_aparece_na_fixture_real(self, materias):
        tipos = {classificar_tipo(m) for m in materias if e_concurso(m)}
        assert TIPO_RETIFICACAO in tipos


class TestCamposDerivados:
    def test_orgao_usa_o_nivel_mais_especifico(self):
        hierarquia = "Ministério da Justiça e Segurança Pública/Polícia Federal"
        assert orgao_de(hierarquia) == "Polícia Federal"

    def test_orgao_sem_hierarquia(self):
        assert orgao_de("") == ""

    def test_parse_pub_date(self):
        assert parse_pub_date("04/09/2026") == date(2026, 9, 4)
        assert parse_pub_date("data ruim") is None
        assert parse_pub_date(None) is None

    def test_normalizar_remove_acento_e_caixa(self):
        assert normalizar("  Retificação  (de Edital) ") == "retificacao (de edital)"
        assert normalizar(None) == ""


class TestMateriaParaRaw:
    def test_mapeia_a_materia_real(self, materias):
        concurso = next(m for m in materias if e_concurso(m))
        raw = materia_para_raw(concurso, "do3")

        assert isinstance(raw, RawContest)
        assert raw.source == "dou"
        assert raw.external_id
        assert raw.link.startswith("https://www.in.gov.br/web/dou/-/")
        assert raw.payload["secao"] == "do3"

    def test_produz_o_dict_que_o_repositorio_persiste(self, materias):
        concurso = next(m for m in materias if e_concurso(m))
        dado = materia_para_raw(concurso).to_canonical()

        for campo in ("fingerprint", "orgao", "link", "source", "uf", "info"):
            assert campo in dado

        assert dado["source"] == "dou"
        assert len(dado["fingerprint"]) == 16

    def test_nao_inventa_cargo_nivel_nem_prazo(self, materias):
        """Preencher por heuristica produziria dado errado com cara de dado bom."""
        concurso = next(m for m in materias if e_concurso(m))
        dado = materia_para_raw(concurso).to_canonical()

        assert dado["cargo"] == ""
        assert dado["nivel"] == ""
        assert dado["data_limite"] == ""
        assert dado["inscricao_inicio"] is None
        assert dado["inscricao_fim"] is None

    def test_fingerprint_e_estavel_entre_coletas(self, materias):
        concurso = next(m for m in materias if e_concurso(m))
        primeira = materia_para_raw(concurso).to_canonical()["fingerprint"]
        segunda = materia_para_raw(concurso).to_canonical()["fingerprint"]
        assert primeira == segunda


class TestClassificacaoNoDadoRealDoInlabs:
    """Trava a correcao do falso positivo que so apareceu com dado real.

    Antes, `classificar_tipo` devolvia `abertura` como default. As Secoes 1 e 2
    do DOU sao atos normativos e de pessoal, e portarias de nomeacao que citam o
    concurso de origem viravam 56 "aberturas" inexistentes num unico dia.
    """

    @pytest.fixture
    def materias_inlabs(self):
        caminho = FIXTURES / "inlabs_2026-09-04.json"
        return json.loads(caminho.read_text(encoding="utf-8"))["jsonArray"]

    def test_portaria_de_pessoal_nao_e_abertura(self):
        materia = {
            "artType": "Portaria",
            "title": "PORTARIA Nº 1.042, DE 2 DE SETEMBRO DE 2026",
            "content": "O REITOR DA UNIVERSIDADE FEDERAL DE SERGIPE resolve NOMEAR, "
                       "aprovado em concurso público, para o cargo de Professor",
        }
        assert e_concurso(materia)
        assert classificar_tipo(materia) != TIPO_ABERTURA

    def test_convocacao_de_aprovado_nao_e_abertura(self):
        materia = {
            "artType": "Edital de Convocação",
            "title": "edital",
            "content": "CONVOCAÇÃO DE CANDIDATO aprovado e classificado no Concurso "
                       "Público destinado ao provimento de vagas",
        }
        assert classificar_tipo(materia) == TIPO_CONVOCACAO

    def test_edital_de_concurso_publico_e_abertura(self):
        materia = {
            "artType": "Edital de Concurso Público",
            "title": "EDITAL Nº 1/2026",
            "content": "CONCURSO PÚBLICO para provimento de vagas e formação de "
                       "cadastro de reserva, para cargos de nível médio e superior",
        }
        assert classificar_tipo(materia) == TIPO_ABERTURA

    def test_prorrogacao_de_validade_e_retificacao(self):
        materia = {
            "artType": "Edital de Processo Seletivo",
            "title": "EDITAL",
            "content": "PRORROGAÇÃO DA VALIDADE DE PROCESSO SELETIVO - EDITAL Nº 53/2025",
        }
        assert classificar_tipo(materia) == TIPO_RETIFICACAO

    def test_abertura_e_rara_no_dado_real(self, materias_inlabs):
        """Num dia inteiro do DOU, abertura de concurso e evento raro.

        Se este numero disparar, o classificador voltou a ser permissivo.
        """
        concursos = [m for m in materias_inlabs if e_concurso(m)]
        aberturas = [m for m in concursos if classificar_tipo(m) == TIPO_ABERTURA]

        assert len(concursos) > 30
        assert len(aberturas) <= 3, f"{len(aberturas)} aberturas em um dia e alto demais"

    def test_secoes_1_e_2_nao_produzem_abertura(self, materias_inlabs):
        """Atos normativos e de pessoal nunca abrem concurso."""
        for m in materias_inlabs:
            if m.get("_secao") in ("do1", "do2") and e_concurso(m):
                assert classificar_tipo(m) != TIPO_ABERTURA, m.get("title")
