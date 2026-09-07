"""Testes do PciAdapter contra fixture real da listagem.

`listagem_2026-09-06.html` e a pagina real do PCI, capturada com httpx puro.
Se os seletores `.da/.ea/.na` ou o atributo `data-url` mudarem, estes testes
caem antes da producao -- que e exatamente o modo de falha que passou
despercebido no coletor anterior.
"""

from pathlib import Path

import pytest

from modules.sources.base import TIPO_ABERTURA, RawContest
from modules.sources.pci import PciAdapter, extrair_cards, para_raw

FIXTURES = Path(__file__).parent / "fixtures" / "pci"


@pytest.fixture
def listagem():
    return (FIXTURES / "listagem_2026-09-06.html").read_text(encoding="utf-8")


class TestExtrairCards:
    def test_le_os_cards_da_pagina_real(self, listagem):
        cards = extrair_cards(listagem)
        assert len(cards) > 100

    def test_cada_card_termina_com_o_link(self, listagem):
        for card in extrair_cards(listagem)[:20]:
            assert card.rsplit("\n", 1)[-1].startswith("http")

    def test_pagina_sem_cards_devolve_vazio(self):
        assert extrair_cards("<html><body>nada</body></html>") == []

    def test_card_sem_data_url_e_ignorado(self):
        assert extrair_cards('<div class="na">texto sem link</div>') == []


class TestDiscover:
    @pytest.mark.asyncio
    async def test_normaliza_a_listagem_real(self, monkeypatch, listagem):
        """Roda o discover sem rede, servindo a fixture."""
        adapter = PciAdapter()

        async def fake_get(self, client, url, params=None):
            class Resposta:
                text = listagem

            return Resposta()

        monkeypatch.setattr(PciAdapter, "_get", fake_get)
        encontrados = await adapter.discover()

        assert encontrados
        assert all(isinstance(r, RawContest) for r in encontrados)
        assert {r.source for r in encontrados} == {"pci"}

    @pytest.mark.asyncio
    async def test_layout_quebrado_devolve_vazio_e_nao_estoura(self, monkeypatch):
        """Falha silenciosa vira lista vazia, e o alarme de volume dispara."""
        adapter = PciAdapter()

        async def fake_get(self, client, url, params=None):
            class Resposta:
                text = "<html><body>layout novo</body></html>"

            return Resposta()

        monkeypatch.setattr(PciAdapter, "_get", fake_get)
        assert await adapter.discover() == []

    @pytest.mark.asyncio
    async def test_nao_expoe_documento(self):
        """Os PDFs do PCI estao atras de Turnstile e proibidos pelo robots.txt."""
        raw = RawContest(source="pci", external_id="x", orgao="X", titulo="X", link="http://x")
        assert await PciAdapter().fetch_full_text(raw) is None


class TestParaRaw:
    def test_preserva_os_campos_que_o_pci_realmente_fornece(self):
        """Diferente do DOU e do QD, o card do PCI ja traz cargo, nivel e prazo."""
        from datetime import date

        concurso = {
            "fingerprint": "abc123",
            "orgao": "Prefeitura de Olinda",
            "uf": "PE",
            "info": "PE - Vagas ate R$ 5.000",
            "cargo": "Professor",
            "nivel": "Superior",
            "data_limite": "01/10 a 20/10",
            "inscricao_inicio": date(2026, 10, 1),
            "inscricao_fim": date(2026, 10, 20),
            "link": "https://pci/1",
        }
        dado = para_raw(concurso).to_canonical()

        assert dado["cargo"] == "Professor"
        assert dado["nivel"] == "Superior"
        assert dado["inscricao_fim"] == date(2026, 10, 20)
        assert dado["source"] == "pci"

    def test_tipo_e_sempre_abertura(self):
        """A listagem do PCI so mostra concursos com inscricao aberta."""
        concurso = {
            "fingerprint": "a", "orgao": "X", "uf": "SP", "info": "",
            "cargo": "", "nivel": "", "data_limite": "", "link": "https://pci/1",
        }
        assert para_raw(concurso).tipo == TIPO_ABERTURA

    def test_identidade_e_o_link_canonico(self):
        """O mesmo concurso com URL variando precisa colidir."""
        base = {
            "fingerprint": "a", "orgao": "Orgao", "uf": "SP", "info": "",
            "cargo": "", "nivel": "", "data_limite": "",
        }
        a = para_raw({**base, "link": "https://www.pci.com/e/1"})
        b = para_raw({**base, "link": "http://pci.com/e/1/?x=2"})

        assert a.to_canonical()["fingerprint"] == b.to_canonical()["fingerprint"]


def test_adapter_esta_registrado():
    from modules.sources.base import SOURCES, get_adapter

    assert "pci" in SOURCES
    assert isinstance(get_adapter("pci"), PciAdapter)
