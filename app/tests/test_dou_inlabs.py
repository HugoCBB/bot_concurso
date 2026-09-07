"""Testes do transporte oficial do DOU (INLABS).

ATENCAO: o XML usado aqui e SINTETICO, montado a partir da documentacao do
formato -- nao foi capturado do INLABS, que exige cadastro. Estes testes provam
que o parser funciona sobre a estrutura ESPERADA; nao provam que e a estrutura
REAL. Rode verificar_formato() na primeira execucao com credenciais.
"""

import io
import zipfile

import pytest

from modules.sources.dou_inlabs import (
    CredenciaisAusentes,
    DouInlabsAdapter,
    ler_pacote,
    verificar_formato,
    xml_para_materia,
)

XML_CONCURSO = b"""<?xml version="1.0" encoding="UTF-8"?>
<article id="729649626" name="edital-n-45-pf" artType="Edital"
         pubDate="04/09/2026" pubName="DO3" numberPage="30"
         editionNumber="170" artCategory="Ministerio da Justica/Policia Federal">
  <body>
    <Identifica>EDITAL N 45 - PF - POLICIAL, DE 1 DE SETEMBRO DE 2026</Identifica>
    <Titulo>Concurso Publico</Titulo>
    <Texto>CONCURSO PUBLICO PARA PROVIMENTO DE VAGAS NOS CARGOS DE DELEGADO</Texto>
  </body>
</article>
"""

XML_NOTIFICACAO = b"""<?xml version="1.0" encoding="UTF-8"?>
<article id="111" name="edital-notificacao" artType="Edital de Notificacao"
         pubDate="04/09/2026" pubName="DO3" artCategory="Orgao X">
  <body>
    <Identifica>EDITAL DE NOTIFICACAO</Identifica>
    <Texto>Notifica o interessado do concurso publico anterior</Texto>
  </body>
</article>
"""


def zipar(*arquivos):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for i, conteudo in enumerate(arquivos):
            z.writestr(f"artigo_{i}.xml", conteudo)
        z.writestr("leia-me.txt", b"nao e xml")
    return buffer.getvalue()


class TestXmlParaMateria:
    def test_mapeia_para_as_chaves_do_classificador(self):
        materia = xml_para_materia(XML_CONCURSO)

        assert materia["artType"] == "Edital"
        assert materia["pubDate"] == "04/09/2026"
        assert "EDITAL N 45" in materia["title"]
        assert "PROVIMENTO DE VAGAS" in materia["content"]
        assert materia["urlTitle"] == "edital-n-45-pf"

    def test_o_dict_resultante_passa_pelo_classificador(self):
        from modules.sources.dou import e_concurso

        assert e_concurso(xml_para_materia(XML_CONCURSO))
        assert not e_concurso(xml_para_materia(XML_NOTIFICACAO))


class TestLerPacote:
    def test_le_so_os_xml_do_zip(self):
        materias = list(ler_pacote(zipar(XML_CONCURSO, XML_NOTIFICACAO)))
        assert len(materias) == 2

    def test_xml_invalido_nao_derruba_o_pacote(self):
        materias = list(ler_pacote(zipar(XML_CONCURSO, b"<quebrado")))
        assert len(materias) == 1


class TestVerificarFormato:
    def test_aponta_estrutura_ok(self):
        materias = list(ler_pacote(zipar(XML_CONCURSO)))
        relatorio = verificar_formato(materias)

        assert relatorio["ok"] is True
        assert relatorio["materias"] == 1

    def test_denuncia_campo_sempre_vazio(self):
        """O relatorio que diz o que ajustar quando o XML real diverge."""
        relatorio = verificar_formato([{"title": "", "content": "", "artType": "", "pubDate": ""}])

        assert relatorio["ok"] is False
        assert set(relatorio["campos_sempre_vazios"]) == {"title", "content", "artType", "pubDate"}

    def test_pacote_vazio(self):
        assert verificar_formato([])["ok"] is False


class TestCredenciais:
    def test_falha_explicita_sem_credenciais(self, monkeypatch):
        from modules.config.config import setting

        monkeypatch.setattr(setting, "inlabs_email", None)
        monkeypatch.setattr(setting, "inlabs_password", None)

        with pytest.raises(CredenciaisAusentes, match="inlabs.in.gov.br"):
            DouInlabsAdapter()._sessao()

    def test_com_credenciais_cria_a_sessao(self, monkeypatch):
        from modules.config.config import setting

        monkeypatch.setattr(setting, "inlabs_email", "a@b.com")
        monkeypatch.setattr(setting, "inlabs_password", "x")

        cliente = DouInlabsAdapter()._sessao()
        assert cliente.headers["User-Agent"].startswith("BotConcurso/")


def test_adapter_esta_registrado():
    from modules.sources.base import SOURCES, get_adapter

    assert "dou" in SOURCES
    assert isinstance(get_adapter("dou"), DouInlabsAdapter)


def test_fonte_desconhecida_falha_claro():
    from modules.sources.base import get_adapter

    with pytest.raises(KeyError, match="Fonte desconhecida"):
        get_adapter("nao-existe")
