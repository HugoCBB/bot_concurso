"""Testes da derivacao de ciclo de vida, que decide o que e arquivado."""

from datetime import date

import pytest

from modules.repository.contest_repository import situacao_de


HOJE = date(2026, 9, 6)


@pytest.mark.parametrize(
    "data_limite,inscricao_fim,esperado",
    [
        ("01/10 a 20/10", date(2026, 10, 20), "aberto"),
        ("01/01 a 10/01", date(2026, 1, 10), "encerrado"),
        ("Suspenso", None, "suspenso"),
        ("suspenso ate segunda ordem", date(2026, 1, 1), "suspenso"),
        ("A definir", None, "a_definir"),
        ("", None, "a_definir"),
    ],
)
def test_situacao_derivada_do_prazo(data_limite, inscricao_fim, esperado):
    assert situacao_de(data_limite, inscricao_fim, hoje=HOJE) == esperado


def test_prazo_desconhecido_nunca_vira_encerrado():
    """Tratar indeterminado como vencido era o caminho para apagar concurso valido."""
    assert situacao_de("A definir", None, hoje=HOJE) != "encerrado"


def test_prazo_de_hoje_ainda_esta_aberto():
    assert situacao_de("06/09", HOJE, hoje=HOJE) == "aberto"
