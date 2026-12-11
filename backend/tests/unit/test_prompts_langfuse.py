"""Prompts no Langfuse: o rótulo production quando ele responde, o arquivo quando falha."""

from dataclasses import dataclass

import pytest

from ampere.observabilidade.langfuse import PromptsDoLangfuse
from ampere.prompts import carregar_prompt, prompt_do_arquivo, usar_fonte


@dataclass
class PromptRemoto:
    prompt: str
    version: int
    is_fallback: bool = False


class LangfuseFalso:
    def __init__(self, *, texto=None, versao=3, erro=None, fora_do_ar=False):
        self.texto, self.versao, self.erro, self.fora_do_ar = texto, versao, erro, fora_do_ar
        self.chamadas = []

    def get_prompt(self, nome, **kwargs):
        self.chamadas.append((nome, kwargs))
        if self.erro:
            raise self.erro
        if self.fora_do_ar:
            return PromptRemoto(kwargs["fallback"], 0, is_fallback=True)
        return PromptRemoto(self.texto, self.versao)


@pytest.fixture(autouse=True)
def sem_fonte_depois():
    yield
    usar_fonte(None)


def test_usa_o_prompt_do_langfuse_e_liga_a_versao_ao_trace():
    local = prompt_do_arquivo("gerar_resposta")
    langfuse = LangfuseFalso(texto=local.texto + "\nSeja breve.")

    prompt = PromptsDoLangfuse(langfuse)(local)

    assert prompt.origem == "langfuse"
    assert prompt.versao == "langfuse-v3"
    assert prompt.texto.endswith("Seja breve.")
    assert prompt.metadata()["langfuse_prompt"].version == 3
    nome, kwargs = langfuse.chamadas[0]
    assert nome == "gerar_resposta"
    assert kwargs["label"] == "production"
    assert kwargs["fallback"] == local.texto


def test_erro_do_langfuse_cai_no_arquivo_e_pausa_so_aquele_prompt():
    local = prompt_do_arquivo("agente")
    langfuse = LangfuseFalso(erro=TimeoutError("sem rede"))
    fonte = PromptsDoLangfuse(langfuse, pausa_s=60)

    assert fonte(local) is local
    assert fonte(local) is local
    assert len(langfuse.chamadas) == 1

    outro = prompt_do_arquivo("gerar_resposta")
    fonte(outro)
    assert len(langfuse.chamadas) == 2


def test_langfuse_fora_do_ar_devolve_o_arquivo():
    local = prompt_do_arquivo("agente")

    assert PromptsDoLangfuse(LangfuseFalso(fora_do_ar=True))(local) is local


def test_prompt_editado_com_variavel_diferente_e_recusado():
    local = prompt_do_arquivo("gerar_resposta")
    sem_contexto = local.texto.replace("{{contexto}}", "")

    assert PromptsDoLangfuse(LangfuseFalso(texto=sem_contexto))(local) is local


def test_carregar_prompt_usa_a_fonte_ligada_e_o_arquivo_sem_ela():
    local = prompt_do_arquivo("resumir_ticket")
    usar_fonte(PromptsDoLangfuse(LangfuseFalso(texto=local.texto, versao=7)))

    assert carregar_prompt("resumir_ticket").versao == "langfuse-v7"

    usar_fonte(None)
    assert carregar_prompt("resumir_ticket") == local


def test_fonte_que_explode_nao_derruba_o_carregamento():
    def quebrada(_prompt):
        raise RuntimeError("bug na fonte")

    usar_fonte(quebrada)

    assert carregar_prompt("agente").origem == "arquivo"


def test_callback_registra_o_prompt_no_pai_da_chamada_ao_modelo():
    from uuid import uuid4

    from ampere.observabilidade.langfuse import _classe_do_callback

    classe = _classe_do_callback()
    callback = classe.__new__(classe)
    callback._prompt_to_parent_run_map = {}
    pai, prompt = uuid4(), PromptRemoto("texto", 2)

    callback._registrar_prompt(pai, {"langfuse_prompt": prompt})
    callback._registrar_prompt(None, {"langfuse_prompt": prompt})
    callback._registrar_prompt(uuid4(), {"prompt_nome": "agente"})

    assert callback._prompt_to_parent_run_map == {pai: prompt}
