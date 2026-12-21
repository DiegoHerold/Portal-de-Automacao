from __future__ import annotations


# Teto de memória da automação que não declara ``resources.memory_mb``: o Agent encerra tudo quando a árvore de
# processos passa dele. A de tela e a de navegador controlam um navegador ou um programa: 512 MB não bastam.
MEMORIA_PADRAO_MB = 512
MEMORIA_PADRAO_COM_JANELA_MB = 2048


def memoria_da_versao(mode: str, declarada: object) -> tuple[int, int]:
    """(teto, memória livre que a máquina precisa ter), em MB. Declarada: vale para os dois. Sem declarar, o teto maior
    da automação de tela não deixa de fora uma máquina que antes a recebia."""
    if isinstance(declarada, int) and not isinstance(declarada, bool) and declarada > 0:
        return declarada, declarada
    return (MEMORIA_PADRAO_COM_JANELA_MB if mode in ("interactive", "browser") else MEMORIA_PADRAO_MB), MEMORIA_PADRAO_MB


def required_pool_for_execution_mode(mode: str) -> str:
    if mode == "interactive":
        return "interactive"
    if mode == "browser":
        return "browser"
    return "background"
