"""Testes das funcoes puras de normalizacao.

E aqui que moravam os tres bugs de perda silenciosa de dados da Fase 0:
identidade instavel, virada de ano e descarte de vencidos na coleta.
"""

from datetime import date

import pytest

from modules.scraping.transform import (
    canonical_link,
    clean_contest,
    dedupe,
    get_clean_data,
    make_fingerprint,
    normalize_text,
    parse_date_range,
    sort_key,
)


def card(orgao, uf, info, cargo, nivel, prazo, link):
    """Monta um card no formato que o portal entrega ao scraper."""
    partes = [orgao]
    if uf:
        partes.append(uf)
    partes += [info, cargo, nivel, prazo, link]
    return "\n".join(partes)


class TestMakeFingerprint:
    def test_prorrogacao_mantem_a_mesma_identidade(self):
        """O teste que prova o bug corrigido.

        Com a chave antiga (orgao|link|data_limite), prorrogar a inscricao
        gerava um hash novo e inseria uma linha duplicada em vez de atualizar.
        """
        antes = make_fingerprint("Prefeitura de Olinda", "https://x.com/edital/1")
        depois = make_fingerprint("Prefeitura de Olinda", "https://x.com/edital/1")
        assert antes == depois

    def test_concursos_diferentes_tem_identidades_diferentes(self):
        a = make_fingerprint("Prefeitura de Olinda", "https://x.com/edital/1")
        b = make_fingerprint("Prefeitura de Olinda", "https://x.com/edital/2")
        assert a != b

    @pytest.mark.parametrize(
        "orgao",
        ["Prefeitura de São Paulo", "PREFEITURA DE SAO PAULO", "  prefeitura   de sao paulo  "],
    )
    def test_grafia_do_orgao_nao_muda_a_identidade(self, orgao):
        esperado = make_fingerprint("Prefeitura de São Paulo", "https://x.com/e/1")
        assert make_fingerprint(orgao, "https://x.com/e/1") == esperado

    @pytest.mark.parametrize(
        "link",
        [
            "https://www.x.com/edital/1",
            "http://x.com/edital/1/",
            "https://x.com/edital/1?utm_source=news",
            "https://x.com/edital/1#topo",
        ],
    )
    def test_variacoes_de_url_nao_mudam_a_identidade(self, link):
        esperado = make_fingerprint("Orgao", "https://x.com/edital/1")
        assert make_fingerprint("Orgao", link) == esperado

    def test_tamanho_cabe_na_coluna(self):
        assert len(make_fingerprint("Orgao", "https://x.com/1")) == 16


class TestParseDateRange:
    def test_intervalo_no_mesmo_ano(self):
        inicio, fim = parse_date_range("01/03 a 15/04", hoje=date(2026, 3, 10))
        assert inicio == date(2026, 3, 1)
        assert fim == date(2026, 4, 15)

    def test_virada_de_ano_no_intervalo(self):
        """O bug que apagava editais todo fim de ano.

        "31/12 a 05/01" resolvia o fim para 05/01 do ano corrente (data no
        passado), o concurso era descartado na coleta e apagado do banco e do S3.
        """
        inicio, fim = parse_date_range("31/12 a 05/01", hoje=date(2026, 12, 20))
        assert inicio == date(2026, 12, 31)
        assert fim == date(2027, 1, 5)
        assert fim > inicio

    def test_data_unica_muito_no_passado_e_do_ano_seguinte(self):
        _, fim = parse_date_range("05/01", hoje=date(2026, 12, 20))
        assert fim == date(2027, 1, 5)

    def test_data_unica_recente_permanece_no_ano_corrente(self):
        _, fim = parse_date_range("10/12", hoje=date(2026, 12, 20))
        assert fim == date(2026, 12, 10)

    def test_ano_explicito_e_respeitado(self):
        _, fim = parse_date_range("05/01/2029", hoje=date(2026, 12, 20))
        assert fim == date(2029, 1, 5)

    @pytest.mark.parametrize("raw", ["Suspenso", "A definir", "", "texto qualquer"])
    def test_prazo_indeterminado_devolve_none(self, raw):
        """None significa 'sem prazo conhecido', nunca 'vencido'."""
        assert parse_date_range(raw, hoje=date(2026, 9, 6)) == (None, None)

    def test_data_invalida_nao_estoura(self):
        assert parse_date_range("99/99", hoje=date(2026, 9, 6)) == (None, None)

    def test_29_de_fevereiro_em_ano_nao_bissexto(self):
        _, fim = parse_date_range("29/02", hoje=date(2026, 12, 20))
        assert fim is None


