from __future__ import annotations


# Memória da automação que não declara ``resources.memory_mb``. O Agent encerra tudo quando a árvore de processos passa
# do teto. A de tela e a de navegador não têm teto na prática (pedido do usuário, 21/12/2026): vai o maior que o Agent
# aceita. Quando o Chrome estava fechado e a automação o abriu, ele conta junto e nenhum teto menor serve.
MEMORIA_PADRAO_MB = 512
SEM_TETO_DE_MEMORIA_MB = 16_384


def memoria_da_versao(mode: str, declarada: object) -> tuple[int, int]:
    """(teto, memória livre que a máquina precisa ter), em MB. Falta memória livre: o job espera na fila. Na de tela e na
    de navegador, a declarada é só a memória livre; na de segundo plano, é também o teto."""
    livre = MEMORIA_PADRAO_MB
    if isinstance(declarada, int) and not isinstance(declarada, bool) and declarada > 0:
        livre = declarada
    return (max(SEM_TETO_DE_MEMORIA_MB, livre) if mode in ("interactive", "browser") else livre), livre


def required_pool_for_execution_mode(mode: str) -> str:
    if mode == "interactive":
        return "interactive"
    if mode == "browser":
        return "browser"
    return "background"
