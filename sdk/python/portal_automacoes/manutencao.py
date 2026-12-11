"""``portal-automacoes manutencao``: as rotinas de manutenção dos dados da automação (0.13.0; contrato dados/v1).

    portal-automacoes manutencao <acao> [pasta] [--json] [--arquivo F] [--identidade U] [--nova-identidade U]
                                 [--estrutura-alvo N] [--substituir]

O Agent roda, no venv da versão instalada, na conta que executa e com ``PORTAL_PASTA_DE_DADOS``:
``python -I -B -X utf8 -c <partida> <resultado.json> manutencao <acao> <pasta da versão> --json [opções]``.

As ações são as de ``manutencao`` no ``automation.yaml`` (``inicializar``, ``backup``, ``restaurar``, ``migrar``,
``validar``, ``verificar_estrutura``, ``diagnosticar``, ``replicar``), cada uma ``modulo:funcao`` que recebe o
contexto ``m`` (``Manutencao``), mais ``testar_backup``, montada aqui com a ``restaurar`` e a ``validar`` declaradas.
O módulo vem do pacote da versão; ``portal_automacoes.dados.padrao`` traz as rotinas prontas para SQLite e arquivos.

Regras que valem qualquer que seja a rotina:

- sem a rotina declarada: ``DADOS_ROTINA_AUSENTE``; exceção na rotina: ``DADOS_ROTINA_FALHOU`` (a mensagem nunca leva
  valor de variável de ambiente nem segredo);
- ``validar``: sem dados, ``DADOS_SEM_DADOS``; identidade lida diferente de ``--identidade``,
  ``DADOS_IDENTIDADE_DIFERENTE``; estrutura dos dados maior que ``persistencia.estrutura``,
  ``DADOS_ESTRUTURA_INCOMPATIVEL``; menor, ``DADOS_MIGRACAO_PENDENTE``;
- ``inicializar`` e ``restaurar`` com dados presentes e sem ``--substituir``: ``DADOS_JA_EXISTEM`` (a presença vem da
  ``validar`` declarada, ou da leitura padrão). Exceção: ``inicializar`` **adota** dados sem identidade (de antes de o
  Portal administrar) gravando só a identidade; com a mesma identidade não faz nada; com outra,
  ``DADOS_IDENTIDADE_DIFERENTE``;
- ``backup``: no fim, o arquivo precisa existir; tamanho e SHA-256 são calculados aqui;
- ``restaurar`` com ``--nova-identidade``: os dados restaurados ficam com ela (uma cópia independente nunca fica com
  a identidade oficial); o resultado é conferido lendo os dados de novo;
- ``migrar`` até ``--estrutura-alvo`` (sem ela, ``persistencia.estrutura``): antes, um backup de proteção feito aqui
  com a ``backup`` declarada, em ``.protecao`` dentro da pasta de dados, mostrado no resultado como ``arquivo``; sem
  ele, ``m.aplicar_migracoes`` recusa;
- ``testar_backup``: restaura numa pasta temporária e roda a ``validar`` lá; os dados reais não são tocados.

Saída (``biason-manutencao/1``): ``{formato, acao, ok, codigo?, mensagem, identidade, estrutura, dados_presentes,
arquivo?: {caminho, tamanho, sha256}, verificacoes: [{nome, ok, detalhe}]}``. Sai com 0 só quando ``ok``.
"""

from __future__ import annotations

import argparse
import contextlib
import inspect
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, NoReturn

from .configuracao import PASTA_DE_DADOS
from .dados.conjunto import ErroDosDados, descricao_do_arquivo, identidade_valida
from .manifesto import ManifestoInvalido, ler_manifesto

FORMATO = "biason-manutencao/1"
ACOES_DECLARADAS = ("inicializar", "backup", "restaurar", "migrar", "validar", "verificar_estrutura", "diagnosticar",
                    "replicar")
ACOES = (*ACOES_DECLARADAS, "testar_backup")
PASTA_DA_PROTECAO = ".protecao"
ROTINA_PADRAO_DE_LEITURA = "portal_automacoes.dados.padrao:validar"
MAXIMO_DE_VERIFICACOES = 40
_SEM = object()
_CREDENCIAL_EM_ENDERECO = re.compile(r"(://)[^/@\s:]+:[^@\s/]+@")

registro = logging.getLogger("portal_automacoes.manutencao")


# -- o contexto que a rotina recebe ---------------------------------------------------------------------------------

