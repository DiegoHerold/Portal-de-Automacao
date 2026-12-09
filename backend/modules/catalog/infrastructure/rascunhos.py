"""Publicação por rascunho (Fase 2, 09/12/2026): do repositório ou da pasta até a versão imutável.

Um repositório é uma automação: o ``automation.yaml`` fica na raiz. Os dois caminhos usam o mesmo empacotador do SDK
(``portal_automacoes.pacote``), o mesmo validador e as mesmas conferências do Portal:

- **GitHub**: o Portal resolve o ramo, a tag ou o commit no commit exato, baixa o ``tar.gz`` daquele commit (o Agent
  nunca fala com o GitHub), extrai com cuidado e monta o relatório e o pacote.
- **Pasta local**: o navegador manda só a lista de arquivos (caminho e tamanho) e o texto dos arquivos de regra; o
  Portal decide o que entra; o navegador compacta só esses arquivos e envia em partes (retoma de onde parou); o Portal
  confere que chegou exatamente o que foi aprovado, e segue como no GitHub.

O relatório diz o que entra, o que fica fora e por quê, os maiores arquivos, os sensíveis e as pendências (com
arquivo, linha, gravidade, impacto e correção). Publicar cria a versão com o pacote guardado uma vez só, por conteúdo
(``conteudo/<sha>.zip``), e nunca troca o pacote de uma versão existente. Nada aqui executa o código da automação.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import shutil
import tarfile
import zipfile
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.github.client import GithubApiError
from infrastructure.storage import get_package_storage
from modules.catalog.infrastructure import github_conexao
from modules.catalog.infrastructure.orm.models import (
    AutomationPackageRecord,
    GithubIntegrationRecord,
    RascunhoDePublicacaoRecord,
)
from modules.catalog.infrastructure.package_validation.zip_validator import (
    ENTRYPOINT_ALLOWED_EXTENSIONS,
    FORBIDDEN_EXTENSIONS,
    ZipPackageValidator,
)
from modules.governance.infrastructure.limites import ler_limite_em_bytes
from modules.shared.infrastructure import sdk

AGUARDANDO_ENVIO = "aguardando_envio"
ENVIANDO = "enviando"
PRONTO = "pronto"
COM_PENDENCIAS = "com_pendencias"
PUBLICADO = "publicado"
DESCARTADO = "descartado"
ABERTOS = {AGUARDANDO_ENVIO, ENVIANDO, PRONTO, COM_PENDENCIAS}

NOME_NO_GITHUB = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")
REFERENCIA = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")
SHA = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
TIPOS_DE_REFERENCIA = {"ramo", "tag", "commit"}
MAXIMO_DE_ENTRADAS_NA_LISTA = 300_000
MAXIMO_DO_TEXTO_DE_REGRA = 1024 * 1024
MAXIMO_DE_MEMBROS_NO_TAR = 200_000
MAXIMO_NA_LISTA_DO_RELATORIO = 2_000
PARTE_MAXIMA = 16 * 1024 * 1024


class RascunhoInvalido(ValueError):
    def __init__(self, mensagem: str, status: int = 422) -> None:
        super().__init__(mensagem)
        self.status = status


class EnvioForaDeOrdem(ValueError):
    def __init__(self, recebido: int) -> None:
        super().__init__(f"O Portal já tem {recebido} bytes: continue dali.")
        self.recebido = recebido


class Rascunhos:
    def __init__(self, db: Session, agora: Callable[[], datetime] | None = None) -> None:
        self.db = db
        self.settings = get_settings()
        self._agora = agora or (lambda: datetime.now(UTC))
        self.base = Path(self.settings.publicacao_rascunhos_path)

    # -- consulta ---------------------------------------------------------------------------------------------------
    def ver(self, rascunho_id: str) -> RascunhoDePublicacaoRecord:
        registro = self.db.get(RascunhoDePublicacaoRecord, str(rascunho_id)[:40])
        if registro is None:
            raise LookupError("Rascunho não encontrado.")
        return registro

    def pasta(self, registro: RascunhoDePublicacaoRecord) -> Path:
        return self.base / registro.id

    # -- GitHub -----------------------------------------------------------------------------------------------------
    def do_github(self, user_id: int | None, integration_id: int, dono: str, repositorio: str, referencia: str,
                  tipo: str) -> RascunhoDePublicacaoRecord:
        if not (NOME_NO_GITHUB.match(dono or "") and NOME_NO_GITHUB.match(repositorio or "")):
            raise RascunhoInvalido("Repositório inválido.")
        if tipo not in TIPOS_DE_REFERENCIA or not REFERENCIA.match(referencia or "") or ".." in referencia:
            raise RascunhoInvalido("Escolha um ramo, uma tag ou um commit válido.")
        if tipo == "commit" and not SHA.match(referencia.lower()):
            raise RascunhoInvalido("Commit inválido: use o hash completo (40 caracteres).")
        try:
            client, credencial = github_conexao.abrir(self.db, integration_id)
        except LookupError as exc:
            raise RascunhoInvalido("Conexão do GitHub não encontrada.", 404) from exc
        except github_conexao.ConexaoDesativada as exc:
            raise RascunhoInvalido(str(exc), 409) from exc
        registro = self._novo("github", user_id)
        registro.integration_id = integration_id
        registro.repositorio = f"{dono}/{repositorio}"
        registro.referencia, registro.tipo_de_referencia = referencia, tipo
        pasta = self.pasta(registro)
        try:
            commit = client.get_latest_commit_sha(credencial, dono, repositorio, referencia)
            if not SHA.match(str(commit)):
                raise RascunhoInvalido("O GitHub não devolveu um commit.", 502)
            registro.commit_sha = commit
            pasta.mkdir(parents=True, exist_ok=False)
            tarball = pasta / "fonte.tar.gz"
            client.download_tarball(credencial, dono, repositorio, commit, tarball,
                                    self.settings.github_tarball_max_mb * 1024 * 1024)
            avisos = _extrair_tar(tarball, pasta / "arquivos", self.settings.github_extraido_max_mb * 1024 * 1024)
            tarball.unlink()
        except GithubApiError as exc:
            self._apagar_pasta(registro)
            mensagem = {404: "O token não vê este repositório ou esta referência (confira no GitHub os repositórios "
                             "do token).", 401: "O GitHub recusou o token: troque-o em Configurações > Integrações.",
                        413: str(exc)}.get(exc.status_code, f"O GitHub respondeu {exc.status_code}.")
            raise RascunhoInvalido(mensagem, 413 if exc.status_code == 413 else 502 if exc.status_code >= 500 else 422) \
                from exc
        except RascunhoInvalido:
            self._apagar_pasta(registro)
            raise
        finally:
            client.close()
        origem = {"tipo": "github", "repositorio": registro.repositorio, "referencia": referencia,
                  "tipo_de_referencia": tipo, "commit": registro.commit_sha}
        self._preparar(registro, pasta / "arquivos", origem, avisos)
        return registro

    # -- pasta local ------------------------------------------------------------------------------------------------
    def da_pasta(self, user_id: int | None, nome_da_pasta: str, arquivos: list[dict[str, Any]],
                 textos: dict[str, str]) -> RascunhoDePublicacaoRecord:
        pacote = sdk.pacote()
        if not isinstance(arquivos, list) or not arquivos:
            raise RascunhoInvalido("A pasta está vazia.")
        if len(arquivos) > MAXIMO_DE_ENTRADAS_NA_LISTA:
            raise RascunhoInvalido("A pasta tem arquivos demais para uma automação.")
        lista = []
        for item in arquivos:
            try:
                caminho, tamanho = str(item["caminho"]), int(item["tamanho"])
                quantos = int(item.get("quantos") or 1)
            except (KeyError, TypeError, ValueError) as exc:
                raise RascunhoInvalido("Lista de arquivos inválida.") from exc
            if tamanho < 0 or quantos < 1 or len(caminho) > 1024:
                raise RascunhoInvalido("Lista de arquivos inválida.")
            lista.append(pacote.Arquivo(caminho, tamanho, quantos))
        textos_ok: dict[str, str] = {}
        for caminho, texto in (textos or {}).items():
            nome = PurePosixPath(str(caminho)).name
            if not isinstance(texto, str) or len(texto) > MAXIMO_DO_TEXTO_DE_REGRA:
                raise RascunhoInvalido(f"O texto de {caminho} é grande demais.")
            if nome in pacote.ARQUIVOS_DE_REGRA or caminho in pacote.TEXTOS_DA_RAIZ:
                textos_ok[str(caminho)] = texto
        plano = pacote.decidir(lista, textos_ok, limite_do_pacote=self._limite())
        registro = self._novo("pasta", user_id)
        registro.nome_da_pasta = " ".join(str(nome_da_pasta or "").split())[:255] or None
        registro.arquivos = [{"caminho": a.caminho, "tamanho": a.tamanho} for a in plano.incluidos]
        pendencias = [*plano.pendencias, *_extensoes(plano, textos_ok)]
        registro.plano = self._relatorio(plano, pendencias, None)
        self._identificar(registro, plano.automacao)
        registro.situacao = AGUARDANDO_ENVIO if registro.plano["ok"] else COM_PENDENCIAS
        self.db.flush()
        return registro

    def iniciar_envio(self, rascunho_id: str, tamanho: int, sha256: str) -> RascunhoDePublicacaoRecord:
        registro = self._aberto(rascunho_id)
        if registro.origem != "pasta" or registro.situacao not in (AGUARDANDO_ENVIO, ENVIANDO):
            raise RascunhoInvalido("Este rascunho não espera envio.", 409)
        sha256 = str(sha256 or "").lower()
        if not re.fullmatch(r"[0-9a-f]{64}", sha256) or not isinstance(tamanho, int) or tamanho <= 0:
            raise RascunhoInvalido("Informe o tamanho e o SHA-256 do pacote.")
        arquivos = registro.arquivos or []
        # ZIP sem compressão: o conteúdo mais os cabeçalhos de cada arquivo (com folga).
        maximo = sum(a["tamanho"] for a in arquivos) + sum(200 + 3 * len(a["caminho"].encode()) for a in arquivos) + 65_536
        if tamanho > maximo:
            raise RascunhoInvalido("O pacote é maior que os arquivos aprovados.")
        envio = self.pasta(registro) / "envio.zip"
        if registro.envio_sha256 != sha256 or registro.envio_tamanho != tamanho or not envio.exists():
            envio.parent.mkdir(parents=True, exist_ok=True)
            envio.write_bytes(b"")
            registro.envio_recebido = 0
        registro.envio_sha256, registro.envio_tamanho = sha256, tamanho
        registro.situacao = ENVIANDO
        self._tocar(registro)
        return registro

    def receber_parte(self, rascunho_id: str, inicio: int, partes: Iterable[bytes]) -> RascunhoDePublicacaoRecord:
        registro = self._aberto(rascunho_id)
        if registro.situacao != ENVIANDO or registro.envio_tamanho is None:
            raise RascunhoInvalido("Comece o envio antes de mandar as partes.", 409)
        if inicio != registro.envio_recebido:
            raise EnvioForaDeOrdem(registro.envio_recebido)
        envio = self.pasta(registro) / "envio.zip"
        if not envio.exists() or envio.stat().st_size != registro.envio_recebido:
            registro.envio_recebido = 0
            envio.write_bytes(b"")
            raise EnvioForaDeOrdem(0)
        recebido = 0
        with envio.open("ab") as saida:
            for bloco in partes:
                recebido += len(bloco)
                if recebido > PARTE_MAXIMA or registro.envio_recebido + recebido > registro.envio_tamanho:
                    saida.truncate(registro.envio_recebido)
                    raise RascunhoInvalido("A parte passou do tamanho combinado.", 413)
                saida.write(bloco)
        registro.envio_recebido += recebido
        self._tocar(registro)
        return registro

    def concluir_envio(self, rascunho_id: str) -> RascunhoDePublicacaoRecord:
        registro = self._aberto(rascunho_id)
        if registro.situacao != ENVIANDO:
            raise RascunhoInvalido("Não há envio em andamento.", 409)
        envio = self.pasta(registro) / "envio.zip"
        if registro.envio_recebido != registro.envio_tamanho:
            raise RascunhoInvalido(f"Faltam {registro.envio_tamanho - registro.envio_recebido} bytes.", 409)
        if _sha256(envio) != registro.envio_sha256:
            registro.envio_recebido = 0
            envio.write_bytes(b"")
            self._tocar(registro)
            raise RascunhoInvalido("O pacote chegou diferente do que o navegador montou: envie de novo.", 409)
        destino = self.pasta(registro) / "arquivos"
        shutil.rmtree(destino, ignore_errors=True)
        try:
            _extrair_zip_aprovado(envio, destino, {a["caminho"]: a["tamanho"] for a in registro.arquivos or []})
        except RascunhoInvalido:
            shutil.rmtree(destino, ignore_errors=True)
            registro.envio_recebido = 0
            envio.write_bytes(b"")
            self._tocar(registro)
            raise
        envio.unlink()
        origem = {"tipo": "pasta", "pasta": registro.nome_da_pasta}
        self._preparar(registro, destino, origem, [], anterior=registro.plano)
        return registro

    # -- publicar ---------------------------------------------------------------------------------------------------
    def publicar(self, rascunho_id: str, actor: Any, category_id: int | None) -> dict[str, Any]:
        from modules.catalog.application.use_cases import ConfirmStagedAutomationImport
        from modules.catalog.infrastructure.adapters import build_catalog_adapters

        registro = self._aberto(rascunho_id)
        if registro.situacao != PRONTO:
            raise RascunhoInvalido("O pacote ainda não está pronto para publicar.", 409)
        relatorio = registro.plano or {}
        existente = relatorio.get("versao_existente")
        if existente and existente.get("mesmo_conteudo"):
            self._fechar(registro, PUBLICADO, existente["id"])
            return {"automation_version_id": existente["id"], "ja_existia": True}
        pasta = self.pasta(registro)
        pacote_zip = pasta / "pacote.zip"
        if not pacote_zip.exists() or _sha256(pacote_zip) != registro.pacote_sha256:
            raise RascunhoInvalido("O pacote do rascunho sumiu ou mudou: prepare de novo.", 409)
        manifesto = (pasta / "arquivos" / "automation.yaml").read_text(encoding="utf-8")
        publicacao = json.loads((pasta / "publicacao.json").read_text(encoding="utf-8"))
        bucket = self.settings.packages_bucket_name
        chave = f"conteudo/{registro.pacote_sha256[:2]}/{registro.pacote_sha256}.zip"
        objeto_existente = self._objeto_guardado(bucket, chave)
        storage = get_package_storage()
        if objeto_existente is None and not storage.exists(bucket, chave):
            storage.put(bucket, chave, pacote_zip)
        staged: dict[str, Any] = {
            "source_type": "github" if registro.origem == "github" else "manual_upload",
            "raw_manifest_yaml": manifesto,
            "package": {"bucket": bucket, "object_key": chave, "size": registro.pacote_tamanho,
                        "sha256": registro.pacote_sha256, "application_type": "source", "application_path": ".",
                        "stored_object_id": objeto_existente},
            "commit_sha": registro.commit_sha,
            "automation_path": "" if registro.origem == "github" else None,
            "manifest_path": "automation.yaml",
        }
        if registro.origem == "github":
            dono, nome = (registro.repositorio or "/").split("/", 1)
            staged["github"] = {"integration_id": registro.integration_id, "owner": dono, "repository": nome,
                                "branch": registro.referencia if registro.tipo_de_referencia == "ramo" else None,
                                "workspace_path": None}
        else:
            staged["upload"] = {"original_filename": registro.nome_da_pasta, "source_sha256": registro.envio_sha256}
        adapters = build_catalog_adapters(self.db)
        versao = ConfirmStagedAutomationImport(adapters.catalog, adapters.stored_objects, adapters.audit,
                                               adapters.outbox, adapters.transaction).execute(staged, actor, category_id)
        pacote_registro = self.db.scalar(select(AutomationPackageRecord).where(
            AutomationPackageRecord.automation_version_id == versao.id))
        if pacote_registro is not None:
            publicacao["origem"]["publicado_por"] = actor.actor_email
            pacote_registro.conteudo_sha256 = registro.conteudo_sha256
            pacote_registro.manifesto_de_publicacao = publicacao
        if registro.tipo_de_referencia == "tag":
            from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as AutomationVersion

            linha = self.db.get(AutomationVersion, versao.id)
            if linha is not None:
                linha.source_tag = registro.referencia[:200]
        self._fechar(registro, PUBLICADO, versao.id)
        return {"automation_version_id": versao.id, "automation_id": versao.automation_id, "ja_existia": False}

    def descartar(self, rascunho_id: str) -> None:
        registro = self.ver(rascunho_id)
        if registro.situacao in ABERTOS:
            self._fechar(registro, DESCARTADO, None)

    def limpar(self, corte: datetime, lote: int) -> int:
        """Apaga os rascunhos (e a pasta de cada um) mais antigos que o corte: publicados, descartados ou vencidos."""
        registros = self.db.scalars(select(RascunhoDePublicacaoRecord).where(
            RascunhoDePublicacaoRecord.criado_em < corte).order_by(RascunhoDePublicacaoRecord.criado_em).limit(lote)).all()
        for registro in registros:
            self._apagar_pasta(registro)
            self.db.delete(registro)
        agora = self._agora()
        vencidos = self.db.scalars(select(RascunhoDePublicacaoRecord).where(
            RascunhoDePublicacaoRecord.expira_em < agora,
            RascunhoDePublicacaoRecord.situacao.in_(sorted(ABERTOS))).limit(lote)).all()
        for registro in vencidos:  # vencido: some a pasta (o espaço), fica o registro até o prazo da limpeza
            self._fechar(registro, DESCARTADO, None, erro="venceu sem publicar")
        self.db.flush()
        return len(registros)

    # -- partes -----------------------------------------------------------------------------------------------------
    def _novo(self, origem: str, user_id: int | None) -> RascunhoDePublicacaoRecord:
        agora = self._agora()
        registro = RascunhoDePublicacaoRecord(
            id=f"rpb_{secrets.token_hex(12)}", origem=origem, situacao=AGUARDANDO_ENVIO, criado_por=user_id,
            criado_em=agora, atualizado_em=agora, envio_recebido=0,
            expira_em=agora + timedelta(hours=self.settings.publicacao_rascunho_horas))
        self.db.add(registro)
        self.db.flush()
        return registro

    def _aberto(self, rascunho_id: str) -> RascunhoDePublicacaoRecord:
        registro = self.ver(rascunho_id)
        if registro.situacao not in ABERTOS:
            raise RascunhoInvalido("Este rascunho já foi publicado ou descartado.", 409)
        if registro.expira_em <= self._agora():
            self._fechar(registro, DESCARTADO, None, erro="venceu sem publicar")
            raise RascunhoInvalido("O rascunho venceu: comece de novo.", 410)
        return registro

    def _tocar(self, registro: RascunhoDePublicacaoRecord) -> None:
        registro.atualizado_em = self._agora()
        self.db.flush()

    def _fechar(self, registro: RascunhoDePublicacaoRecord, situacao: str, versao_id: int | None,
                erro: str | None = None) -> None:
        registro.situacao = situacao
        registro.automation_version_id = versao_id
        registro.erro = erro
        self._apagar_pasta(registro)
        self._tocar(registro)

    def _apagar_pasta(self, registro: RascunhoDePublicacaoRecord) -> None:
        pasta = self.pasta(registro)
        if pasta.resolve().parent == self.base.resolve():
            shutil.rmtree(pasta, ignore_errors=True)

    def _limite(self) -> int:
        try:
            return ler_limite_em_bytes(self.db, "package.max_size_mb")
        except Exception:  # noqa: BLE001 - sem o catálogo de limites (testes de unidade), vale o do SDK
            return sdk.pacote().LIMITE_DO_PACOTE

    def _identificar(self, registro: RascunhoDePublicacaoRecord, automacao: dict[str, Any]) -> None:
        registro.chave = str(automacao.get("id"))[:160] if automacao.get("id") else None
        registro.versao = str(automacao.get("version"))[:60] if automacao.get("version") else None

    def _preparar(self, registro: RascunhoDePublicacaoRecord, raiz: Path, origem: dict[str, Any],
                  avisos: list[Any], anterior: dict[str, Any] | None = None) -> None:
        """Relatório e pacote a partir dos arquivos já no Portal."""
        pacote = sdk.pacote()
        conformidade = sdk.conformidade()
        plano = pacote.planejar(raiz, limite_do_pacote=self._limite())
        plano.pendencias[:0] = avisos
        textos = {nome: (raiz / nome).read_text(encoding="utf-8", errors="replace")
                  for nome in pacote.TEXTOS_DA_RAIZ if (raiz / nome).is_file()}
        validacao = conformidade.validar(raiz).achados if (raiz / "automation.yaml").is_file() else []
        segredos = pacote.procurar_segredos(plano, raiz) if plano.incluidos else []
        pendencias = pacote.juntar_pendencias(plano, [*validacao, *segredos, *_extensoes(plano, textos),
                                                      *self._runtime(textos)])
        self._identificar(registro, plano.automacao)
        montado = None
        if not any(p.gravidade == "erro" for p in pendencias):
            pasta = self.pasta(registro)
            montado = pacote.montar(plano, raiz, pasta / "pacote.zip")
            pendencias += pacote.conferir_wheels(montado.arquivos, textos.get("requirements.txt"))
            for issue in ZipPackageValidator().validate_zip_package(montado.caminho, max_size_bytes=self._limite())["issues"]:
                pendencias.append(pacote.Achado(f"PORTAL_{issue['code']}", "erro", issue["message"],
                                                issue.get("path") or None,
                                                sugestao="corrija o arquivo apontado e prepare de novo"))
            manifesto = montado.manifesto_de_publicacao(plano, origem)
            (pasta / "publicacao.json").write_text(json.dumps(manifesto, ensure_ascii=False), encoding="utf-8")
            registro.pacote_sha256, registro.pacote_tamanho = montado.sha256, montado.tamanho
            registro.conteudo_sha256 = montado.conteudo_sha256
        relatorio = self._relatorio(plano, pendencias, montado)
        if anterior:  # pasta: o que ficou fora foi decidido antes do envio, com a lista inteira
            for campo in ("excluidos", "motivos", "sensiveis"):
                relatorio[campo] = anterior.get(campo, relatorio[campo])
        relatorio["versao_existente"] = self._versao_existente(registro)
        if relatorio["versao_existente"] and not relatorio["versao_existente"]["mesmo_conteudo"]:
            achado = pacote.Achado("VERSAO_JA_PUBLICADA", "erro", f"a versão {registro.versao} de {registro.chave} já "
                                   "existe com outro conteúdo, e uma versão publicada não muda", "automation.yaml",
                                   sugestao="aumente o version no automation.yaml (ex.: 1.0.1)")
            relatorio["pendencias"].insert(0, achado.como_dict())
            relatorio["erros"] += 1
            relatorio["ok"] = False
        relatorio["automacao_existente"] = self._automacao_existente(registro.chave)
        registro.plano = relatorio
        registro.situacao = PRONTO if relatorio["ok"] and montado is not None else COM_PENDENCIAS
        self._tocar(registro)

    def _runtime(self, textos: dict[str, str]) -> list[Any]:
        """O runtime do manifesto precisa estar publicado em Runtimes para a versão ser assinada (regra de
        ``PublishAutomationVersion``): avisa antes de publicar."""
        from modules.catalog.infrastructure.adapters import build_catalog_adapters

        pacote = sdk.pacote()
        manifesto = pacote._texto_do_manifesto(textos)
        entrada = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), dict) else {}
        runtime = manifesto.get("runtime") if isinstance(manifesto.get("runtime"), dict) else {}
        if entrada.get("type") in ("externa", "local", None) or not runtime.get("id"):
            return []
        chave, versao = str(runtime["id"]), str(runtime.get("version") or "") or None
        if build_catalog_adapters(self.db).catalog.find_runtime_version(chave, versao) is not None:
            return []
        nome = f"{chave} {versao or ''}".strip()
        return [pacote.Achado("RUNTIME_NAO_PUBLICADO", "aviso", f"o runtime {nome} não está publicado em Runtimes: a "
                              "versão entra no catálogo, mas só pode ser assinada depois que ele for publicado",
                              "automation.yaml", sugestao=f"publique {nome} em Runtimes (ou use um runtime publicado)")]

    def _relatorio(self, plano: Any, pendencias: list[Any], montado: Any) -> dict[str, Any]:
        dados = plano.como_dict()
        for campo in ("incluidos", "excluidos"):
            lista = dados[campo]["lista"]
            if len(lista) > MAXIMO_NA_LISTA_DO_RELATORIO:
                dados[campo]["lista"] = lista[:MAXIMO_NA_LISTA_DO_RELATORIO]
                dados[campo]["cortados"] = len(lista) - MAXIMO_NA_LISTA_DO_RELATORIO
        dados["pendencias"] = [p.como_dict() for p in pendencias]
        dados["erros"] = sum(1 for p in pendencias if p.gravidade == "erro")
        dados["avisos"] = sum(1 for p in pendencias if p.gravidade != "erro")
        dados["ok"] = dados["erros"] == 0
        dados["pacote"] = None if montado is None else {
            "sha256": montado.sha256, "tamanho": montado.tamanho, "arquivos": len(montado.arquivos),
            "conteudo_sha256": montado.conteudo_sha256}
        return dados

    def _versao_existente(self, registro: RascunhoDePublicacaoRecord) -> dict[str, Any] | None:
        if not registro.chave or not registro.versao:
            return None
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord as Automation
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as AutomationVersion

        linha = self.db.execute(select(AutomationVersion.id, AutomationPackageRecord.conteudo_sha256,
                                       AutomationPackageRecord.sha256)
                                .join(Automation, Automation.id == AutomationVersion.automation_id)
                                .outerjoin(AutomationPackageRecord,
                                           AutomationPackageRecord.automation_version_id == AutomationVersion.id)
                                .where(Automation.key == registro.chave, AutomationVersion.version == registro.versao)
                                ).first()
        if linha is None:
            return None
        mesmo = bool(registro.conteudo_sha256) and (linha.conteudo_sha256 == registro.conteudo_sha256
                                                    or linha.sha256 == registro.pacote_sha256)
        return {"id": linha.id, "mesmo_conteudo": mesmo}

    def _automacao_existente(self, chave: str | None) -> dict[str, Any] | None:
        if not chave:
            return None
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord as Automation

        linha = self.db.scalar(select(Automation).where(Automation.key == chave))
        return None if linha is None else {"id": linha.id, "nome": linha.name}

    def _objeto_guardado(self, bucket: str, chave: str) -> str | None:
        from modules.storage.infrastructure.orm.models import StoredObjectRecord

        return self.db.scalar(select(StoredObjectRecord.id).where(StoredObjectRecord.bucket == bucket,
                                                                 StoredObjectRecord.object_key == chave))


def descrever(registro: RascunhoDePublicacaoRecord, integracao: GithubIntegrationRecord | None = None) -> dict[str, Any]:
    """O rascunho para a tela (sem caminhos do servidor)."""
    return {
        "id": registro.id, "origem": registro.origem, "situacao": registro.situacao,
        "conexao": None if integracao is None else {"id": integracao.id, "nome": integracao.nome or integracao.account_login},
        "repositorio": registro.repositorio, "referencia": registro.referencia,
        "tipo_de_referencia": registro.tipo_de_referencia, "commit": registro.commit_sha,
        "pasta": registro.nome_da_pasta, "chave": registro.chave, "versao": registro.versao,
        "relatorio": registro.plano,
        "envio": {"tamanho": registro.envio_tamanho, "sha256": registro.envio_sha256,
                  "recebido": registro.envio_recebido},
        "automation_version_id": registro.automation_version_id, "erro": registro.erro,
        "criado_em": registro.criado_em, "expira_em": registro.expira_em,
    }


# -- extração segura --------------------------------------------------------------------------------------------------
def _extrair_tar(arquivo: Path, destino: Path, limite: int) -> list[Any]:
    """O tar.gz do GitHub (``dono-repo-sha/...``) sem a pasta de cima. Só arquivos comuns e pastas; atalhos e o que
    não serve no Windows ficam fora (e viram pendência)."""
    pacote = sdk.pacote()
    avisos: list[Any] = []
    destino.mkdir(parents=True, exist_ok=True)
    raiz = destino.resolve()
    membros = total = 0
    try:
        with tarfile.open(arquivo, "r:gz") as tar:
            for membro in tar:
                membros += 1
                if membros > MAXIMO_DE_MEMBROS_NO_TAR:
                    raise RascunhoInvalido("O repositório tem arquivos demais.")
                partes = PurePosixPath(membro.name).parts[1:]
                if not partes:
                    continue
                caminho = "/".join(partes)
                if membro.isdir():
                    continue
                if not membro.isfile():
                    avisos.append(pacote.Achado("ATALHO_IGNORADO", "aviso", "atalho (link) não entra no pacote", caminho,
                                                sugestao="copie o conteúdo para dentro do projeto se ele for necessário"))
                    continue
                problema = pacote.problema_no_caminho(caminho)
                if problema:
                    avisos.append(pacote.Achado("CAMINHO_INVALIDO", "erro", f"o caminho não serve numa máquina Windows: "
                                                f"{problema}", caminho, sugestao="renomeie o arquivo no repositório"))
                    continue
                alvo = (destino / caminho).resolve()
                if raiz not in alvo.parents:
                    raise RascunhoInvalido("O repositório tem um caminho perigoso.")
                total += membro.size
                if total > limite:
                    raise RascunhoInvalido(f"O repositório passa de {limite // (1024 * 1024)} MB depois de aberto: tire "
                                           "dele os dados e as saídas que não são código.", 413)
                alvo.parent.mkdir(parents=True, exist_ok=True)
                origem = tar.extractfile(membro)
                if origem is None:
                    continue
                with origem, alvo.open("wb") as saida:
                    shutil.copyfileobj(origem, saida, 1024 * 1024)
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise RascunhoInvalido(f"Não deu para abrir o que veio do GitHub: {exc}", 502) from exc
    return avisos


def _extrair_zip_aprovado(arquivo: Path, destino: Path, aprovados: dict[str, int]) -> None:
    """O ZIP do navegador precisa ter exatamente os arquivos aprovados, com os tamanhos aprovados."""
    destino.mkdir(parents=True, exist_ok=True)
    raiz = destino.resolve()
    vistos: set[str] = set()
    try:
        with zipfile.ZipFile(arquivo) as zf:
            for info in zf.infolist():
                nome = info.filename
                if info.is_dir():
                    continue
                if ((info.external_attr >> 16) & 0o170000) == 0o120000:
                    raise RascunhoInvalido(f"{nome}: atalhos não podem ir no pacote.")
                if nome not in aprovados or nome in vistos:
                    raise RascunhoInvalido(f"{nome} não estava na lista aprovada.")
                if info.file_size != aprovados[nome]:
                    raise RascunhoInvalido(f"{nome} mudou de tamanho depois do relatório: prepare de novo.")
                alvo = (destino / nome).resolve()
                if raiz not in alvo.parents:
                    raise RascunhoInvalido("O pacote tem um caminho perigoso.")
                alvo.parent.mkdir(parents=True, exist_ok=True)
                escrito = 0
                with zf.open(info) as origem, alvo.open("wb") as saida:
                    while bloco := origem.read(1024 * 1024):
                        escrito += len(bloco)
                        if escrito > aprovados[nome]:
                            raise RascunhoInvalido(f"{nome} veio maior que o aprovado.")
                        saida.write(bloco)
                vistos.add(nome)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError) as exc:
        raise RascunhoInvalido(f"O pacote enviado não abre: {exc}") from exc
    faltam = sorted(set(aprovados) - vistos)
    if faltam:
        raise RascunhoInvalido(f"Faltou enviar {faltam[0]}" + (f" e mais {len(faltam) - 1}" if len(faltam) > 1 else "") + ".")


def _extensoes(plano: Any, textos: dict[str, str]) -> list[Any]:
    """As extensões que o Portal recusa no pacote (``zip_validator``), antes de montar ou enviar."""
    pacote = sdk.pacote()
    manifesto = pacote._texto_do_manifesto(textos)
    entrada = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), dict) else {}
    liberadas = ENTRYPOINT_ALLOWED_EXTENSIONS.get(str(entrada.get("type") or ""), set())
    achados = []
    for arquivo in plano.incluidos:
        sufixo = PurePosixPath(arquivo.caminho).suffix.lower()
        if sufixo in FORBIDDEN_EXTENSIONS and sufixo not in liberadas:
            achados.append(pacote.Achado("EXTENSAO_RECUSADA", "erro", f"o Portal não aceita arquivos {sufixo} num pacote "
                                         f"{entrada.get('type') or 'desta automação'}", arquivo.caminho,
                                         sugestao="tire o arquivo do pacote (publicacao.excluir ou .deployignore)"))
    return achados


def _sha256(caminho: Path) -> str:
    resumo = hashlib.sha256()
    with caminho.open("rb") as f:
        while bloco := f.read(1024 * 1024):
            resumo.update(bloco)
    return resumo.hexdigest()
