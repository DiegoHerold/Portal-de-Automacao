"""Publicação por rascunho (Fase 2, 09/12/2026): do repositório ou da pasta até a versão imutável.

Uma automação é a pasta do seu ``automation.yaml``. Quase sempre o repositório é uma automação só, com o
``automation.yaml`` na raiz; um repositório pode ter várias (10/12/2026), cada uma na sua pasta. Os dois caminhos usam
o mesmo empacotador do SDK (``portal_automacoes.pacote``), o mesmo validador e as mesmas conferências do Portal:

- **GitHub**: o Portal resolve o ramo, a tag ou o commit no commit exato e lista as automações daquele commit (cada
  ``automation.yaml`` da árvore, lido só como texto). Para cada uma escolhida, baixa o ``tar.gz`` do mesmo commit (o
  Agent nunca fala com o GitHub), extrai com cuidado só a pasta dela, que vira a raiz do pacote, e monta o relatório e
  o pacote.
- **Pasta local**: o navegador manda só a lista de arquivos (caminho e tamanho) e o texto dos arquivos de regra; o
  Portal decide o que entra; o navegador compacta só esses arquivos e envia em partes (retoma de onde parou); o Portal
  confere que chegou exatamente o que foi aprovado, e segue como no GitHub.

Automação Python com ``requirements.txt`` (10/12/2026): basta ``nome==versão`` em cada linha. O Portal busca a wheel de
cada dependência para a máquina no índice (``python_indice_url``, o PyPI), confere o hash e o que cada uma pede, põe
as wheels em ``wheels/`` e reescreve o ``requirements.txt`` do pacote com os hashes (``portal_automacoes.dependencias``).
O SDK do Portal entra pela wheel montada da pasta ``sdk/python``.

Fase 4 (10/12/2026): o pacote leva ``.portal/automacao.json``, o ``automation.yaml`` já interpretado em JSON (o Agent
da máquina não lê YAML), com hash no manifesto como os outros arquivos (``portal_automacoes.pacote.com_descricao``).

O relatório diz o que entra, o que fica fora e por quê, os maiores arquivos, os sensíveis e as pendências (com
arquivo, linha, gravidade, impacto e correção). Publicar cria a versão com o pacote guardado uma vez só, por conteúdo
(``conteudo/<sha>.zip``), e nunca troca o pacote de uma versão existente. Nada aqui executa o código da automação.

Automação apagada (arquivada ou desativada) que volta a ser publicada com a mesma chave (10/12/2026): o relatório
avisa (``AUTOMACAO_APAGADA``) e publicar traz a automação de volta, na mesma transação da versão, com o histórico.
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
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any, Callable

import httpx
import yaml
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from infrastructure.github import cache as cache_do_github
from infrastructure.github.client import GithubApiError, GithubTreeEntry
from infrastructure.storage import get_package_storage
from modules.catalog.infrastructure import github_conexao, github_recusas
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
MAXIMO_DE_AUTOMACOES_NO_COMMIT = 50
MAXIMO_DA_PASTA = 300
PARTE_MAXIMA = 16 * 1024 * 1024
# Como abrir os endereços do índice de pacotes (o ``urlopen`` por padrão); os testes trocam por um índice simulado.
ABRIR_INDICE: Callable[..., Any] | None = None


# O que prende uma versão (``_uso_da_versao``), no meio da frase "a versão X ...".
_USOS = {
    "assinada": "foi assinada",
    "enviada": "foi enviada a máquinas",
    "executada": "rodou",
    "agendada": "está num agendamento",
    "bloqueada": "foi bloqueada ou depreciada",
}
_NUMEROS = re.compile(r"^(\d+)\.(\d+)\.(\d+)")


def proxima_versao(versao: str | None) -> str | None:
    """A sugestão de número quando a versão já não muda: o último número + 1 (``0.4.0`` → ``0.4.1``)."""
    m = _NUMEROS.match(versao or "")
    return f"{m.group(1)}.{m.group(2)}.{int(m.group(3)) + 1}" if m else None


class RascunhoInvalido(ValueError):
    def __init__(self, mensagem: str, status: int = 422, codigo: str | None = None) -> None:
        super().__init__(mensagem)
        self.status = status
        # Recusa do GitHub (16/12/2026): ``GITHUB_<TIPO>``, para a tela mostrar o estado certo.
        self.codigo = codigo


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
    def automacoes_do_github(self, integration_id: int, dono: str, repositorio: str, referencia: str,
                             tipo: str, *, atualizar: bool = False) -> dict[str, Any]:
        """As automações de um commit: cada ``automation.yaml`` da árvore daquele commit, fora das pastas que nunca
        entram num pacote, com o que ele diz de si (lido com ``yaml.safe_load``; nada é executado). Só a árvore e
        esses arquivos saem do GitHub, e nada é gravado. ``commit`` é o que a tela manda de volta em cada rascunho,
        para todas as escolhidas virem do mesmo commit.

        16/12/2026 (ADR-077): os ``automation.yaml`` são lidos em paralelo, e a memória curta do GitHub guarda o commit
        mais novo da referência por segundos, a árvore do commit e cada arquivo (pelo hash do conteúdo) por uma hora.
        ``atualizar`` pula a memória do commit da referência (depois de um push)."""
        _conferir_origem(dono, repositorio, referencia, tipo)
        client, credencial = self._abrir_github(integration_id)
        do_repositorio = (cache_do_github.impressao(credencial), dono.lower(), repositorio.lower())
        try:
            validade = cache_do_github.DO_COMMIT if tipo == "commit" else cache_do_github.COMMIT_DA_REFERENCIA
            commit = _commit_valido(cache_do_github.lembrar(
                ("commit", *do_repositorio, tipo, referencia), validade,
                lambda: client.get_latest_commit_sha(credencial, dono, repositorio, referencia), atualizar=atualizar))
            arvore, truncada = cache_do_github.lembrar(
                ("arvore", *do_repositorio, commit), cache_do_github.DO_COMMIT,
                lambda: client.arvore_do_commit(credencial, dono, repositorio, commit))
            manifestos = _manifestos_na_arvore(arvore)
            escolhidos = manifestos[:MAXIMO_DE_AUTOMACOES_NO_COMMIT]
            antes = {entrada.path: _problema_antes_de_ler(entrada) for entrada in escolhidos}
            textos = _ler_em_paralelo(client, credencial, dono, repositorio, commit, do_repositorio,
                                      [entrada for entrada in escolhidos if not antes[entrada.path]])
            automacoes = [self._descrever_manifesto(entrada, antes[entrada.path], textos.get(entrada.path))
                          for entrada in escolhidos]
        except GithubApiError as exc:
            raise _recusa_do_github(exc) from exc
        except httpx.HTTPError as exc:
            raise _sem_resposta_do_github() from exc
        finally:
            client.close()
        return {"commit": commit, "truncado": truncada or len(manifestos) > MAXIMO_DE_AUTOMACOES_NO_COMMIT,
                "automacoes": automacoes}

    def do_github(self, user_id: int | None, integration_id: int, dono: str, repositorio: str, referencia: str,
                  tipo: str, caminho: Any = "", commit: Any = None) -> RascunhoDePublicacaoRecord:
        """O rascunho de uma automação do repositório: ``caminho`` é a pasta do ``automation.yaml`` (``""`` = a raiz);
        ``commit``, quando vem, é usado no lugar de resolver a referência (a referência fica para mostrar)."""
        _conferir_origem(dono, repositorio, referencia, tipo)
        caminho = _pasta_da_automacao(caminho)
        if commit is not None and commit != "":
            if not isinstance(commit, str) or not SHA.fullmatch(commit.lower()):
                raise RascunhoInvalido("Commit inválido: use o hash completo (40 caracteres).")
            commit = commit.lower()
        else:
            commit = None
        client, credencial = self._abrir_github(integration_id)
        registro = self._novo("github", user_id)
        registro.integration_id = integration_id
        registro.repositorio = f"{dono}/{repositorio}"
        registro.referencia, registro.tipo_de_referencia = referencia, tipo
        registro.caminho = caminho
        pasta = self.pasta(registro)
        try:
            if commit is None:
                commit = _commit_valido(client.get_latest_commit_sha(credencial, dono, repositorio, referencia))
            registro.commit_sha = commit
            pasta.mkdir(parents=True, exist_ok=False)
            tarball = self._tarball_do_commit(client, credencial, dono, repositorio, commit, pasta)
            avisos = _extrair_tar(tarball, pasta / "arquivos", self.settings.github_extraido_max_mb * 1024 * 1024,
                                  caminho)
            if tarball.parent == pasta:
                tarball.unlink()
        except GithubApiError as exc:
            self._apagar_pasta(registro)
            raise _recusa_do_github(exc) from exc
        except httpx.HTTPError as exc:
            self._apagar_pasta(registro)
            raise _sem_resposta_do_github() from exc
        except RascunhoInvalido:
            self._apagar_pasta(registro)
            raise
        finally:
            client.close()
        origem = {"tipo": "github", "repositorio": registro.repositorio, "referencia": referencia,
                  "tipo_de_referencia": tipo, "commit": registro.commit_sha, "caminho": caminho}
        self._preparar(registro, pasta / "arquivos", origem, avisos)
        return registro

    def _tarball_do_commit(self, client: Any, credencial: Any, dono: str, repositorio: str, commit: str,
                           pasta: Path) -> Path:
        """O repositório no commit exato (tar.gz). 16/12/2026 (ADR-077): fica 15 min em ``<rascunhos>/_commits``, por
        credencial, repositório e commit: conferir várias automações do mesmo commit baixa uma vez só. Um commit
        exato não muda; a chave leva a impressão da credencial, para uma conexão não aproveitar o que outra baixou.
        Com ``TARBALL_GUARDADO_S = 0``, baixa na pasta do rascunho e quem chama apaga depois (como antes)."""
        limite = self.settings.github_tarball_max_mb * 1024 * 1024
        if TARBALL_GUARDADO_S <= 0:
            tarball = pasta / "fonte.tar.gz"
            client.download_tarball(credencial, dono, repositorio, commit, tarball, limite)
            return tarball
        guardados = self.base / "_commits"
        guardados.mkdir(parents=True, exist_ok=True)
        agora = self._agora().timestamp()
        for velho in guardados.iterdir():
            try:
                if agora - velho.stat().st_mtime > TARBALL_GUARDADO_S:
                    velho.unlink()
            except OSError:
                pass  # outro pedido apagou ou está usando
        chave = hashlib.sha256(f"{cache_do_github.impressao(credencial)}|{dono.lower()}/{repositorio.lower()}|{commit}"
                               .encode()).hexdigest()[:32]
        destino = guardados / f"{chave}.tar.gz"
        if destino.is_file():
            return destino
        temporario = guardados / f"{chave}.{secrets.token_hex(4)}.parcial"
        try:
            client.download_tarball(credencial, dono, repositorio, commit, temporario, limite)
            temporario.replace(destino)
        finally:
            temporario.unlink(missing_ok=True)
        return destino

    def _abrir_github(self, integration_id: int) -> tuple[Any, Any]:
        try:
            return github_conexao.abrir(self.db, integration_id)
        except LookupError as exc:
            raise RascunhoInvalido("Conexão do GitHub não encontrada.", 404) from exc
        except github_conexao.ConexaoDesativada as exc:
            raise RascunhoInvalido(str(exc), 409) from exc

    def _descrever_manifesto(self, entrada: GithubTreeEntry, problema: str | None,
                             lido: str | BaseException | None) -> dict[str, Any]:
        """Uma automação achada no commit: a pasta e o que o ``automation.yaml`` diz de si, ou o porquê de não dar.
        ``problema``: o que impede antes de ler; ``lido``: o texto do arquivo ou o erro ao ler."""
        pasta = str(PurePosixPath(entrada.path).parent)
        caminho = "" if pasta == "." else pasta
        item: dict[str, Any] = {"caminho": caminho, "chave": None, "nome": None, "versao": None, "erro": None,
                                "automacao_existente": None}
        if problema:
            item["erro"] = problema
            return item
        if isinstance(lido, GithubApiError):
            item["erro"] = f"não deu para ler o automation.yaml no GitHub (respondeu {lido.status_code})"
            return item
        if isinstance(lido, UnicodeDecodeError):
            item["erro"] = "o automation.yaml não está em UTF-8"
            return item
        if not isinstance(lido, str):
            item["erro"] = "não deu para ler o automation.yaml no GitHub"
            return item
        try:
            dados = yaml.safe_load(lido)
        except yaml.YAMLError as exc:
            marca = getattr(exc, "problem_mark", None)
            item["erro"] = "o automation.yaml não é um YAML válido" + (f" (linha {marca.line + 1})" if marca else "")
            return item
        identidade = dados.get("automation") if isinstance(dados, dict) and isinstance(dados.get("automation"), dict) \
            else dados
        if not isinstance(identidade, dict):
            item["erro"] = "o automation.yaml não descreve uma automação"
            return item
        item.update(chave=_texto(identidade.get("id"), 160), nome=_texto(identidade.get("name"), 200),
                    versao=_texto(identidade.get("version"), 60))
        if not item["chave"]:
            item["erro"] = "o automation.yaml não tem o id da automação"
        else:
            item["automacao_existente"] = self._automacao_existente(item["chave"])
        return item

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
        plano = pacote.decidir(lista, textos_ok, limite_do_pacote=self._limite(), dependencias_pelo_portal=True)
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
            self._trazer_de_volta(registro.chave, actor)  # a versão que já existe precisa poder ser assinada
            from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as AutomationVersion

            linha = self.db.get(AutomationVersion, existente["id"])
            if linha is not None and linha.requisitos is None and isinstance(relatorio.get("requisitos"), dict):
                linha.requisitos = relatorio["requisitos"]  # versão de antes da análise: ganha a do mesmo conteúdo
            self._fechar(registro, PUBLICADO, existente["id"])
            # O id da automação vai junto: o assistente segue nela (ENV e segredos, Dados...) mesmo com a versão repetida.
            return {"automation_version_id": existente["id"], "automation_id": linha.automation_id if linha is not None else None,
                    "ja_existia": True}
        pasta = self.pasta(registro)
        pacote_zip = pasta / "pacote.zip"
        if not pacote_zip.exists() or _sha256(pacote_zip) != registro.pacote_sha256:
            raise RascunhoInvalido("O pacote do rascunho sumiu ou mudou: prepare de novo.", 409)
        # Do GitHub, "arquivos" já é a pasta da automação (o tar foi extraído a partir dela).
        manifesto = (pasta / "arquivos" / "automation.yaml").read_text(encoding="utf-8")
        caminho = registro.caminho or ""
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
            "automation_path": caminho if registro.origem == "github" else None,
            "manifest_path": f"{caminho}/automation.yaml" if caminho else "automation.yaml",
        }
        if registro.origem == "github":
            dono, nome = (registro.repositorio or "/").split("/", 1)
            staged["github"] = {"integration_id": registro.integration_id, "owner": dono, "repository": nome,
                                "branch": registro.referencia if registro.tipo_de_referencia == "ramo" else None,
                                "workspace_path": None}
        else:
            staged["upload"] = {"original_filename": registro.nome_da_pasta, "source_sha256": registro.envio_sha256}
        self._trazer_de_volta(registro.chave, actor)
        if existente and not existente.get("mesmo_conteudo") and existente.get("substituivel"):
            self._substituir_versao(int(existente["id"]), actor)
        adapters = build_catalog_adapters(self.db)
        versao = ConfirmStagedAutomationImport(adapters.catalog, adapters.stored_objects, adapters.audit,
                                               adapters.outbox, adapters.transaction).execute(staged, actor, category_id)
        pacote_registro = self.db.scalar(select(AutomationPackageRecord).where(
            AutomationPackageRecord.automation_version_id == versao.id))
        if pacote_registro is not None:
            publicacao["origem"]["publicado_por"] = actor.actor_email
            pacote_registro.conteudo_sha256 = registro.conteudo_sha256
            pacote_registro.manifesto_de_publicacao = publicacao
        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as AutomationVersion

        linha = self.db.get(AutomationVersion, versao.id)
        if linha is not None:
            if registro.tipo_de_referencia == "tag":
                linha.source_tag = registro.referencia[:200]
            # As variáveis e os segredos que o pacote usa (Agent 0.5.0): base da tela Requisitos e do ambiente no Agent.
            requisitos = relatorio.get("requisitos")
            linha.requisitos = requisitos if isinstance(requisitos, dict) else None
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
        plano = pacote.planejar(raiz, limite_do_pacote=self._limite(), dependencias_pelo_portal=True)
        plano.pendencias[:0] = avisos
        textos = {nome: (raiz / nome).read_text(encoding="utf-8", errors="replace")
                  for nome in pacote.TEXTOS_DA_RAIZ if (raiz / nome).is_file()}
        validacao = conformidade.validar(raiz).achados if (raiz / "automation.yaml").is_file() else []
        segredos = pacote.procurar_segredos(plano, raiz) if plano.incluidos else []
        pendencias = pacote.juntar_pendencias(plano, [*validacao, *segredos, *_extensoes(plano, textos),
                                                      *self._runtime(textos)])
        self._identificar(registro, plano.automacao)
        montado = None
        preparadas = None
        if not any(p.gravidade == "erro" for p in pendencias):
            preparadas = self._dependencias(plano, raiz, textos)
            if preparadas is not None:
                pendencias = pacote.juntar_pendencias(pacote.Plano(), [*pendencias, *preparadas.achados])
                if preparadas.ok and plano.tamanho_incluido + sum(w.tamanho for w in preparadas.wheels) > self._limite():
                    pendencias.insert(0, pacote.Achado(
                        "PACOTE_GRANDE", "erro", "com as wheels das dependências o pacote passa do limite",
                        "requirements.txt", sugestao="tire do requirements.txt o que a automação não usa na máquina"))
        if not any(p.gravidade == "erro" for p in pendencias):
            pasta = self.pasta(registro)
            abrir = sdk.dependencias().no_pacote(plano, raiz, preparadas) if preparadas is not None else raiz
            # Fase 4: o automation.yaml interpretado em JSON (.portal/automacao.json), que o Agent lê na máquina.
            abrir, trocado = pacote.com_descricao(plano, abrir, pacote._texto_do_manifesto(textos))
            pendencias += trocado
            montado = pacote.montar(plano, abrir, pasta / "pacote.zip")
            pendencias += pacote.conferir_wheels(montado.arquivos, preparadas.requirements if preparadas is not None
                                                 else textos.get("requirements.txt"))
            for issue in ZipPackageValidator().validate_zip_package(montado.caminho, max_size_bytes=self._limite())["issues"]:
                pendencias.append(pacote.Achado(f"PORTAL_{issue['code']}", "erro", issue["message"],
                                                issue.get("path") or None,
                                                sugestao="corrija o arquivo apontado e prepare de novo"))
            manifesto = montado.manifesto_de_publicacao(plano, origem)
            (pasta / "publicacao.json").write_text(json.dumps(manifesto, ensure_ascii=False), encoding="utf-8")
            registro.pacote_sha256, registro.pacote_tamanho = montado.sha256, montado.tamanho
            registro.conteudo_sha256 = montado.conteudo_sha256
        relatorio = self._relatorio(plano, pendencias, montado)
        relatorio["dependencias"] = preparadas.como_dict() if preparadas is not None else None
        relatorio["requisitos"] = _requisitos(raiz)
        if anterior:  # pasta: o que ficou fora foi decidido antes do envio, com a lista inteira
            for campo in ("excluidos", "motivos", "sensiveis"):
                relatorio[campo] = anterior.get(campo, relatorio[campo])
        relatorio["versao_existente"] = existente = self._versao_existente(registro)
        if existente and not existente["mesmo_conteudo"] and existente["substituivel"]:
            # Entrou no catálogo e nada usou ainda (sem assinatura, envio, preparo, agenda ou execução): o conteúdo
            # novo toma o lugar dela ao publicar, sem pedir para subir o número (15/12/2026).
            troca = pacote.Achado("VERSAO_SERA_SUBSTITUIDA", "aviso", f"a versão {registro.versao} já está no catálogo "
                                  "com outro conteúdo, mas ainda não foi assinada, enviada nem executada",
                                  sugestao="publique para pôr este conteúdo no lugar dela").como_dict()
            troca["impacto"] = (f"a {registro.versao} anterior fica no histórico como bloqueada; ENV, segredos, dados e "
                                "configuração continuam")
            primeiro_aviso = next((i for i, p in enumerate(relatorio["pendencias"]) if p["gravidade"] != "erro"),
                                  len(relatorio["pendencias"]))
            relatorio["pendencias"].insert(primeiro_aviso, troca)
            relatorio["avisos"] += 1
        elif existente and not existente["mesmo_conteudo"]:
            proxima = proxima_versao(registro.versao)
            achado = pacote.Achado("VERSAO_JA_PUBLICADA", "erro", f"a versão {registro.versao} de {registro.chave} já "
                                   f"{_USOS[existente['usada']]} com outro conteúdo, e uma versão usada não muda",
                                   "automation.yaml",
                                   sugestao=f"mude o version no automation.yaml para {proxima}" if proxima
                                   else "aumente o version no automation.yaml (ex.: 1.0.1)")
            relatorio["pendencias"].insert(0, achado.como_dict())
            relatorio["erros"] += 1
            relatorio["ok"] = False
        relatorio["automacao_existente"] = self._automacao_existente(registro.chave)
        if relatorio["automacao_existente"] and relatorio["automacao_existente"]["arquivada"]:
            apagada = pacote.Achado("AUTOMACAO_APAGADA", "aviso", f"a automação «{relatorio['automacao_existente']['nome']}» "
                                    "foi apagada do catálogo",
                                    sugestao="se esta é outra automação, mude o id no automation.yaml").como_dict()
            apagada["impacto"] = "publicar traz a automação de volta com esta versão (o histórico continua)"
            primeiro_aviso = next((i for i, p in enumerate(relatorio["pendencias"]) if p["gravidade"] != "erro"),
                                  len(relatorio["pendencias"]))
            relatorio["pendencias"].insert(primeiro_aviso, apagada)
            relatorio["avisos"] += 1
        registro.plano = relatorio
        registro.situacao = PRONTO if relatorio["ok"] and montado is not None else COM_PENDENCIAS
        self._tocar(registro)

    def _dependencias(self, plano: Any, raiz: Path, textos: dict[str, str]) -> Any:
        """As wheels de uma automação Python instalada (``python-module``/``python-function``): as do
        ``requirements.txt`` e o SDK deste Portal, mesmo sem linha nem arquivo (18/12/2026). ``None`` nas outras."""
        pacote = sdk.pacote()
        dependencias = sdk.dependencias()
        manifesto = pacote._texto_do_manifesto(textos)
        entrada = manifesto.get("entrypoint") if isinstance(manifesto.get("entrypoint"), dict) else {}
        if entrada.get("type") not in pacote.TIPOS_INSTALADOS_EM_PYTHON:
            return None
        pyproject = raiz / "pyproject.toml"
        extras = dependencias.extras_do_sdk_em(pyproject.read_text(encoding="utf-8", errors="replace")
                                               if pyproject.is_file() else "")
        versao_python = ((textos.get(".python-version") or "").strip().splitlines() or [""])[0].strip()
        cache = Path(self.settings.python_wheels_cache_path)
        try:
            indice = dependencias.Indice(self.settings.python_indice_url, abrir=ABRIR_INDICE)
        except ValueError as exc:
            resultado = dependencias.Preparadas()
            resultado.achados.append(pacote.Achado("INDICE_INVALIDO", "erro", f"o índice de pacotes do Portal: {exc}",
                                                   sugestao="ajuste PYTHON_INDICE_URL no .env do Portal"))
            return resultado
        return dependencias.preparar(textos.get("requirements.txt", ""), versao_python, cache, indice=indice,
                                     pasta_do_sdk=sdk.PASTA_DO_SDK, extras_do_sdk=extras,
                                     no_repositorio=dependencias.wheels_no_repositorio(plano, raiz))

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

        linha = self.db.execute(select(AutomationVersion.id, AutomationVersion.status, AutomationPackageRecord.conteudo_sha256,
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
        usada = None if mesmo else self._uso_da_versao(linha.id, linha.status)
        return {"id": linha.id, "mesmo_conteudo": mesmo, "situacao": linha.status, "usada": usada,
                "substituivel": not mesmo and usada is None}

    def _uso_da_versao(self, version_id: int, situacao: str | None) -> str | None:
        """O primeiro uso que prende a versão (``None``: nada a usou e ela pode ser substituída). Assinada, enviada a
        uma máquina, preparada, agendada ou executada não muda mais; bloqueada ou depreciada também fica como está."""
        if situacao in ("blocked", "deprecated"):
            return "bloqueada"
        consultas = (
            ("assinada", "select 1 from catalogo_publicacoes where automation_version_id = :v limit 1"),
            ("enviada", "select 1 from distribuicoes where automation_version_id = :v limit 1"),
            ("enviada", "select 1 from preparos_de_automacao where automation_version_id = :v limit 1"),
            ("executada", "select 1 from task_executions where automation_version_id = :v limit 1"),
            ("agendada", "select 1 from schedules where automation_version_id = :v limit 1"),
        )
        for uso, sql in consultas:
            if self.db.execute(text(sql), {"v": version_id}).first() is not None:
                return uso
        return None

    def _substituir_versao(self, version_id: int, actor: Any) -> None:
        """Tira do caminho a versão que nada usou (conferido de novo aqui, na transação de quem publica): o número
        fica livre para o conteúdo novo e ela continua no histórico, bloqueada, como ``<versão>+substituida.<id>``."""
        from uuid import uuid4

        from modules.catalog.infrastructure.orm.models import CatalogAutomationVersionRecord as AutomationVersion
        from modules.governance.domain.audit import AuditEvent
        from modules.catalog.infrastructure.adapters import build_catalog_adapters

        linha = self.db.get(AutomationVersion, version_id, with_for_update=True)
        if linha is None:
            return
        uso = self._uso_da_versao(linha.id, linha.status)
        if uso is not None:
            raise RascunhoInvalido(f"A versão {linha.version} {_USOS[uso]} enquanto você conferia: ela não muda mais. "
                                   f"Mude o version no automation.yaml e prepare de novo.", 409)
        antes = {"versao": linha.version, "situacao": linha.status}
        agora = datetime.now(UTC)
        linha.version = f"{linha.version}+substituida.{linha.id}"[:50]
        linha.status = "blocked"
        linha.blocked_at = agora
        self.db.flush()
        build_catalog_adapters(self.db).audit.append(AuditEvent(
            id=str(uuid4()), actor_type=actor.actor_type, actor_id=actor.actor_id or actor.actor_email,
            action="automation_version.replaced", resource_type="automation_version", resource_id=str(linha.id),
            before=antes, after={"versao": linha.version, "situacao": linha.status}))

    def _automacao_existente(self, chave: str | None) -> dict[str, Any] | None:
        if not chave:
            return None
        from modules.catalog.infrastructure.orm.models import CatalogAutomationRecord as Automation

        linha = self.db.scalar(select(Automation).where(Automation.key == chave))
        return None if linha is None else {"id": linha.id, "nome": linha.name,
                                           "arquivada": _apagada(linha.status, linha.is_active)}

    def _trazer_de_volta(self, chave: str | None, actor: Any) -> None:
        """Publicar a chave de uma automação apagada (arquivada ou desativada) traz ela de volta, com o histórico, como
        o Restaurar do Catálogo (auditoria ``automation.restored``). Fica na transação de quem publica: se a versão não
        entrar, a automação continua apagada. Os outros caminhos de publicar seguem recusando automação apagada."""
        from modules.catalog.application.use_cases import RestoreAutomation
        from modules.catalog.infrastructure.adapters import build_catalog_adapters

        if not chave:
            return
        adapters = build_catalog_adapters(self.db)
        automacao = adapters.catalog.get_automation_by_key(chave)
        if automacao is None or not _apagada(automacao.status, automacao.is_active):
            return
        RestoreAutomation(adapters.catalog, adapters.audit, adapters.outbox, _NaTransacaoDeQuemChama(self.db)).execute(
            automacao.id, actor)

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
        "caminho": (registro.caminho or "") if registro.origem == "github" else None,
        "pasta": registro.nome_da_pasta, "chave": registro.chave, "versao": registro.versao,
        "relatorio": registro.plano,
        "envio": {"tamanho": registro.envio_tamanho, "sha256": registro.envio_sha256,
                  "recebido": registro.envio_recebido},
        "automation_version_id": registro.automation_version_id, "erro": registro.erro,
        "criado_em": registro.criado_em, "expira_em": registro.expira_em,
    }


class _NaTransacaoDeQuemChama:
    """Para um caso de uso do Catalog que grava no fim: aqui só manda ao banco, e quem chama grava (ou desfaz) tudo
    junto."""

    def __init__(self, db: Session) -> None:
        self.db = db

    def commit(self) -> None:
        self.db.flush()

    def rollback(self) -> None:
        self.db.rollback()


def _apagada(status: str | None, ativa: bool | None) -> bool:
    return status == "archived" or not ativa


def _conferir_origem(dono: str, repositorio: str, referencia: str, tipo: str) -> None:
    if not (NOME_NO_GITHUB.match(dono or "") and NOME_NO_GITHUB.match(repositorio or "")):
        raise RascunhoInvalido("Repositório inválido.")
    if tipo not in TIPOS_DE_REFERENCIA or not REFERENCIA.match(referencia or "") or ".." in referencia:
        raise RascunhoInvalido("Escolha um ramo, uma tag ou um commit válido.")
    if tipo == "commit" and not SHA.match(referencia.lower()):
        raise RascunhoInvalido("Commit inválido: use o hash completo (40 caracteres).")


def _commit_valido(commit: Any) -> str:
    if not SHA.fullmatch(str(commit)):
        raise RascunhoInvalido("O GitHub não devolveu um commit.", 502)
    return str(commit)


def _recusa_do_github(exc: GithubApiError) -> RascunhoInvalido:
    recusa = github_recusas.recusa_do_github(exc)
    return RascunhoInvalido(recusa.mensagem, recusa.status, recusa.codigo)


def _sem_resposta_do_github() -> RascunhoInvalido:
    recusa = github_recusas.sem_resposta()
    return RascunhoInvalido(recusa.mensagem, recusa.status, recusa.codigo)


# Quanto tempo o repositório baixado num commit exato fica para as outras automações do mesmo commit (segundos).
TARBALL_GUARDADO_S = 15 * 60
# Quantos ``automation.yaml`` o Portal lê do GitHub ao mesmo tempo.
LEITURAS_EM_PARALELO = 6


def _problema_antes_de_ler(entrada: GithubTreeEntry) -> str | None:
    """O que impede usar um ``automation.yaml`` sem precisar lê-lo: a pasta ou o tamanho."""
    pasta = str(PurePosixPath(entrada.path).parent)
    problema = _problema_na_pasta(pasta) if pasta != "." else None
    if problema:
        return f"o Portal não publica desta pasta: {problema}"
    if entrada.size is not None and entrada.size > MAXIMO_DO_TEXTO_DE_REGRA:
        return "o automation.yaml passa de 1 MB"
    return None


def _ler_em_paralelo(client: Any, credencial: Any, dono: str, repositorio: str, commit: str,
                     do_repositorio: tuple[str, ...], entradas: list[GithubTreeEntry]) -> dict[str, Any]:
    """O texto de cada ``automation.yaml`` (ou o erro ao ler), lidos ao mesmo tempo. O mesmo conteúdo (o mesmo hash)
    vem da memória curta, mesmo noutro commit. Token recusado (401) e falta de rede valem para todos: sobem."""
    def ler(entrada: GithubTreeEntry) -> str:
        return cache_do_github.lembrar(
            ("arquivo", *do_repositorio, entrada.sha), cache_do_github.DO_COMMIT,
            lambda: client.get_file_content(credencial, dono, repositorio, entrada.path, commit))

    if not entradas:
        return {}
    lidos: dict[str, Any] = {}
    with ThreadPoolExecutor(max_workers=min(LEITURAS_EM_PARALELO, len(entradas))) as grupo:
        futuros = {entrada.path: grupo.submit(ler, entrada) for entrada in entradas}
    for caminho, futuro in futuros.items():
        erro = futuro.exception()
        if erro is None:
            lidos[caminho] = futuro.result()
        elif isinstance(erro, GithubApiError) and erro.status_code != 401 and not erro.limite_atingido:
            lidos[caminho] = erro
        elif isinstance(erro, UnicodeDecodeError):
            lidos[caminho] = erro
        else:
            raise erro
    return lidos


def _problema_na_pasta(caminho: str) -> str | None:
    """O que impede publicar de uma pasta do repositório: relativa, com "/", sem "..", sem pasta vazia e com nomes que
    servem no Windows (as regras do empacotador para cada nome)."""
    if len(caminho) > MAXIMO_DA_PASTA:
        return f"mais de {MAXIMO_DA_PASTA} caracteres"
    if caminho.startswith(("/", "\\")):
        return "caminho absoluto"
    pacote = sdk.pacote()
    for parte in caminho.split("/"):
        problema = pacote.problema_no_caminho(parte)
        if problema:
            return problema
    return None


def _pasta_da_automacao(valor: Any) -> str:
    if valor is None or valor == "":
        return ""
    if not isinstance(valor, str) or _problema_na_pasta(valor):
        raise RascunhoInvalido("Pasta da automação inválida.")
    return valor


def _manifestos_na_arvore(arvore: list[GithubTreeEntry]) -> list[GithubTreeEntry]:
    """Cada ``automation.yaml`` da árvore, a raiz primeiro e depois pela pasta. Fica fora o que está numa pasta que
    nunca entra num pacote (Git, ambientes Python, ``node_modules``, caches: as do empacotador do SDK), inclusive
    qualquer pasta com ``pyvenv.cfg``."""
    pacote = sdk.pacote()
    nunca_entram = {*pacote.PASTAS_SEMPRE_FORA, ".git", ".hg", ".svn"}
    ambientes = {PurePosixPath(e.path).parent for e in arvore
                 if e.type == "blob" and PurePosixPath(e.path).name == "pyvenv.cfg"}
    achados = []
    for entrada in arvore:
        caminho = PurePosixPath(entrada.path)
        if entrada.type != "blob" or caminho.name != pacote.MANIFESTO:
            continue
        pastas = caminho.parts[:-1]
        if any(nome in nunca_entram for nome in pastas):
            continue
        if any(PurePosixPath(*pastas[:fim]) in ambientes for fim in range(1, len(pastas) + 1)):
            continue
        achados.append(entrada)
    return sorted(achados, key=lambda e: ("/" in e.path, str(PurePosixPath(e.path).parent)))


def _texto(valor: Any, maximo: int) -> str | None:
    if isinstance(valor, bool) or not isinstance(valor, (str, int, float)):
        return None
    return str(valor).strip()[:maximo] or None


# -- extração segura --------------------------------------------------------------------------------------------------
def _extrair_tar(arquivo: Path, destino: Path, limite: int, pasta: str = "") -> list[Any]:
    """O tar.gz do GitHub (``dono-repo-sha/...``) sem a pasta de cima. Só arquivos comuns e pastas; atalhos e o que
    não serve no Windows ficam fora (e viram pendência). Com ``pasta``, só o que está nela sai do tar, e ela vira a
    raiz: o limite vale para ela, e os arquivos das outras automações do repositório nem chegam ao disco."""
    pacote = sdk.pacote()
    avisos: list[Any] = []
    destino.mkdir(parents=True, exist_ok=True)
    raiz = destino.resolve()
    prefixo = f"{pasta}/" if pasta else ""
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
                if prefixo:
                    if not caminho.startswith(prefixo):
                        continue
                    caminho = caminho[len(prefixo):]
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
                    raise RascunhoInvalido(
                        f"A pasta {pasta} passa de {limite // (1024 * 1024)} MB depois de aberta: tire dela os dados e as "
                        "saídas que não são código." if pasta else
                        f"O repositório passa de {limite // (1024 * 1024)} MB depois de aberto: tire dele os dados e as "
                        "saídas que não são código.", 413)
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


def _requisitos(raiz: Path) -> dict[str, Any] | None:
    """O que a automação precisa na máquina, lido do projeto (Agent 0.5.0): variáveis de ambiente, segredos,
    configuração, Python e o modo de execução, cada um com a origem. Só lê; falhou a leitura, o relatório segue sem."""
    if not (raiz / "automation.yaml").is_file():
        return None
    try:
        return sdk.requisitos().analisar(raiz).como_dict()
    except Exception as exc:  # noqa: BLE001 - a análise ajuda; nunca impede a importação
        return {"formato": "biason-requisitos/1", "erro": f"não deu para ler os requisitos: {type(exc).__name__}: {exc}"[:500]}


def _sha256(caminho: Path) -> str:
    resumo = hashlib.sha256()
    with caminho.open("rb") as f:
        while bloco := f.read(1024 * 1024):
            resumo.update(bloco)
    return resumo.hexdigest()