class TestSortKey:
    def test_sem_prazo_vai_para_o_fim_sem_sumir(self):
        itens = [None, date(2026, 5, 1), date(2026, 1, 1)]
        assert sorted(itens, key=sort_key) == [date(2026, 1, 1), date(2026, 5, 1), None]


class TestGetCleanData:
    def test_reconhece_suspenso(self):
        assert get_clean_data(["Orgao", "Suspenso", "link"]) == "Suspenso"

    def test_reconhece_intervalo(self):
        assert get_clean_data(["Orgao", "de 01/03 a 15/04", "link"]) == "01/03 a 15/04"

    def test_usa_a_ultima_data_quando_nao_ha_intervalo(self):
        assert get_clean_data(["Orgao", "publicado 01/03, prazo 15/04", "link"]) == "15/04"

    def test_sem_data_vira_a_definir(self):
        assert get_clean_data(["Orgao", "em breve", "link"]) == "A definir"


class TestCleanContest:
    def test_extrai_os_campos_do_card(self):
        raw = [card("Prefeitura de Olinda", "PE", "Concurso", "Professor", "Superior",
                    "01/10 a 20/10", "https://x.com/1")]
        (c,) = clean_contest(raw)

        assert c["orgao"] == "Prefeitura de Olinda"
        assert c["uf"] == "PE"
        assert c["info"].startswith("PE - ")
        assert c["cargo"] == "Professor"
        assert c["link"] == "https://x.com/1"

    def test_nao_descarta_concurso_vencido(self):
        """Descartar na coleta era o que impedia o historico de existir."""
        raw = [card("Orgao Antigo", "SP", "Concurso", "Cargo", "Medio",
                    "01/01/2020 a 10/01/2020", "https://x.com/velho")]
        resultado = clean_contest(raw)

        assert len(resultado) == 1
        assert resultado[0]["inscricao_fim"] == date(2020, 1, 10)

    def test_card_sem_uf_nao_quebra(self):
        raw = [card("Orgao Federal", "", "Concurso", "Cargo", "Superior",
                    "01/10 a 20/10", "https://x.com/2")]
        (c,) = clean_contest(raw)
        assert c["uf"] == ""

    def test_card_incompleto_e_ignorado(self):
        assert clean_contest(["Orgao\nlink"]) == []

    def test_remove_duplicatas_do_mesmo_lote(self):
        c = card("Orgao", "SP", "Concurso", "Cargo", "Medio", "01/10 a 20/10", "https://x.com/1")
        assert len(clean_contest([c, c])) == 1

    def test_mesmo_concurso_com_prazo_diferente_tem_a_mesma_chave(self):
        """Cenario real de prorrogacao entre duas coletas."""
        antes = clean_contest([card("Orgao", "SP", "Concurso", "Cargo", "Medio",
                                    "01/10 a 20/10", "https://x.com/1")])
        depois = clean_contest([card("Orgao", "SP", "Concurso", "Cargo", "Medio",
                                     "01/10 a 30/11", "https://x.com/1")])

        assert antes[0]["fingerprint"] == depois[0]["fingerprint"]
        assert antes[0]["inscricao_fim"] != depois[0]["inscricao_fim"]


class TestNormalizacao:
    @pytest.mark.parametrize(
        "entrada,esperado",
        [("São Paulo", "sao paulo"), ("  MINAS   GERAIS ", "minas gerais"), ("", "")],
    )
    def test_normalize_text(self, entrada, esperado):
        assert normalize_text(entrada) == esperado

    def test_canonical_link_remove_ruido(self):
        assert canonical_link("HTTPS://WWW.X.com/A/?b=1#c") == "x.com/a"

    def test_dedupe_preserva_ordem(self):
        itens = [{"fingerprint": "a"}, {"fingerprint": "b"}, {"fingerprint": "a"}]
        assert [i["fingerprint"] for i in dedupe(itens)] == ["a", "b"]
