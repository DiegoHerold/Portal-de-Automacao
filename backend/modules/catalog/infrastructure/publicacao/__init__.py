"""Publicação assinada: o cofre real (Azure Key Vault por REST) e a montagem do caso de uso com as peças
reais. Os testes trocam ``montar_cofre`` por um dublê com uma chave ECDSA local; nenhum teste chama
vault.azure.net."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.storage import get_package_storage
from modules.catalog.application.dto import ActorDTO
from modules.catalog.application.publicacao import CofreDeChaves, ConfigDaPublicacao, PublicacaoAssinada
from modules.catalog.application.runtimes import RuntimesDoProjeto
from modules.catalog.infrastructure.publicacao.chave_do_portal import montar_chave_do_portal
from modules.catalog.infrastructure.publicacao.key_vault import KeyVaultRest


def montar_cofre(settings: Any) -> CofreDeChaves:
    return KeyVaultRest(settings.publicacao_keyvault_url)


def config_da_publicacao(settings: Any) -> ConfigDaPublicacao:
    return ConfigDaPublicacao(ativa=settings.publicacao_ativa, faltando=tuple(settings.publicacao_faltando),
                              cofre=settings.publicacao_keyvault_url.strip(), chave_agent=settings.publicacao_chave_agent.strip(),
                              chave_conteudo=settings.publicacao_chave_conteudo.strip())


def _ler_pacote(settings: Any) -> Callable[[str, str], Path | bytes]:
    armazenamento = get_package_storage()

    def ler(bucket: str, object_key: str) -> Path | bytes:
        if settings.storage_backend == "s3":
            return armazenamento.read_bytes(bucket, object_key)
        caminho = armazenamento.open_local_path(bucket, object_key)
        if not caminho.is_file():
            raise FileNotFoundError(object_key)
        return caminho

    return ler


def montar_publicacao(db: Session, *, com_cofre: bool = False) -> PublicacaoAssinada:
    """O caso de uso com o banco, o armazenamento, a publicação de versões do Catalog e (``com_cofre``,
    só na volta da Microsoft) o Key Vault."""
    from modules.catalog.application.use_cases import PublishAutomationVersion
    from modules.catalog.infrastructure.adapters import build_catalog_adapters
    from modules.catalog.infrastructure.repositories.sqlalchemy_publicacao import SqlAlchemyPublicacao

    settings = get_settings()
    adapters = build_catalog_adapters(db)
    publicar_versao = PublishAutomationVersion(adapters.catalog, adapters.audit, adapters.outbox, adapters.transaction)

    def publicar(automation_id: int, version_id: int, user_id: int) -> Any:
        return publicar_versao.execute(automation_id, version_id, ActorDTO(actor_type="user", actor_id=str(user_id), actor_email=None))

    return PublicacaoAssinada(
        SqlAlchemyPublicacao(db), adapters.audit, config_da_publicacao(settings),
        cofre=montar_cofre(settings) if com_cofre and settings.publicacao_ativa else None,
        ler_pacote=_ler_pacote(settings), conferir_publicavel=publicar_versao.conferir, publicar=publicar,
        transacao=adapters.transaction, conferir_python=lambda versao: montar_runtimes(db).conferir("python", versao).valido,
        chave_do_portal=montar_chave_do_portal(str(settings.pasta_da_chave_do_portal)),
        declaracoes_locais=lambda: _declaracoes_locais(settings))


def _declaracoes_locais(settings: Any) -> list[bytes]:
    """Os ``declaracao*.json`` da pasta da chave e de ``local/`` (e das pastas logo abaixo dela), na raiz do repositório:
    é onde quem configura o servidor deixa o arquivo; o Portal recebe sozinho, sem pedir na tela."""
    if not settings.publicacao_procurar_declaracao_local:
        return []
    raiz_local = Path(__file__).resolve().parents[5] / "local"
    pastas = [Path(settings.pasta_da_chave_do_portal), raiz_local]
    if raiz_local.is_dir():
        pastas += sorted(p for p in raiz_local.iterdir() if p.is_dir())
    vistos: list[bytes] = []
    for pasta in pastas:
        try:
            for arquivo in sorted(pasta.glob("declaracao*.json")):
                if arquivo.is_file() and arquivo.stat().st_size <= 64 * 1024:
                    vistos.append(arquivo.read_bytes())
        except OSError:
            continue
    return vistos


def conferencia_da_publicacao(db: Session) -> Callable[[int], str | None]:
    """Para a fila e a oferta (Dispatch): ``None`` se a versão pode ir ao Agent; senão, o código. A
    declaração é conferida uma vez por chamada a esta fábrica; cada versão, uma vez."""
    publicacao = montar_publicacao(db)
    vistas: dict[int, str | None] = {}

    def conferir(version_id: int) -> str | None:
        if version_id not in vistas:
            vistas[version_id] = publicacao.conferir_versao(int(version_id))
        return vistas[version_id]

    return conferir


__all__ = ["KeyVaultRest", "conferencia_da_publicacao", "config_da_publicacao", "montar_cofre", "montar_publicacao"]


def montar_runtimes(db: Session) -> RuntimesDoProjeto:
    """Os runtimes do projeto (Fase 5), conferidos com a declaração vigente do banco."""
    return RuntimesDoProjeto(Path(get_settings().pasta_dos_runtimes), declaracao=montar_publicacao(db).declaracao_e_sequencia)