class Manutencao:
    """O ``m`` das rotinas de manutenção: o pedido, a pasta de dados e como devolver o resultado."""

    def __init__(self, acao: str, pasta: Path, manifesto: Mapping[str, Any], pasta_de_dados: Path, *,
                 arquivo: Path | None = None, identidade: str | None = None, nova_identidade: str | None = None,
                 estrutura_alvo: int | None = None, substituir: bool = False, protecao: dict[str, Any] | None = None,
                 adocao: bool = False) -> None:
        self.acao = acao
        self.pasta = Path(pasta)
        self.manifesto = dict(manifesto)
        persistencia = manifesto.get("persistencia")
        self.persistencia: dict[str, Any] = dict(persistencia) if isinstance(persistencia, dict) else {"tipo": "nenhuma"}
        estrutura = self.persistencia.get("estrutura")
        self.estrutura_esperada: int | None = estrutura if isinstance(estrutura, int) else None
        self.pasta_de_dados = Path(pasta_de_dados)
        self.arquivo = Path(arquivo) if arquivo is not None else None
        self.identidade = identidade
        self.nova_identidade = nova_identidade
        self.estrutura_alvo = estrutura_alvo
        self.substituir = substituir
        self.protecao = protecao  # o backup de proteção feito antes (migrar): {caminho, tamanho, sha256}
        self.adocao = adocao  # inicializar sobre dados sem identidade: só grava a identidade
        self.logger = registro
        self.verificacoes: list[dict[str, Any]] = []
        self.informado: dict[str, Any] = {}
        self._gerada: str | None = None

    def conferir(self, nome: str, ok: Any, detalhe: Any = None) -> bool:
        """Registra uma verificação. Alguma com ``ok`` falso deixa o resultado com ``ok: false``."""
        self.verificacoes.append({"nome": _curto(nome, 120), "ok": bool(ok),
                                  "detalhe": None if detalhe is None else _curto(detalhe)})
        return bool(ok)

    def informar(self, *, identidade: Any = _SEM, estrutura: Any = _SEM, dados_presentes: Any = _SEM) -> None:
        """O que a rotina leu de dentro dos dados (a identidade, a versão da estrutura e se há dados)."""
        for chave, valor in (("identidade", identidade), ("estrutura", estrutura), ("dados_presentes", dados_presentes)):
            if valor is not _SEM:
                self.informado[chave] = valor

    def falhar(self, codigo: str, mensagem: str) -> NoReturn:
        """Termina a rotina com o código do contrato (``DADOS_*``) e o motivo (sem valor sensível)."""
        raise ErroDosDados(codigo, mensagem)

    def log(self, texto: str) -> None:
        self.logger.info(_curto(texto))

    def conjunto(self) -> Any:
        """As partes do conjunto (``persistencia.arquivos``) nesta pasta de dados."""
        from .dados.conjunto import Conjunto

        return Conjunto(self.pasta_de_dados, self.persistencia)

    def identidade_para_gravar(self) -> str:
        """A identidade que ``inicializar`` e ``restaurar`` gravam: a nova, senão a do conjunto, senão uma gerada."""
        if self.nova_identidade or self.identidade:
            return str(self.nova_identidade or self.identidade)
        self._gerada = self._gerada or str(uuid.uuid4())
        return self._gerada

    def aplicar_migracoes(self, passos: Mapping[int, Callable[..., Any]]) -> None:
        """Leva os dados até a estrutura pedida, um passo por vez: ``{2: passo_2, 3: passo_3}``.

        Em banco SQLite, cada passo recebe a conexão (``passo(conexao)`` ou ``passo(conexao, caminho_relativo)``) e roda
        numa transação, com a versão da estrutura subindo junto (tabela da marca e ``user_version``): deu erro, aquele
        passo volta inteiro. Não use ``executescript`` (ele confirma a transação no meio). Só arquivos: o passo recebe a
        pasta de dados. Recusa sem o backup de proteção (feito pela ``portal-automacoes manutencao migrar``)."""
        from .dados import sqlite as _sqlite

        if self.protecao is None:
            self.falhar("DADOS_ROTINA_FALHOU", "migração sem o backup de proteção: rode pela 'portal-automacoes "
                                               "manutencao migrar', que faz a proteção antes")
        alvo = self.estrutura_alvo if self.estrutura_alvo is not None else self.estrutura_esperada
        if alvo is None:
            self.falhar("DADOS_PEDIDO_INVALIDO", "sem a estrutura de destino (--estrutura-alvo ou persistencia.estrutura)")
        conjunto = self.conjunto()
        bancos = [p for p in conjunto.bancos if conjunto.presente(p)]
        atuais: dict[str, int] = {}
        for parte in bancos:
            atuais[parte.caminho] = _sqlite.ler_marca(parte.em(conjunto.pasta))[1] or 0
        if not bancos:
            marca = conjunto.ler_marca() or {}
            atuais["portal-conjunto.json"] = int(marca.get("estrutura") or 0)
        for nome, atual in atuais.items():
            if atual > alvo:
                self.falhar("DADOS_ESTRUTURA_INCOMPATIVEL", f"{nome} está na estrutura {atual}, acima de {alvo}")
            faltam = [n for n in range(atual + 1, alvo + 1) if n not in passos]
            if faltam:
                self.falhar("DADOS_ROTINA_FALHOU", f"falta o passo da estrutura {faltam[0]} (de {atual} para {alvo}) em "
                                                   "m.aplicar_migracoes")
        for parte in bancos:
            conexao = _sqlite.conectar(parte.em(conjunto.pasta))
            try:
                identidade = _sqlite.marca_da_conexao(conexao)[0]
                for numero in range(atuais[parte.caminho] + 1, alvo + 1):
                    conexao.execute("BEGIN IMMEDIATE")
                    try:
                        _chamar_passo(passos[numero], conexao, parte.caminho)
                        if not conexao.in_transaction:
                            raise sqlite3.OperationalError("o passo confirmou a transação no meio (executescript?)")
                        _sqlite.gravar_marca(conexao, identidade, numero)
                        conexao.execute("COMMIT")
                    except BaseException:
                        if conexao.in_transaction:
                            conexao.execute("ROLLBACK")
                        raise
                    self.conferir(f"{parte.caminho}: estrutura {numero}", True, "passo aplicado")
            finally:
                conexao.close()
        if not bancos:
            for numero in range(atuais["portal-conjunto.json"] + 1, alvo + 1):
                passos[numero](self.pasta_de_dados)
                marca = conjunto.ler_marca() or {}
                conjunto.gravar_marca(marca.get("identidade"), numero)
                self.conferir(f"estrutura {numero}", True, "passo aplicado")
        elif conjunto.usa_marca and conjunto.marca.is_file():
            conjunto.gravar_marca((conjunto.ler_marca() or {}).get("identidade"), alvo)


