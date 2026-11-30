from __future__ import annotations

import logging

# A Microsoft volta ao Portal com ``code`` e ``state`` na URL (login com conta Microsoft e publicação
# assinada, 27/11/2026). No log de acesso do uvicorn, desses caminhos fica só o caminho, sem a consulta.
CAMINHOS_SEM_CONSULTA_NO_LOG = ("/auth/microsoft/retorno", "/publicacao/microsoft/retorno")


class SemConsultaNoLogDeAcesso(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str) and "?" in args[2]:
            caminho = args[2].split("?", 1)[0]
            if caminho.endswith(CAMINHOS_SEM_CONSULTA_NO_LOG):
                record.args = (*args[:2], f"{caminho}?(omitido)", *args[3:])
        return True


def configure_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
    )
    acesso = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, SemConsultaNoLogDeAcesso) for f in acesso.filters):
        acesso.addFilter(SemConsultaNoLogDeAcesso())
