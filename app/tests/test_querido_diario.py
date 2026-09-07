"""Testes do QueridoDiarioAdapter contra fixture real da API.

`gazettes_2026-08.json` traz 30 diarios municipais reais devolvidos pela API em
06/09/2026. Se a API mudar o formato da resposta, estes testes caem antes da
producao.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from modules.sources.base import (
    CONFIANCA_ALTA,
    CONFIANCA_BAIXA,
    TIPO_ABERTURA,
    TIPO_CONVOCACAO,
    TIPO_OUTRO,
    TIPO_RESULTADO,
    TIPO_RETIFICACAO,
    RawContest,
)
from modules.sources.querido_diario import (
    CREDITO,
    OFFSET_MAXIMO,
    QueridoDiarioAdapter,
    classificar_tipo,
    diario_para_raws,
    extrair_numero_edital,
    limpar,
)

FIXTURES = Path(__file__).parent / "fixtures" / "querido_diario"


@pytest.fixture
def resposta():
    return json.loads((FIXTURES / "gazettes_2026-08.json").read_text(encoding="utf-8"))


@pytest.fixture
def diarios(resposta):
    return resposta["gazettes"]


class TestFormatoDaApi:
    def test_a_fixture_tem_diarios_reais(self, diarios):
        assert len(diarios) == 30

    def test_campos_que_o_adapter_consome(self, diarios):
        for campo in (
            "territory_id", "territory_name", "state_code",
            "date", "url", "txt_url", "excerpts",
        ):
            assert campo in diarios[0], f"Campo {campo} sumiu da resposta da API"

    def test_txt_url_existe_em_todos(self, diarios):
        """E o que elimina OCR: o Querido Diario entrega o texto ja extraido."""
        assert all(d.get("txt_url") for d in diarios)


class TestClassificarTipo:
    @pytest.mark.parametrize(
        "trecho,esperado",
        [
            ("EDITAL DE ABERTURA DE INSCRIÇÕES CONCURSO PÚBLICO Nº 002/2026", TIPO_ABERTURA),
            ("TORNA PÚBLICA A ABERTURA do concurso", TIPO_ABERTURA),
            ("1ª RETIFICAÇÃO DO EDITAL DE ABERTURA DE INSCRIÇÕES", TIPO_RETIFICACAO),
            ("Fica PRORROGADO o prazo de inscrições", TIPO_RETIFICACAO),
            ("EDITAL DE RESULTADO DA PROVA DE TÍTULOS do concurso aberto pelo Edital de Abertura nº 004/2026", TIPO_RESULTADO),
            ("HOMOLOGAÇÃO do resultado final", TIPO_RESULTADO),
            ("CONVOCA os candidatos aprovados", TIPO_CONVOCACAO),
            ("NOMEAR a servidora aprovada no Concurso Público nº 001/2020", TIPO_OUTRO),
        ],
    )
    def test_precedencia_valida_em_trechos_reais(self, trecho, esperado):
        assert classificar_tipo(trecho) == esperado

    def test_retificacao_de_abertura_e_retificacao(self):
        """A ordem das regras existe por causa deste caso."""
        assert classificar_tipo("RETIFICAÇÃO 1 EDITAL DE ABERTURA CONCURSO PÚBLICO Nº 003/2026") == TIPO_RETIFICACAO

    def test_resultado_que_cita_o_edital_de_abertura_e_resultado(self):
        trecho = "TORNA PÚBLICO o EDITAL DE RESULTADO, do CONCURSO PÚBLICO aberto pelo Edital de Abertura nº 004/2026"
        assert classificar_tipo(trecho) == TIPO_RESULTADO

    def test_trecho_vazio_nao_quebra(self):
        assert classificar_tipo("") == TIPO_OUTRO
        assert classificar_tipo(None) == TIPO_OUTRO


class TestExtrairNumeroEdital:
    @pytest.mark.parametrize(
        "trecho,esperado",
        [
            ("CONCURSO PÚBLICO Nº 01/2026", "001/2026"),
            ("Edital de Abertura nº 03/2022", "003/2022"),
            ("EDITAL DO CONCURSO PÚBLICO N.° 002/2026", "002/2026"),
            ("sem numero nenhum aqui", ""),
        ],
    )
    def test_extrai_e_normaliza(self, trecho, esperado):
        assert extrair_numero_edital(trecho) == esperado

    def test_normaliza_para_tres_digitos(self):
        """1/2026 e 001/2026 sao o mesmo certame e precisam colidir."""
        assert extrair_numero_edital("Edital nº 1/2026") == extrair_numero_edital("Edital nº 001/2026")


class TestDiarioParaRaws:
    def test_converte_a_fixture_real(self, diarios):
        eventos = [r for d in diarios for r in diario_para_raws(d)]

        assert eventos
        assert all(isinstance(r, RawContest) for r in eventos)
        assert {r.source for r in eventos} == {"querido_diario"}

    def test_orgao_e_a_prefeitura_do_municipio(self, diarios):
        (evento, *_) = diario_para_raws(diarios[0])
        assert evento.orgao.startswith("Prefeitura de ")
        assert len(evento.uf) == 2

    def test_identidade_agrupa_pelo_numero_do_edital(self):
        """Dois trechos do mesmo edital viram UM evento, nao dois."""
        diario = {
            "territory_id": "3550308",
            "territory_name": "São Paulo",
            "state_code": "SP",
            "date": "2026-08-28",
            "url": "https://x/d.pdf",
            "txt_url": "https://x/d.txt",
            "excerpts": [
                "CONCURSO PÚBLICO Nº 01/2026 convoca os candidatos",
                "nos termos do Edital nº 001/2026 ficam convocados",
            ],
        }
        eventos = diario_para_raws(diario)

        assert len(eventos) == 1
        assert eventos[0].identidade == "3550308|001/2026"

    def test_editais_diferentes_viram_eventos_diferentes(self):
        diario = {
            "territory_id": "3550308",
            "territory_name": "São Paulo",
            "state_code": "SP",
            "date": "2026-08-28",
            "url": "https://x/d.pdf",
            "txt_url": "https://x/d.txt",
            "excerpts": [
                "CONCURSO PÚBLICO Nº 01/2026 convoca",
                "CONCURSO PÚBLICO Nº 02/2026 homologa",
            ],
        }
        assert len(diario_para_raws(diario)) == 2

    def test_abertura_sai_com_confianca_baixa(self):
        """Trecho de 500 chars nao basta para afirmar abertura: metade eram falsos."""
        diario = {
            "territory_id": "1",
            "territory_name": "X",
            "state_code": "SP",
            "date": "2026-08-28",
            "url": "https://x/d.pdf",
            "txt_url": "https://x/d.txt",
            "excerpts": ["EDITAL DE ABERTURA DE INSCRIÇÕES CONCURSO PÚBLICO Nº 01/2026"],
        }
        (evento,) = diario_para_raws(diario)

        assert evento.tipo == TIPO_ABERTURA
        assert evento.confianca == CONFIANCA_BAIXA

    def test_demais_tipos_saem_com_confianca_alta(self):
        diario = {
            "territory_id": "1",
            "territory_name": "X",
            "state_code": "SP",
            "date": "2026-08-28",
            "url": "https://x/d.pdf",
            "txt_url": "https://x/d.txt",
            "excerpts": ["CONVOCA os aprovados no CONCURSO PÚBLICO Nº 01/2026"],
        }
        (evento,) = diario_para_raws(diario)

        assert evento.tipo == TIPO_CONVOCACAO
        assert evento.confianca == CONFIANCA_ALTA

    def test_diario_sem_trecho_e_ignorado(self):
        assert diario_para_raws({"territory_id": "1", "excerpts": []}) == []

    def test_guarda_a_licenca_no_payload(self, diarios):
        """CC-BY exige creditar a fonte na interface."""
        (evento, *_) = diario_para_raws(diarios[0])
        assert evento.payload["licenca"] == CREDITO

    def test_texto_url_permite_buscar_o_integral(self, diarios):
        (evento, *_) = diario_para_raws(diarios[0])
        assert evento.texto_url.endswith(".txt")


class TestCanonical:
    def test_produz_o_dict_que_o_repositorio_persiste(self, diarios):
        (evento, *_) = diario_para_raws(diarios[0])
        dado = evento.to_canonical()

        assert dado["source"] == "querido_diario"
        assert len(dado["fingerprint"]) == 16
        assert len(dado["uf"]) == 2

    def test_fingerprint_usa_a_identidade_nao_o_link(self):
        """O mesmo edital citado em dois diarios precisa colidir."""
        base = {
            "territory_id": "3550308",
            "territory_name": "São Paulo",
            "state_code": "SP",
            "txt_url": "https://x/d.txt",
            "excerpts": ["CONCURSO PÚBLICO Nº 01/2026 convoca"],
        }
        segunda = {**base, "date": "2026-08-29", "url": "https://x/OUTRO.pdf"}
        primeira = {**base, "date": "2026-08-28", "url": "https://x/d.pdf"}

        (a,) = diario_para_raws(primeira)
        (b,) = diario_para_raws(segunda)

        assert a.link != b.link
        assert a.to_canonical()["fingerprint"] == b.to_canonical()["fingerprint"]

    def test_nao_inventa_cargo_nivel_nem_prazo(self, diarios):
        (evento, *_) = diario_para_raws(diarios[0])
        dado = evento.to_canonical()

        assert dado["cargo"] == ""
        assert dado["nivel"] == ""
        assert dado["inscricao_fim"] is None


class TestPaginacao:
    @pytest.mark.asyncio
    async def test_respeita_o_teto_de_offset_da_api(self, monkeypatch, resposta):
        """offset acima de 10.000 devolve HTTP 500 na API real."""
        adapter = QueridoDiarioAdapter(page_size=100, max_paginas=500)
        offsets = []

        async def fake_pagina(self, client, desde, ate, offset):
            offsets.append(offset)
            return {"total_gazettes": 50_000, "gazettes": resposta["gazettes"][:1]}

        monkeypatch.setattr(QueridoDiarioAdapter, "_buscar_pagina", fake_pagina)
        await adapter.discover(date(2026, 8, 30))

        assert max(offsets) < OFFSET_MAXIMO

    @pytest.mark.asyncio
    async def test_pagina_que_falha_nao_derruba_a_coleta(self, monkeypatch, resposta):
        adapter = QueridoDiarioAdapter(page_size=10, max_paginas=4)

        async def fake_pagina(self, client, desde, ate, offset):
            if offset == 10:
                raise RuntimeError("timeout")
            return {"total_gazettes": 40, "gazettes": resposta["gazettes"][:2]}

        monkeypatch.setattr(QueridoDiarioAdapter, "_buscar_pagina", fake_pagina)
        eventos = await adapter.discover(date(2026, 8, 30))

        assert eventos

    @pytest.mark.asyncio
    async def test_usa_scraped_since_e_nao_data_de_publicacao(self, monkeypatch, resposta):
        """A coleta deles atrasa; cortar por publicacao perderia diarios."""
        adapter = QueridoDiarioAdapter(janela_dias=7, max_paginas=1)
        capturado = {}

        async def fake_get(self, client, url, params=None):
            capturado.update(params or {})

            class R:
                @staticmethod
                def json():
                    return {"total_gazettes": 1, "gazettes": resposta["gazettes"][:1]}

            return R()

        monkeypatch.setattr(QueridoDiarioAdapter, "_get", fake_get)
        await adapter.discover(date(2026, 8, 30))

        assert capturado["scraped_since"] == "2026-08-23"
        assert capturado["scraped_until"] == "2026-08-30"
        assert "published_since" not in capturado


def test_limpar_colapsa_espacos():
    assert limpar("  a \n\n  b  ") == "a b"


def test_adapter_esta_registrado():
    from modules.sources.base import SOURCES, get_adapter

    assert "querido_diario" in SOURCES
    assert isinstance(get_adapter("querido_diario"), QueridoDiarioAdapter)


class TestEducacaoComAFonte:
    """Trava o comportamento de cliente educado com uma API publica e gratuita.

    Sete requisicoes em rajada renderam 503 na API real durante o desenvolvimento.
    A correcao nao e so tecnica: e nao atrapalhar quem serve o dado de graca.
    """

    @pytest.mark.parametrize("status", [429, 502, 503, 504])
    def test_sobrecarga_espera_muito_mais_que_erro_comum(self, status):
        """429 e 5xx significam 'vá mais devagar', nao 'tente de novo rapido'."""
        adapter = QueridoDiarioAdapter(max_retries=3)

        espera_sobrecarga = adapter._espera(tentativa=1, sobrecarga=True)
        espera_comum = adapter._espera(tentativa=1, sobrecarga=False)

        assert espera_sobrecarga is not None
        assert espera_comum is not None
        assert espera_sobrecarga >= espera_comum * 4

    def test_backoff_de_sobrecarga_cresce(self):
        adapter = QueridoDiarioAdapter(max_retries=4)
        esperas = [adapter._espera(t, sobrecarga=True) for t in (1, 2, 3)]

        assert esperas == sorted(esperas)
        assert esperas[0] < esperas[-1]

    def test_ultima_tentativa_nao_espera(self):
        adapter = QueridoDiarioAdapter(max_retries=3)
        assert adapter._espera(tentativa=3, sobrecarga=True) is None

    @pytest.mark.asyncio
    async def test_primeira_pagina_indisponivel_devolve_vazio_sem_estourar(self, monkeypatch):
        """Antes, falha na pagina 0 propagava e derrubava a fonte inteira."""
        adapter = QueridoDiarioAdapter()

        async def fake_pagina(self, client, desde, ate, offset):
            raise RuntimeError("503 Service Unavailable")

        monkeypatch.setattr(QueridoDiarioAdapter, "_buscar_pagina", fake_pagina)

        assert await adapter.discover(date(2026, 8, 30)) == []

    @pytest.mark.asyncio
    async def test_ha_pausa_entre_paginas(self, monkeypatch, resposta):
        """Sem pausa, a paginacao vira rajada contra a API."""
        from modules.sources import querido_diario as qd

        adapter = QueridoDiarioAdapter(page_size=10, max_paginas=4)
        pausas = []

        async def fake_sleep(segundos):
            pausas.append(segundos)

        async def fake_pagina(self, client, desde, ate, offset):
            return {"total_gazettes": 40, "gazettes": resposta["gazettes"][:1]}

        monkeypatch.setattr(qd.asyncio, "sleep", fake_sleep)
        monkeypatch.setattr(QueridoDiarioAdapter, "_buscar_pagina", fake_pagina)

        await adapter.discover(date(2026, 8, 30))

        assert len(pausas) >= 3
        assert all(p >= 1.0 for p in pausas)
