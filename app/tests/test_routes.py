"""Testes das rotas HTTP, com foco no fechamento do endpoint administrativo."""

import pytest
from fastapi.testclient import TestClient

from modules.config.config import setting
from server.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def sem_chave(monkeypatch):
    monkeypatch.setattr(setting, "admin_api_key", None)


@pytest.fixture
def com_chave(monkeypatch):
    monkeypatch.setattr(setting, "admin_api_key", "chave-secreta-de-teste")
    return "chave-secreta-de-teste"


def test_health_responde(client):
    resposta = client.get("/health")
    assert resposta.status_code == 200
    assert resposta.json() == {"status": "ok"}


def test_rota_de_contests_esta_montada(client):
    """Garante que o router foi incluido no prefixo esperado."""
    caminhos = client.get("/openapi.json").json()["paths"]
    assert "/api/contests/" in caminhos
    assert "/api/contests/refresh" in caminhos


def test_openapi_expoe_o_schema_tipado(client):
    """O frontend gera tipos a partir daqui: Page[dict] nao gerava contrato."""
    schemas = client.get("/openapi.json").json()["components"]["schemas"]

    assert "PaginaContests" in schemas
    assert "ContestOut" in schemas

    propriedades = schemas["ContestOut"]["properties"]
    for campo in ("orgao", "uf", "situacao", "inscricao_fim", "editais"):
        assert campo in propriedades


def test_listagem_expoe_os_filtros_como_query_params(client):
    """Cada filtro precisa aparecer no OpenAPI para o cliente saber que existe."""
    parametros = client.get("/openapi.json").json()["paths"]["/api/contests/"]["get"]["parameters"]
    nomes = {p["name"] for p in parametros}

    assert {"uf", "situacao", "source", "nivel", "q", "page", "size"} <= nomes


class TestRefreshProtegido:
    def test_sem_chave_configurada_a_rota_fica_indisponivel(self, client, sem_chave):
        """Falha fechada: ausencia de configuracao nao pode significar rota aberta."""
        resposta = client.post("/api/contests/refresh")
        assert resposta.status_code == 503

    def test_chave_errada_e_rejeitada(self, client, com_chave):
        resposta = client.post("/api/contests/refresh", headers={"X-API-Key": "errada"})
        assert resposta.status_code == 401

    def test_sem_header_e_rejeitado(self, client, com_chave):
        resposta = client.post("/api/contests/refresh")
        assert resposta.status_code == 401


class TestCors:
    def test_coringa_desabilita_credenciais(self, monkeypatch):
        """Origem '*' com allow_credentials=True faz o Starlette ecoar qualquer Origin."""
        from server.main import _cors_config

        monkeypatch.setattr(setting, "cors_url", "*")
        origins, credenciais = _cors_config()

        assert origins == ["*"]
        assert credenciais is False

    def test_origens_explicitas_permitem_credenciais(self, monkeypatch):
        from server.main import _cors_config

        monkeypatch.setattr(setting, "cors_url", "https://app.exemplo.com, https://exemplo.com")
        origins, credenciais = _cors_config()

        assert origins == ["https://app.exemplo.com", "https://exemplo.com"]
        assert credenciais is True
