"""Dumps enviados pela tela (ADR-075, 15/12/2026).

Na etapa Dados de Publicar automação (e na aba Dados), a pessoa escolhe ou arrasta o dump. O navegador manda em partes
de até 16 MB; cada parte é cifrada na chegada (AES-256-GCM com uma chave só deste envio, ligada ao id do envio e à
posição da parte) e vai para ``<pasta de dados>/dados-enviados/<id>.bin``. A chave do envio fica no banco, cifrada com
a chave do Portal. No fim, o Portal confere o tamanho e calcula o SHA-256 do conteúdo.

Quando a preparação começa na máquina, o passo ``restaurar`` leva ``origem: {tipo: envio, id, sha256, tamanho}``; o
Agent baixa pela sessão dele (``GET /agent-gateway/dados/operacoes/{operacao}/envio``), confere e restaura. Com a
operação concluída, o Portal apaga o arquivo; sem uso, ele vence em ``DADOS_ENVIO_HORAS`` e a limpeza apaga.
"""

from __future__ import annotations

import base64
import hashlib
import os
import re
import secrets
import struct
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select
from sqlalchemy.orm import Session

from infrastructure.config import get_settings
from modules.storage.dados.dominio import DadosRecusados
from modules.storage.dados.modelos import EnvioDeDadosRecord, OperacaoDeDadosRecord

PARTE_MAXIMA = 16 * 1024 * 1024
CABECALHO = b"BIASON-DUMP-1\n"
_SOBRA_POR_PARTE = 4 + 12 + 16  # tamanho, nonce e a etiqueta do GCM
_NOME_RUIM = re.compile(r"[\x00-\x1f<>:\"/\\|?*]+")


class EnvioForaDeOrdem(DadosRecusados):
    def __init__(self, recebido: int) -> None:
        super().__init__(f"O Portal já tem {recebido} bytes deste arquivo: continue dali.", 409, "ENVIO_FORA_DE_ORDEM")
        self.recebido = recebido


def _agora() -> datetime:
    return datetime.now(UTC)


def _nome_do_arquivo(valor: Any) -> str:
    """Só o nome (sem pasta) e sem caracteres que o Windows não aceita: aparece nas telas e diz a extensão à rotina."""
    texto = str(valor or "").replace("\\", "/").rsplit("/", 1)[-1]
    texto = _NOME_RUIM.sub("_", texto).strip(" .")
    if not texto:
        raise DadosRecusados("Diga o nome do arquivo do dump.")
    return texto[:200]


