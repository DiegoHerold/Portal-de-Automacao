"""O empacotador do SDK e o Portal concordam sobre os limites do pacote.

O mesmo ``portal_automacoes.pacote`` monta o pacote no PC (``portal-automacoes pacote``) e no Portal (rascunhos de
publicação). Se o SDK aceitar o que o validador do Portal recusa, a pessoa só descobre depois de enviar tudo.
"""

from __future__ import annotations

from modules.catalog.infrastructure.package_validation import zip_validator
from modules.shared.infrastructure import sdk


def test_limites_do_sdk_sao_os_do_portal() -> None:
    pacote = sdk.pacote()

    assert pacote.LIMITE_DE_ARQUIVOS == zip_validator.MAX_FILES
    assert pacote.LIMITE_DO_ARQUIVO_NO_PORTAL == zip_validator.MAX_FILE_SIZE_BYTES
    assert pacote.LIMITE_DO_ARQUIVO < pacote.LIMITE_DO_ARQUIVO_NO_PORTAL


def test_pacote_do_sdk_passa_no_validador_do_portal(tmp_path) -> None:
    from portal_automacoes.modelo import criar

    pacote = sdk.pacote()
    raiz = tmp_path / "exemplo"
    criar(raiz, nome="Exemplo", python="3.12.10")
    plano = pacote.planejar(raiz)
    assert plano.ok, [p.mensagem for p in plano.pendencias]

    montado = pacote.montar(plano, raiz, tmp_path / "pacote.zip")
    resultado = zip_validator.ZipPackageValidator().validate_zip_package(montado.caminho,
                                                                         max_size_bytes=pacote.LIMITE_DO_PACOTE)

    assert resultado["issues"] == [], resultado["issues"]
