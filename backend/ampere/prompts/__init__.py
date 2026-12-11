"""Tudo que um modelo de linguagem lê: um arquivo markdown por prompt, com nome e versão.

O texto usa chaves duplas (`{{variavel}}`) que `renderizar` substitui; esquecer uma variável
é erro na hora, não um `{{contexto}}` vazando para o modelo. Nome, versão e origem vão como
metadata do trace no Langfuse, para saber qual prompt produziu cada resposta.

Com o Langfuse configurado, o texto em produção vem do Prompt Management dele (rótulo
`production`), onde cada edição vira uma versão nova; o arquivo daqui é o fallback, usado
quando o Langfuse está fora do ar ou devolve um prompt incompatível (ver docs/adr/0011).
Quem busca no Langfuse é o adaptador dele, registrado com `usar_fonte`.

Esta pasta é conteúdo, não lógica: qualquer conceito pode ler dela e ela não importa de
ninguém (ver docs/adr/0005).
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import frontmatter

PASTA = Path(__file__).parent
NOMES = (
    "gerar_resposta",
    "agente",
    "resumir_conversa",
    "resumir_ticket",
    "extrair_memorias",
    "self_querying",
    "juiz_fidelidade",
    "juiz_relevancia",
    "juiz_resolucao",
)
VARIAVEL = re.compile(r"\{\{(\w+)\}\}")


@dataclass(frozen=True)
class Prompt:
    nome: str
    versao: str
    texto: str
    origem: str = "arquivo"
    # O objeto do prompt no Langfuse, que liga a geração à versão no trace (nunca é gravado).
    referencia: Any = field(default=None, compare=False, repr=False)

    @property
    def variaveis(self) -> frozenset[str]:
        return frozenset(VARIAVEL.findall(self.texto))

    def renderizar(self, **valores: str) -> str:
        """Substitui todas as variáveis; falta ou sobra de variável é erro de programação."""
        faltando = self.variaveis - valores.keys()
        sobrando = valores.keys() - self.variaveis
        if faltando or sobrando:
            raise ValueError(
                f"Prompt {self.nome}: faltando {sorted(faltando)}, sobrando {sorted(sobrando)}"
            )
        return VARIAVEL.sub(lambda m: valores[m.group(1)] or "", self.texto)

    def metadata(self) -> dict[str, Any]:
        meta: dict[str, Any] = {
            "prompt_nome": self.nome,
            "prompt_versao": self.versao,
            "prompt_origem": self.origem,
        }
        if self.referencia is not None:
            meta["langfuse_prompt"] = self.referencia
        return meta


# Recebe o prompt do arquivo e devolve o que deve ir ao modelo (o do Langfuse ou o próprio).
FonteDePrompts = Callable[[Prompt], Prompt]
_fonte: FonteDePrompts | None = None


def usar_fonte(fonte: FonteDePrompts | None) -> None:
    """Liga (ou desliga, com None) a fonte externa dos prompts."""
    global _fonte
    _fonte = fonte


@cache
def prompt_do_arquivo(nome: str) -> Prompt:
    caminho = PASTA / f"{nome}.md"
    if not caminho.exists():
        raise FileNotFoundError(f"Prompt não encontrado: {caminho}")
    post = frontmatter.load(caminho)
    return Prompt(nome=str(post["nome"]), versao=str(post["versao"]), texto=post.content.strip())


def carregar_prompt(nome: str) -> Prompt:
    """O prompt da fonte externa, se houver uma ligada; o do arquivo, se ela falhar."""
    local = prompt_do_arquivo(nome)
    if _fonte is None:
        return local
    try:
        return _fonte(local)
    except Exception:
        return local