class EnviosDeDados:
    def __init__(self, db: Session, *, settings: Any = None, agora: Callable[[], datetime] | None = None,
                 cifra: Any = None, auditar: Callable[..., None] | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self._agora = agora or _agora
        if cifra is None:
            from modules.governance.infrastructure.encryption.local import LocalFernetSecretCipher

            cifra = LocalFernetSecretCipher()
        self._cifra = cifra
        self._auditar = auditar

    # -- onde e com que chave -------------------------------------------------------------------------------------
    def _pasta(self) -> Path:
        return Path(self.settings.pasta_dos_envios_de_dados)

    def _arquivo(self, envio: EnvioDeDadosRecord) -> Path:
        return self._pasta() / f"{envio.id}.bin"

    def _chave(self, envio: EnvioDeDadosRecord) -> AESGCM:
        return AESGCM(base64.b64decode(self._cifra.decrypt(envio.chave_cifrada)))

    @staticmethod
    def _aad(envio_id: str, indice: int) -> bytes:
        return f"{envio_id}:{indice}".encode("ascii")

    def _limite(self) -> int:
        return int(self.settings.dados_envio_max_mb) * 1024 * 1024

    def _registrar(self, ator: Any, acao: str, envio: EnvioDeDadosRecord, dados: dict[str, Any] | None = None) -> None:
        if self._auditar is not None:
            self._auditar(ator, acao, envio.id, {"automacao": envio.automation_id, "nome": envio.nome,
                                                  "tamanho": envio.tamanho, **(dados or {})})

    # -- a tela manda -----------------------------------------------------------------------------------------------
    def criar(self, automation_id: int, corpo: Any, ator: Any) -> EnvioDeDadosRecord:
        """``{nome, tamanho}``: começa um envio (vale ``DADOS_ENVIO_HORAS``)."""
        if not isinstance(corpo, dict):
            raise DadosRecusados("Envie {nome, tamanho}.")
        nome = _nome_do_arquivo(corpo.get("nome"))
        tamanho = corpo.get("tamanho")
        if not isinstance(tamanho, int) or isinstance(tamanho, bool) or tamanho <= 0:
            raise DadosRecusados("Diga o tamanho do arquivo em bytes.")
        if tamanho > self._limite():
            raise DadosRecusados(f"O dump passa do limite de {self.settings.dados_envio_max_mb} MB "
                                 "(DADOS_ENVIO_MAX_MB). Ponha o arquivo na máquina e informe o caminho.", 413,
                                 "ENVIO_GRANDE_DEMAIS")
        agora = self._agora()
        envio = EnvioDeDadosRecord(
            id=f"den_{secrets.token_hex(12)}", automation_id=automation_id, nome=nome, tamanho=tamanho, recebido=0,
            partes=0, chave_cifrada=self._cifra.encrypt(base64.b64encode(AESGCM.generate_key(256)).decode("ascii")),
            criado_por=int(ator.id) if getattr(ator, "id", None) is not None else None, criado_em=agora,
            expira_em=agora + timedelta(hours=int(self.settings.dados_envio_horas)))
        self._pasta().mkdir(parents=True, exist_ok=True)
        self._arquivo(envio).write_bytes(CABECALHO)
        self.db.add(envio)
        self.db.flush()
        self._registrar(ator, "dados.envio_iniciado", envio)
        return envio

    def ver(self, automation_id: int, envio_id: str, *, travar: bool = False) -> EnvioDeDadosRecord:
        consulta = select(EnvioDeDadosRecord).where(EnvioDeDadosRecord.id == envio_id)
        envio = self.db.scalar(consulta.with_for_update() if travar else consulta)
        if envio is None or envio.automation_id != automation_id or envio.apagado_em is not None:
            raise DadosRecusados("Envio não encontrado (venceu, foi usado ou apagado): escolha o arquivo de novo.", 404,
                                 "NOT_FOUND")
        return envio

    def receber_parte(self, automation_id: int, envio_id: str, inicio: int, dados: bytes) -> EnvioDeDadosRecord:
        envio = self.ver(automation_id, envio_id, travar=True)
        if envio.concluido_em is not None:
            raise DadosRecusados("Este envio já terminou.", 409, "ENVIO_CONCLUIDO")
        if envio.expira_em <= self._agora():
            raise DadosRecusados("O envio venceu: escolha o arquivo de novo.", 410, "ENVIO_VENCIDO")
        if inicio != envio.recebido:
            raise EnvioForaDeOrdem(envio.recebido)
        if not dados or len(dados) > PARTE_MAXIMA:
            raise DadosRecusados("Mande partes de 1 byte a 16 MB.")
        if envio.recebido + len(dados) > envio.tamanho:
            raise DadosRecusados("O arquivo passou do tamanho informado: escolha o arquivo de novo.")
        arquivo = self._arquivo(envio)
        # O que o banco diz que já chegou manda: uma parte gravada sem o banco confirmar é cortada antes da próxima.
        esperado = len(CABECALHO) + envio.partes * _SOBRA_POR_PARTE + envio.recebido
        nonce = os.urandom(12)
        cifrado = self._chave(envio).encrypt(nonce, dados, self._aad(envio.id, envio.partes))
        with arquivo.open("r+b") as saida:
            saida.truncate(esperado)
            saida.seek(esperado)
            saida.write(struct.pack(">I", len(cifrado)))
            saida.write(nonce)
            saida.write(cifrado)
        envio.recebido += len(dados)
        envio.partes += 1
        return envio

    def concluir(self, automation_id: int, envio_id: str, ator: Any) -> EnvioDeDadosRecord:
        """Confere o tamanho e calcula o SHA-256 do conteúdo (lendo e decifrando tudo uma vez)."""
        envio = self.ver(automation_id, envio_id, travar=True)
        if envio.concluido_em is not None:
            return envio
        if envio.recebido != envio.tamanho:
            raise DadosRecusados(f"Faltam {envio.tamanho - envio.recebido} bytes: continue o envio.", 409,
                                 "ENVIO_INCOMPLETO")
        resumo = hashlib.sha256()
        total = 0
        for parte in self.ler(envio):
            resumo.update(parte)
            total += len(parte)
        if total != envio.tamanho:
            raise DadosRecusados("O arquivo guardado não confere com o tamanho: escolha o arquivo de novo.", 409,
                                 "ENVIO_CORROMPIDO")
        envio.sha256 = resumo.hexdigest()
        envio.concluido_em = self._agora()
        self._registrar(ator, "dados.envio_concluido", envio, {"sha256": envio.sha256})
        return envio

    def descartar(self, automation_id: int, envio_id: str, ator: Any) -> None:
        envio = self.ver(automation_id, envio_id, travar=True)
        self.apagar(envio, "descartado")
        self._registrar(ator, "dados.envio_descartado", envio)

    # -- a preparação e o Agent usam ---------------------------------------------------------------------------------
    def para_restaurar(self, automation_id: int, envio_id: Any) -> EnvioDeDadosRecord:
        """O envio pronto para virar a origem de um ``restaurar`` (concluído e dentro da validade)."""
        envio = self.ver(automation_id, str(envio_id or ""))
        if envio.concluido_em is None or not envio.sha256:
            raise DadosRecusados("O envio do dump ainda não terminou: espere chegar 100%.", 409, "ENVIO_INCOMPLETO")
        if envio.expira_em <= self._agora():
            raise DadosRecusados("O dump enviado venceu: escolha o arquivo de novo.", 410, "ENVIO_VENCIDO")
        return envio

    @staticmethod
    def origem(envio: EnvioDeDadosRecord) -> dict[str, Any]:
        """``argumentos.origem`` do passo ``restaurar`` (``contracts/dados/v1/pedido.schema.json``)."""
        return {"tipo": "envio", "id": envio.id, "sha256": envio.sha256, "tamanho": envio.tamanho, "nome": envio.nome}

    def da_operacao(self, operacao_id: str, machine_id: str) -> EnvioDeDadosRecord | None:
        """O envio que esta operação restaura, para o Agent da máquina dela baixar (operação em andamento)."""
        operacao = self.db.get(OperacaoDeDadosRecord, operacao_id)
        if (operacao is None or operacao.estado != "em_andamento" or operacao.origem_machine_id != machine_id
                or not (operacao.argumentos or {}).get("envio_id")):
            return None
        envio = self.db.get(EnvioDeDadosRecord, operacao.argumentos["envio_id"])
        if envio is None or envio.apagado_em is not None or envio.concluido_em is None:
            return None
        return envio

    def ler(self, envio: EnvioDeDadosRecord) -> Iterator[bytes]:
        """O conteúdo decifrado, parte a parte. Arquivo mexido (parte trocada, cortada ou alterada) para com erro."""
        chave = self._chave(envio)
        with self._arquivo(envio).open("rb") as entrada:
            if entrada.read(len(CABECALHO)) != CABECALHO:
                raise DadosRecusados("O arquivo guardado não é um envio do Portal.", 409, "ENVIO_CORROMPIDO")
            for indice in range(envio.partes):
                cabeca = entrada.read(4)
                if len(cabeca) != 4:
                    raise DadosRecusados("O arquivo guardado está incompleto.", 409, "ENVIO_CORROMPIDO")
                (tamanho,) = struct.unpack(">I", cabeca)
                nonce = entrada.read(12)
                cifrado = entrada.read(tamanho)
                if len(nonce) != 12 or len(cifrado) != tamanho:
                    raise DadosRecusados("O arquivo guardado está incompleto.", 409, "ENVIO_CORROMPIDO")
                try:
                    yield chave.decrypt(nonce, cifrado, self._aad(envio.id, indice))
                except InvalidTag:
                    raise DadosRecusados("O arquivo guardado não confere (foi alterado).", 409,
                                         "ENVIO_CORROMPIDO") from None

    def apagar(self, envio: EnvioDeDadosRecord, motivo: str) -> None:
        try:
            self._arquivo(envio).unlink(missing_ok=True)
        except OSError:
            pass  # a limpeza tenta de novo: o registro continua sem apagado_em
        else:
            envio.apagado_em = self._agora()
            self._registrar(None, "dados.envio_apagado", envio, {"motivo": motivo})

    def extrair(self, envio_id: str, nome: str, limite: int) -> bytes | None:
        """Um arquivo de dentro do dump guardado (ADR-076: o ``empresas.db`` para o cadastro de itens), pelo nome base,
        sem diferenciar maiúsculas. O dump é um ``.zip`` (o navegador empacota os bancos) ou o próprio arquivo. Decifra
        para um temporário (o dump pode ter gigabytes) e lê só o arquivo pedido, até ``limite`` bytes. ``None``: não
        está lá, é maior que o limite, ou o guardado já não existe."""
        import tempfile
        import zipfile

        envio = self.db.get(EnvioDeDadosRecord, envio_id)
        if envio is None or envio.apagado_em is not None or not self._arquivo(envio).exists():
            return None
        alvo = nome.lower()
        with tempfile.TemporaryFile() as temporario:
            for parte in self.ler(envio):
                temporario.write(parte)
            temporario.seek(0)
            if zipfile.is_zipfile(temporario):
                temporario.seek(0)
                with zipfile.ZipFile(temporario) as pacote:
                    membro = next((m for m in pacote.infolist() if not m.is_dir()
                                   and m.filename.replace("\\", "/").rsplit("/", 1)[-1].lower() == alvo), None)
                    if membro is None or membro.file_size > limite:
                        return None
                    with pacote.open(membro) as arquivo:
                        conteudo = arquivo.read(limite + 1)
                    return conteudo if len(conteudo) <= limite else None
            if envio.nome.lower() != alvo or envio.tamanho > limite:
                return None
            temporario.seek(0)
            return temporario.read(limite + 1)[:limite]

    def apagar_por_id(self, envio_id: str, motivo: str) -> None:
        envio = self.db.get(EnvioDeDadosRecord, envio_id)
        if envio is not None and envio.apagado_em is None:
            self.apagar(envio, motivo)

    def ligar_a_operacao(self, envio: EnvioDeDadosRecord, operacao_id: str) -> None:
        envio.operacao_id = operacao_id

    def limpar(self) -> int:
        """Apaga os envios vencidos que nenhuma operação em andamento está usando. Devolve quantos."""
        agora = self._agora()
        apagados = 0
        for envio in self.db.scalars(select(EnvioDeDadosRecord).where(EnvioDeDadosRecord.apagado_em.is_(None),
                                                                        EnvioDeDadosRecord.expira_em <= agora)):
            operacao = self.db.get(OperacaoDeDadosRecord, envio.operacao_id) if envio.operacao_id else None
            if operacao is not None and operacao.estado in ("em_andamento", "recuperando"):
                continue
            self.apagar(envio, "venceu")
            apagados += int(envio.apagado_em is not None)
        return apagados


def montar_envios(db: Session) -> EnviosDeDados:
    from modules.storage.dados.repositorio import SqlAlchemyDados

    repo = SqlAlchemyDados(db)

    def auditar(ator: Any, acao: str, recurso: str, depois: dict[str, Any] | None = None) -> None:
        repo.auditar(ator, acao, recurso, depois)

    return EnviosDeDados(db, auditar=auditar)
