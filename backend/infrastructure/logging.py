from __future__ import annotations

import logging

# A Microsoft volta ao Portal com ``code`` e ``state`` na URL (login com conta Microsoft e publicação
# assinada, 27/11/2026). No log de acesso do uvicorn, desses caminhos fica só o caminho, sem a consulta.
CAMINHOS_SEM_CONSULTA_NO_LOG = ("/auth/microsoft/retorno", "/publicacao/microsoft/retorno")
# Em INFO o httpx escreve o endereço inteiro de cada pedido, e o GitHub redireciona o download do repositório para o
# codeload com ``?token=...`` no endereço (10/12/2026). Destes, só avisos e erros vão para o log (API, worker e beat).
SEM_ENDERECOS_NO_LOG = ("httpx", "httpcore")


class SemConsultaNoLogDeAcesso(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) and "?" in args[2]:
            caminho = args[2].split("?", 1)[0]
            if caminho.endswith(CAMINHOS_SEM_CONSULTA_NO_LOG):
                record.args = (*args[:2], f"{caminho}?(omitido)", *args[3:])
        return True


def sem_enderecos_no_log() -> None:
    for nome in SEM_ENDERECOS_NO_LOG:
        logging.getLogger(nome).setLevel(logging.WARNING)


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    acesso = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SemConsultaNoLogDeAcesso) for f in acesso.filters):
        acesso.addFilter(SemConsultaNoLogDeAcesso())
    sem_enderecos_no_log()