def _chamar_passo(passo: Callable[..., Any], conexao: Any, relativo: str) -> None:
    try:
        parametros = [p for p in inspect.signature(passo).parameters.values()
                      if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD, p.VAR_POSITIONAL)]
    except (TypeError, ValueError):
        parametros = []
    if len(parametros) >= 2 or any(p.kind == p.VAR_POSITIONAL for p in parametros):
        passo(conexao, relativo)
    else:
        passo(conexao)


# -- a rodada -------------------------------------------------------------------------------------------------------

@dataclass
class Saida:
    ok: bool
    codigo: str | None
    mensagem: str


def rodar(acao: str, pasta: Path | str, *, arquivo: Path | str | None = None, identidade: str | None = None,
          nova_identidade: str | None = None, estrutura_alvo: int | None = None, substituir: bool = False,
          ambiente: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Roda a ação e devolve o resultado (o mesmo que ``--json`` imprime)."""
    env = os.environ if ambiente is None else ambiente
    rodada = _Rodada(acao, Path(pasta).resolve(), env)
    try:
        rodada.preparar(arquivo, identidade, nova_identidade, estrutura_alvo, substituir)
        rodada.executar()
    except ErroDosDados as exc:
        rodada.terminar(False, exc.codigo, exc.mensagem)
    return rodada.resultado()


class _Rodada:
    def __init__(self, acao: str, pasta: Path, ambiente: Mapping[str, str]) -> None:
        self.acao = acao
        self.pasta = pasta
        self.ambiente = ambiente
        self.manifesto: dict[str, Any] = {}
        self.rotinas: dict[str, str] = {}
        self.saida = Saida(False, "DADOS_ROTINA_FALHOU", "não terminou")
        self.lido: dict[str, Any] = {"identidade": None, "estrutura": None, "dados_presentes": False}
        self.arquivo_do_resultado: dict[str, Any] | None = None
        self.verificacoes: list[dict[str, Any]] = []

    # -- o pedido -------------------------------------------------------------------------------------------------
    def preparar(self, arquivo: Any, identidade: Any, nova: Any, estrutura_alvo: Any, substituir: bool) -> None:
        if self.acao not in ACOES:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"ação desconhecida: {self.acao}")
        try:
            manifesto = ler_manifesto(self.pasta)
        except ManifestoInvalido as exc:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", str(exc)) from exc
        if manifesto is None:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"falta o automation.yaml em {self.pasta}")
        self.manifesto = manifesto
        bloco = manifesto.get("manutencao")
        self.rotinas = {k: str(v) for k, v in (bloco.items() if isinstance(bloco, dict) else []) if isinstance(v, str)}
        self.identidade = self._uuid(identidade, "--identidade")
        self.nova = self._uuid(nova, "--nova-identidade")
        if self.nova is not None and self.nova == self.identidade:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", "a nova identidade é igual à do conjunto: uma cópia independente "
                                                        "precisa de outra")
        self.arquivo = Path(arquivo) if arquivo else None
        self.estrutura_alvo = estrutura_alvo
        self.substituir = bool(substituir)
        dados = self.ambiente.get(PASTA_DE_DADOS)
        if not dados:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"falta {PASTA_DE_DADOS}: o Agent entrega a pasta de dados da "
                                                        "automação; fora dele, defina a variável")
        self.pasta_de_dados = Path(dados)
        persistencia = manifesto.get("persistencia")
        self.estrutura_esperada = (persistencia.get("estrutura") if isinstance(persistencia, dict)
                                   and isinstance(persistencia.get("estrutura"), int) else None)

    @staticmethod
    def _uuid(valor: Any, opcao: str) -> str | None:
        if valor in (None, ""):
            return None
        lido = identidade_valida(valor)
        if lido is None:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", f"{opcao} precisa ser um UUID")
        return lido

    def contexto(self, acao: str, **mudancas: Any) -> Manutencao:
        valores = dict(arquivo=self.arquivo, identidade=self.identidade, nova_identidade=self.nova,
                       estrutura_alvo=self.estrutura_alvo, substituir=self.substituir)
        valores.update(mudancas)
        pasta_de_dados = valores.pop("pasta_de_dados", self.pasta_de_dados)
        return Manutencao(acao, self.pasta, self.manifesto, pasta_de_dados, **valores)

    # -- rodar uma rotina -----------------------------------------------------------------------------------------
    def rotina(self, acao: str) -> str:
        funcao = self.rotinas.get(acao)
        if not funcao:
            raise ErroDosDados("DADOS_ROTINA_AUSENTE", f"a versão não declara a rotina manutencao.{acao}")
        return funcao

    def chamar(self, funcao: str, m: Manutencao) -> Saida:
        """Roda ``funcao(m)``. A saída padrão da rotina vai para o erro padrão: a padrão é só do resultado."""
        from .prontidao import carregar_funcao

        try:
            with contextlib.redirect_stdout(sys.stderr):
                carregar_funcao(self.pasta, funcao)(m)
        except ErroDosDados as exc:
            return Saida(False, exc.codigo, self.mascarar(exc.mensagem))
        except Exception as exc:  # noqa: BLE001 - erro da rotina é o resultado da rotina
            registro.warning("a rotina %s falhou: %s", funcao, type(exc).__name__)
            return Saida(False, "DADOS_ROTINA_FALHOU",
                         self.mascarar(f"a rotina {funcao} falhou: {type(exc).__name__}: {exc}"))
        falhas = [v["nome"] for v in m.verificacoes if not v["ok"]]
        if falhas:
            return Saida(False, "DADOS_ROTINA_FALHOU", f"{len(falhas)} verificação(ões) falharam: {', '.join(falhas[:5])}")
        return Saida(True, None, "ok")

    def sondar(self, pasta_de_dados: Path | None = None) -> tuple[Saida, Manutencao]:
        """O estado dos dados, só lendo: a ``validar`` declarada, senão a leitura padrão do SDK."""
        m = self.contexto("validar", identidade=None, nova_identidade=None, substituir=False,
                          pasta_de_dados=pasta_de_dados or self.pasta_de_dados)
        funcao = self.rotinas.get("validar") or ROTINA_PADRAO_DE_LEITURA
        if funcao == ROTINA_PADRAO_DE_LEITURA and not isinstance(self.manifesto.get("persistencia"), dict):
            return Saida(True, None, "ok"), m
        saida = self.chamar(funcao, m)
        if "dados_presentes" not in m.informado:
            try:
                m.informado["dados_presentes"] = m.conjunto().presentes()
            except ErroDosDados:
                m.informado["dados_presentes"] = False
        return saida, m

    def absorver(self, m: Manutencao, prefixo: str = "") -> None:
        for v in m.verificacoes:
            self.verificacoes.append({**v, "nome": _curto(prefixo + v["nome"], 120)})
        for chave in ("identidade", "estrutura", "dados_presentes"):
            if chave in m.informado:
                self.lido[chave] = m.informado[chave]

    def terminar(self, ok: bool, codigo: str | None, mensagem: str) -> None:
        self.saida = Saida(ok, None if ok else codigo or "DADOS_ROTINA_FALHOU", self.mascarar(mensagem))

    # -- as ações -------------------------------------------------------------------------------------------------
    def executar(self) -> None:
        proprias = {"validar": self._validar, "inicializar": self._inicializar, "backup": self._backup,
                    "restaurar": self._restaurar, "migrar": self._migrar, "testar_backup": self._testar_backup}
        proprias.get(self.acao, self._simples)()

    def _validar(self) -> None:
        m = self.contexto("validar")
        saida = self.chamar(self.rotina("validar"), m)
        self.absorver(m)
        if "dados_presentes" not in m.informado:
            self.lido["dados_presentes"] = bool(self.lido.get("identidade")) or self._presentes_pela_leitura_padrao()
        if not saida.ok:
            return self.terminar(False, saida.codigo, saida.mensagem)
        problema = self.conferir_dados(exigir_dados=True)
        if problema:
            return self.terminar(False, *problema)
        self.terminar(True, None, self._resumo("dados conferidos"))

    def conferir_dados(self, *, exigir_dados: bool) -> tuple[str, str] | None:
        lida, estrutura = self.lido.get("identidade"), self.lido.get("estrutura")
        if exigir_dados and not self.lido.get("dados_presentes"):
            return "DADOS_SEM_DADOS", "ainda não há dados: inicialize, importe ou receba de outra máquina"
        if self.identidade is not None and identidade_valida(lida) != self.identidade:
            if lida is None:
                return ("DADOS_IDENTIDADE_DIFERENTE", "os dados não têm identidade (são de antes de o Portal administrar): "
                                                      "rode inicializar com --identidade para adotá-los")
            return "DADOS_IDENTIDADE_DIFERENTE", "os dados desta pasta são de outro conjunto (identidade diferente)"
        if self.estrutura_esperada is not None and isinstance(estrutura, int):
            if estrutura > self.estrutura_esperada:
                return ("DADOS_ESTRUTURA_INCOMPATIVEL", f"os dados estão na estrutura {estrutura} e esta versão espera "
                                                        f"{self.estrutura_esperada}: a versão é mais antiga que os dados")
            if estrutura < self.estrutura_esperada:
                return ("DADOS_MIGRACAO_PENDENTE", f"os dados estão na estrutura {estrutura} e esta versão espera "
                                                   f"{self.estrutura_esperada}: falta migrar")
        return None

    def _simples(self) -> None:
        m = self.contexto(self.acao)
        saida = self.chamar(self.rotina(self.acao), m)
        self.absorver(m)
        if saida.ok and self.acao == "verificar_estrutura":
            problema = self.conferir_dados(exigir_dados=False)
            if problema:
                return self.terminar(False, *problema)
        self.terminar(saida.ok, saida.codigo, saida.mensagem if not saida.ok else self._resumo(f"{self.acao} ok"))

    def _backup(self) -> None:
        funcao = self.rotina("backup")
        if self.arquivo is None:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", "backup sem --arquivo: diga onde gravar")
        if self.arquivo.exists():
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", "o arquivo do backup já existe: um backup nunca grava por cima")
        m = self.contexto("backup")
        saida = self.chamar(funcao, m)
        self.absorver(m)
        if not saida.ok:
            return self.terminar(False, saida.codigo, saida.mensagem)
        if not self.arquivo.is_file():
            return self.terminar(False, "DADOS_ROTINA_FALHOU", "a rotina de backup terminou sem gerar o arquivo")
        self.arquivo_do_resultado = descricao_do_arquivo(self.arquivo)
        self.completar_leitura(m)
        self.terminar(True, None, self._resumo("backup gerado"))

    def _restaurar(self) -> None:
        funcao = self.rotina("restaurar")
        if self.arquivo is None or not self.arquivo.exists():
            raise ErroDosDados("DADOS_ORIGEM_INACESSIVEL", "o arquivo a restaurar não existe ou não está acessível")
        antes, lido = self.sondar()
        self.absorver(lido, "antes: ")
        presentes = bool(lido.informado.get("dados_presentes"))
        if not antes.ok and not self.substituir:
            return self.terminar(False, antes.codigo, antes.mensagem)
        if presentes and not self.substituir:
            return self.terminar(False, "DADOS_JA_EXISTEM", "já há dados nesta pasta: restaurar só com --substituir "
                                                            "(o Portal faz a proteção antes)")
        m = self.contexto("restaurar")
        saida = self.chamar(funcao, m)
        self.absorver(m)
        if not saida.ok:
            return self.terminar(False, saida.codigo, saida.mensagem)
        self.depois(self.nova or self.identidade, "a restauração")

    def _inicializar(self) -> None:
        funcao = self.rotina("inicializar")
        antes, lido = self.sondar()
        self.absorver(lido, "antes: ")
        if not antes.ok and not self.substituir:
            return self.terminar(False, antes.codigo, antes.mensagem)
        presentes = bool(lido.informado.get("dados_presentes"))
        atual = identidade_valida(lido.informado.get("identidade"))
        esperada = self.nova or self.identidade
        adocao = False
        if presentes and not self.substituir:
            if atual is None:
                adocao = True
            elif esperada is None:
                return self.terminar(False, "DADOS_JA_EXISTEM", "já há dados inicializados nesta pasta: substituir só "
                                                                "com --substituir")
            elif atual != esperada:
                return self.terminar(False, "DADOS_IDENTIDADE_DIFERENTE", "já há dados de outro conjunto nesta pasta")
            else:
                self.verificacoes.append({"nome": "inicializar", "ok": True,
                                          "detalhe": "já inicializado com esta identidade: nada mudou"})
                return self.terminar(True, None, self._resumo("já inicializado"))
        m = self.contexto("inicializar", adocao=adocao)
        saida = self.chamar(funcao, m)
        self.absorver(m)
        if not saida.ok:
            return self.terminar(False, saida.codigo, saida.mensagem)
        if adocao:
            self.verificacoes.append({"nome": "adoção", "ok": True,
                                      "detalhe": "dados existentes adotados: identidade gravada, nada mais mudou"})
        self.depois(m.identidade_para_gravar(), "a inicialização", "adotados" if adocao else "inicializados")

    def _migrar(self) -> None:
        funcao = self.rotina("migrar")
        alvo = self.estrutura_alvo if self.estrutura_alvo is not None else self.estrutura_esperada
        if alvo is None:
            raise ErroDosDados("DADOS_PEDIDO_INVALIDO", "sem a estrutura de destino (--estrutura-alvo ou "
                                                        "persistencia.estrutura)")
        antes, lido = self.sondar()
        self.absorver(lido)
        if not antes.ok:
            return self.terminar(False, antes.codigo, antes.mensagem)
        if not self.lido.get("dados_presentes"):
            return self.terminar(False, "DADOS_SEM_DADOS", "não há dados para migrar")
        if self.identidade is not None and identidade_valida(self.lido.get("identidade")) != self.identidade:
            return self.terminar(False, "DADOS_IDENTIDADE_DIFERENTE", "os dados desta pasta são de outro conjunto")
        atual = self.lido.get("estrutura") or 0
        if atual > alvo:
            return self.terminar(False, "DADOS_ESTRUTURA_INCOMPATIVEL", f"os dados estão na estrutura {atual}, acima de "
                                                                        f"{alvo}")
        if atual == alvo:
            return self.terminar(True, None, f"os dados já estão na estrutura {alvo}: nada a migrar")
        if not self.rotinas.get("backup"):
            raise ErroDosDados("DADOS_ROTINA_AUSENTE", "migrar precisa da rotina manutencao.backup para a proteção antes")
        self.arquivo_do_resultado = self.proteger()
        self.verificacoes.append({"nome": "proteção", "ok": True, "detalhe": "backup de proteção feito antes de migrar"})
        m = self.contexto("migrar", estrutura_alvo=alvo, protecao=self.arquivo_do_resultado)
        saida = self.chamar(funcao, m)
        self.absorver(m)
        if not saida.ok:
            return self.terminar(False, saida.codigo, saida.mensagem + " (a proteção está no arquivo do resultado)")
        depois, relido = self.sondar()
        self.absorver(relido, "depois: ")
        if not depois.ok:
            return self.terminar(False, depois.codigo, depois.mensagem)
        if relido.informado.get("estrutura") != alvo:
            return self.terminar(False, "DADOS_ROTINA_FALHOU", f"a migração terminou na estrutura "
                                                               f"{relido.informado.get('estrutura')}, não em {alvo}")
        self.terminar(True, None, self._resumo(f"migrado da estrutura {atual} para {alvo}"))

    def _testar_backup(self) -> None:
        restaurar, validar = self.rotina("restaurar"), self.rotina("validar")
        if self.arquivo is None or not self.arquivo.is_file():
            raise ErroDosDados("DADOS_ORIGEM_INACESSIVEL", "o backup a testar não existe ou não está acessível")
        self.arquivo_do_resultado = descricao_do_arquivo(self.arquivo)
        temporaria = Path(tempfile.mkdtemp(prefix="teste-backup-"))
        anterior = os.environ.get(PASTA_DE_DADOS)
        os.environ[PASTA_DE_DADOS] = str(temporaria)  # rotina que lê a variável direto também cai na temporária
        try:
            m = self.contexto("restaurar", pasta_de_dados=temporaria, nova_identidade=None, substituir=False)
            saida = self.chamar(restaurar, m)
            self.absorver(m, "restaurar: ")
            if not saida.ok:
                return self.terminar(False, saida.codigo, saida.mensagem)
            v = self.contexto("validar", pasta_de_dados=temporaria)
            saida = self.chamar(validar, v)
            self.absorver(v, "validar: ")
            if not saida.ok:
                return self.terminar(False, saida.codigo, saida.mensagem)
            if "dados_presentes" not in v.informado:
                self.lido["dados_presentes"] = bool(self.lido.get("identidade"))
            problema = self.conferir_dados(exigir_dados=True)
            if problema and problema[0] != "DADOS_MIGRACAO_PENDENTE":  # backup antigo restaura e depois migra
                return self.terminar(False, *problema)
            self.terminar(True, None, self._resumo("o backup restaura e passa na validação"))
        finally:
            if anterior is None:
                os.environ.pop(PASTA_DE_DADOS, None)
            else:
                os.environ[PASTA_DE_DADOS] = anterior
            shutil.rmtree(temporaria, ignore_errors=True)

    # -- apoio ----------------------------------------------------------------------------------------------------
    def depois(self, esperada: str | None, oque: str, como: str = "restaurados") -> None:
        """Lê os dados de novo e confere a identidade gravada."""
        saida, relido = self.sondar()
        self.absorver(relido, "depois: ")
        if not saida.ok:
            return self.terminar(False, saida.codigo, saida.mensagem)
        if esperada is not None and identidade_valida(relido.informado.get("identidade")) != esperada:
            return self.terminar(False, "DADOS_IDENTIDADE_DIFERENTE", f"depois de {oque}, a identidade lida nos dados "
                                                                      "não é a pedida")
        self.terminar(True, None, self._resumo(f"dados {como}"))

    def completar_leitura(self, m: Manutencao) -> None:
        if {"identidade", "estrutura", "dados_presentes"} <= set(m.informado):
            return
        saida, lido = self.sondar()
        if saida.ok:
            for chave in ("identidade", "estrutura", "dados_presentes"):
                if chave not in m.informado and chave in lido.informado:
                    self.lido[chave] = lido.informado[chave]

    def proteger(self) -> dict[str, Any]:
        """O backup de proteção, com a ``backup`` declarada, em ``.protecao`` dentro da pasta de dados."""
        instante = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        destino = self.pasta_de_dados / PASTA_DA_PROTECAO / f"{self.acao}-{instante}-{uuid.uuid4().hex[:6]}.zip"
        m = self.contexto("backup", arquivo=destino)
        saida = self.chamar(self.rotinas["backup"], m)
        if not saida.ok or not destino.is_file():
            raise ErroDosDados(saida.codigo or "DADOS_ROTINA_FALHOU",
                               f"o backup de proteção falhou, nada foi mudado: {saida.mensagem}")
        return descricao_do_arquivo(destino)

    def _presentes_pela_leitura_padrao(self) -> bool:
        try:
            from .dados.conjunto import Conjunto

            return Conjunto(self.pasta_de_dados, self.manifesto.get("persistencia")).presentes()
        except ErroDosDados:
            return False

    def _resumo(self, texto: str) -> str:
        partes = [texto]
        if self.lido.get("estrutura") is not None:
            partes.append(f"estrutura {self.lido['estrutura']}")
        return "; ".join(partes)

    def mascarar(self, texto: str) -> str:
        """Tira do texto o valor das variáveis declaradas em ``ambiente``, das que parecem sensíveis e a senha que
        estiver num endereço (``://usuario:senha@``)."""
        from .requisitos import sensivel

        declaradas = {str(v.get("nome")) for v in self.manifesto.get("ambiente") or [] if isinstance(v, dict)}
        valores = sorted({valor for nome, valor in self.ambiente.items()
                          if valor and len(valor) >= 4 and (nome in declaradas or sensivel(nome))}, key=len, reverse=True)
        for valor in valores:
            texto = texto.replace(valor, "***")
        return _curto(_CREDENCIAL_EM_ENDERECO.sub(r"\1***@", texto))

    def resultado(self) -> dict[str, Any]:
        verificacoes = self.verificacoes
        if len(verificacoes) > MAXIMO_DE_VERIFICACOES:  # as que falharam primeiro: são as que importam
            verificacoes = ([v for v in verificacoes if not v["ok"]] + [v for v in verificacoes if v["ok"]])
            verificacoes = verificacoes[:MAXIMO_DE_VERIFICACOES]
        identidade = identidade_valida(self.lido.get("identidade"))
        estrutura = self.lido.get("estrutura")
        dados = {"formato": FORMATO, "acao": self.acao, "ok": self.saida.ok}
        if not self.saida.ok:
            dados["codigo"] = self.saida.codigo
        dados.update(mensagem=self.saida.mensagem, identidade=identidade,
                     estrutura=estrutura if isinstance(estrutura, int) else None,
                     dados_presentes=bool(self.lido.get("dados_presentes")))
        if self.arquivo_do_resultado is not None:
            dados["arquivo"] = self.arquivo_do_resultado
        dados["verificacoes"] = verificacoes
        return dados


def _curto(texto: Any, limite: int = 500) -> str:
    texto = str(texto)
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


# -- linha de comando -----------------------------------------------------------------------------------------------

def formatar(resultado: dict[str, Any]) -> str:
    linhas = [f"Manutenção: {resultado['acao']} - {'OK' if resultado['ok'] else 'FALHOU ' + str(resultado.get('codigo'))}",
              resultado["mensagem"]]
    linhas.append(f"identidade: {resultado['identidade']}; estrutura: {resultado['estrutura']}; "
                  f"dados presentes: {'sim' if resultado['dados_presentes'] else 'não'}")
    if resultado.get("arquivo"):
        a = resultado["arquivo"]
        linhas.append(f"arquivo: {a['caminho']} ({a['tamanho']} bytes, sha256 {a['sha256']})")
    for v in resultado["verificacoes"]:
        linhas.append(f"  {'OK   ' if v['ok'] else 'FALHA'} {v['nome']}" + (f": {v['detalhe']}" if v.get("detalhe") else ""))
    return "\n".join(linhas)


def main(acao: str, pasta: Path, *, em_json: bool = False, arquivo: Path | None = None, identidade: str | None = None,
         nova_identidade: str | None = None, estrutura_alvo: int | None = None, substituir: bool = False) -> int:
    if not logging.getLogger().handlers:
        logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    resultado = rodar(acao, pasta, arquivo=arquivo, identidade=identidade, nova_identidade=nova_identidade,
                      estrutura_alvo=estrutura_alvo, substituir=substituir)
    texto = json.dumps(resultado, ensure_ascii=False, indent=2) if em_json else formatar(resultado)
    try:
        print(texto)
    except UnicodeEncodeError:  # console antigo do Windows
        print(texto.encode(sys.stdout.encoding or "ascii", errors="replace").decode(sys.stdout.encoding or "ascii"))
    return 0 if resultado["ok"] else 1


def adicionar_comando(sub: Any) -> None:
    """O subcomando ``manutencao`` da ``portal-automacoes``."""
    s = sub.add_parser("manutencao", help="roda uma rotina de manutenção dos dados (validar, backup, restaurar, migrar...); "
                                          "sai com 1 se não deu certo")
    s.add_argument("acao", choices=ACOES, help="a rotina (as de manutencao: no automation.yaml, mais testar_backup)")
    s.add_argument("pasta", nargs="?", type=Path, default=Path("."), help="pasta da automação (padrão: a atual)")
    s.add_argument("--json", action="store_true", help="resultado em JSON (biason-manutencao/1, o que o Agent lê)")
    s.add_argument("--arquivo", type=Path, help="backup a gerar (backup) ou origem (restaurar, testar_backup)")
    s.add_argument("--identidade", help="a identidade (UUID) esperada do conjunto de dados")
    s.add_argument("--nova-identidade", help="restaurar como cópia independente, com esta identidade")
    s.add_argument("--estrutura-alvo", type=int, help="migrar até esta versão da estrutura (padrão: persistencia.estrutura)")
    s.add_argument("--substituir", action="store_true", help="inicializar ou restaurar por cima dos dados que existem")


def executar_comando(a: argparse.Namespace) -> int:
    return main(a.acao, a.pasta, em_json=a.json, arquivo=a.arquivo, identidade=a.identidade,
                nova_identidade=a.nova_identidade, estrutura_alvo=a.estrutura_alvo, substituir=a.substituir)
