"""As rotinas prontas de manutenção (0.13.0), para SQLite e arquivos, a partir de ``persistencia.arquivos``.

No ``automation.yaml`` 1.3, aponte direto para elas:

    persistencia: {tipo: banco_local, tecnologia: sqlite, estrutura: 1, arquivos: [dados/empresas.db]}
    manutencao:
      validar: portal_automacoes.dados.padrao:validar
      inicializar: portal_automacoes.dados.padrao:inicializar
      backup: portal_automacoes.dados.padrao:backup
      restaurar: portal_automacoes.dados.padrao:restaurar
      migrar: minha_automacao.dados:migrar      # os passos são da automação: m.aplicar_migracoes({2: ...})

Ou escreva a sua e chame estas dentro dela (ex.: ``inicializar`` que cria as tabelas depois de
``padrao.inicializar(m)``). Cada uma recebe o contexto ``m`` da ``portal-automacoes manutencao``.
"""

from __future__ import annotations

import shutil
import tempfile
import uuid
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import backup as _backup
from . import sqlite
from .conjunto import Conjunto, ErroDosDados, e_sqlite, identidade_valida


@dataclass
class Estado:
    identidade: str | None = None
    estrutura: int | None = None
    presentes: bool = False
    verificacoes: list[tuple[str, bool, str | None]] = field(default_factory=list)


def ler_estado(conjunto: Conjunto, raiz: Path | None = None, *, integridade: bool = True) -> Estado:
    """Lê de dentro dos dados a identidade e a estrutura de cada parte e confere que todas dizem o mesmo.
    ``integridade``: roda o ``integrity_check`` em cada banco. Problema: ``ErroDosDados`` (``DADOS_INTEGRIDADE``)."""
    raiz = raiz or conjunto.pasta
    estado = Estado()
    identidades: dict[str, str | None] = {}
    estruturas: dict[str, int | None] = {}
    for parte in conjunto.partes:
        if not conjunto.presente(parte, raiz):
            if parte.sqlite:
                identidades[parte.caminho] = estruturas[parte.caminho] = None
                estado.verificacoes.append((f"{parte.caminho}: presente", False, "o banco não existe"))
            else:
                estado.verificacoes.append((f"{parte.caminho}: presente", True, "ainda não existe (a automação cria)"))
            continue
        estado.presentes = True
        caminho = parte.em(raiz)
        if not parte.sqlite:
            estado.verificacoes.append((f"{parte.caminho}: presente", True, None))
            continue
        if integridade:
            ok, detalhe = sqlite.integridade(caminho)
            if not ok:
                raise ErroDosDados("DADOS_INTEGRIDADE", f"{parte.caminho} não passou no integrity_check: {detalhe}")
            estado.verificacoes.append((f"{parte.caminho}: integridade", True, "integrity_check ok"))
        identidades[parte.caminho], estruturas[parte.caminho] = sqlite.ler_marca(caminho)
    marca = conjunto.ler_marca(raiz)
    if marca is not None:
        estado.presentes = True
        identidades["portal-conjunto.json"] = marca.get("identidade")
        estruturas["portal-conjunto.json"] = marca.get("estrutura")
    if not estado.presentes:
        estado.verificacoes = []  # sem dados não é falha da leitura: quem decide é a ação (validar: DADOS_SEM_DADOS)
        return estado
    lidas = {i for i in identidades.values() if i is not None}
    if len(lidas) > 1 or (lidas and None in identidades.values()):
        sem = sorted(k for k, v in identidades.items() if v is None)
        raise ErroDosDados("DADOS_INTEGRIDADE", "as partes do conjunto não têm a mesma identidade"
                           + (f" (sem identidade: {', '.join(sem)})" if sem else ""))
    numeros = {e for e in estruturas.values() if e is not None}
    if len(numeros) > 1:
        raise ErroDosDados("DADOS_INTEGRIDADE", "as partes do conjunto estão em estruturas diferentes: "
                           + ", ".join(f"{k}={v}" for k, v in sorted(estruturas.items())))
    estado.identidade = identidade_valida(next(iter(lidas))) if lidas else None
    if lidas and estado.identidade is None:
        raise ErroDosDados("DADOS_INTEGRIDADE", "a identidade gravada nos dados não é um UUID")
    estado.estrutura = int(next(iter(numeros))) if numeros else None
    return estado


def _informar(m: Any, estado: Estado) -> None:
    for nome, ok, detalhe in estado.verificacoes:
        m.conferir(nome, ok, detalhe)
    m.informar(identidade=estado.identidade, estrutura=estado.estrutura, dados_presentes=estado.presentes)


# -- as rotinas ----------------------------------------------------------------------------------------------------

def validar(m: Any) -> None:
    """Lê a identidade e a estrutura de dentro dos dados e confere a integridade de cada banco. Não grava nada."""
    _informar(m, ler_estado(m.conjunto()))


def inicializar(m: Any) -> None:
    """Prepara o conjunto: cria os bancos (só com a marca) e as pastas que faltam e grava a identidade.

    Dados que já existem sem identidade (de antes de o Portal administrar) são **adotados**: só a marca é gravada,
    com a estrutura que o banco já diz (``user_version`` maior que 0) ou a de ``persistencia.estrutura``; nenhum outro
    dado muda. Com ``substituir`` (a proteção é feita antes, por quem pede), os dados atuais saem e o conjunto começa
    vazio."""
    conjunto = m.conjunto()
    conjunto.pasta.mkdir(parents=True, exist_ok=True)
    if m.substituir and conjunto.presentes():
        conjunto.apagar_partes()
        conjunto = m.conjunto()
    identidade = m.identidade_para_gravar()
    esperada = m.estrutura_esperada if m.estrutura_esperada is not None else 0
    estruturas: list[int] = []
    for parte in conjunto.partes:
        caminho = parte.em(conjunto.pasta)
        existia = conjunto.presente(parte)
        if parte.sqlite:
            lida_identidade, lida_estrutura = None, None
            if existia:
                ok, detalhe = sqlite.integridade(caminho)
                if not ok:
                    m.falhar("DADOS_INTEGRIDADE", f"{parte.caminho} não passou no integrity_check: {detalhe}")
                lida_identidade, lida_estrutura = sqlite.ler_marca(caminho)
                if lida_identidade is not None and identidade_valida(lida_identidade) != identidade:
                    m.falhar("DADOS_IDENTIDADE_DIFERENTE", f"{parte.caminho} já é de outro conjunto de dados")
            estrutura = lida_estrutura if lida_estrutura else esperada
            sqlite.marcar(caminho, identidade, estrutura)
            estruturas.append(estrutura)
            m.conferir(parte.caminho, True, "adotado: identidade gravada, nenhum outro dado mudou" if existia else
                       "criado")
        elif parte.pasta:
            caminho.mkdir(parents=True, exist_ok=True)
            m.conferir(parte.caminho, True, "adotada" if existia else "criada")
        else:
            m.conferir(parte.caminho, True, "adotado" if existia else "ainda não existe (a automação cria)")
    estrutura_geral = estruturas[0] if estruturas else esperada
    if conjunto.usa_marca:
        marca = conjunto.ler_marca() or {}
        if marca.get("identidade") and identidade_valida(marca.get("identidade")) != identidade:
            m.falhar("DADOS_IDENTIDADE_DIFERENTE", "o portal-conjunto.json já é de outro conjunto de dados")
        if not estruturas and isinstance(marca.get("estrutura"), int) and marca["estrutura"] > 0:
            estrutura_geral = marca["estrutura"]
        conjunto.gravar_marca(identidade, estrutura_geral)
    m.informar(identidade=identidade, estrutura=estrutura_geral, dados_presentes=True)


def backup(m: Any) -> None:
    """Gera o backup (``biason-backup/1``) em ``m.arquivo``: bancos pela API de backup do SQLite (consistente com a
    automação gravando) e conferidos com ``integrity_check``; arquivos comuns como estão; o índice com o SHA-256 de cada
    um."""
    if m.arquivo is None:
        m.falhar("DADOS_PEDIDO_INVALIDO", "backup sem --arquivo: diga onde gravar")
    conjunto = m.conjunto()
    estado = ler_estado(conjunto, integridade=False)
    if not estado.presentes:
        m.falhar("DADOS_SEM_DADOS", "não há dados para o backup")
    indice = _backup.gravar(conjunto, Path(m.arquivo), estado.identidade, estado.estrutura)
    m.conferir("backup gerado", True, f"{len(indice['arquivos'])} arquivo(s), cada banco conferido com integrity_check")
    m.informar(identidade=estado.identidade, estrutura=estado.estrutura, dados_presentes=True)


def restaurar(m: Any) -> None:
    """Põe no lugar os dados de ``m.arquivo``, que pode ser:

    - um backup ``biason-backup/1`` (cada arquivo conferido pelo SHA-256 antes de trocar qualquer coisa);
    - uma pasta com os arquivos de ``persistencia.arquivos`` no mesmo lugar relativo (importação);
    - um ``.zip`` comum (sem o índice do backup) com um ou mais desses arquivos, no caminho declarado ou só com o nome
      (0.13.1: o que a tela do Portal monta quando a pessoa escolhe ou arrasta os bancos); o que não veio fica como está;
    - um banco ``.db``/``.sqlite`` solto, quando o conjunto tem exatamente um banco SQLite (importação).

    A origem nunca é alterada: tudo é copiado para uma pasta de trabalho, conferido (``integrity_check`` em cada
    banco) e só então trocado de uma vez. ``m.nova_identidade`` é gravada nos dados restaurados (cópia independente
    nunca fica com a identidade oficial); na importação, sem ela, vale ``m.identidade``."""
    origem = Path(m.arquivo) if m.arquivo is not None else None
    if origem is None or not origem.exists():
        m.falhar("DADOS_ORIGEM_INACESSIVEL", "o arquivo a restaurar não existe ou não está acessível")
    conjunto = m.conjunto()
    conjunto.pasta.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=conjunto.pasta, prefix=".restaurando-") as temporaria:
        preparada = Path(temporaria)
        indice: dict[str, Any] | None = None
        if origem.is_dir():
            partes = _copiar_da_pasta(m, conjunto, origem, preparada)
            marca = conjunto.usa_marca
        elif zipfile.is_zipfile(origem) and _e_backup(origem):
            indice = _backup.extrair(origem, conjunto, preparada)
            partes, marca = list(conjunto.partes), True
        elif zipfile.is_zipfile(origem):
            partes = _copiar_do_zip(m, conjunto, origem, preparada)
            marca = conjunto.usa_marca
        elif e_sqlite(origem):
            if len(conjunto.bancos) != 1:
                m.falhar("DADOS_PEDIDO_INVALIDO", "um banco solto só se importa quando o conjunto tem um banco só; "
                                                  "para vários, envie um .zip com os bancos (a tela do Portal monta) "
                                                  "ou use uma pasta com os arquivos no mesmo lugar relativo")
            _backup.copiar_banco_cru(origem, conjunto.bancos[0].em(preparada))
            partes, marca = [conjunto.bancos[0]], conjunto.usa_marca
        else:
            m.falhar("DADOS_PEDIDO_INVALIDO", "a origem não é um backup do Portal, uma pasta nem um banco SQLite")
        for parte in partes:
            if parte.sqlite and conjunto.presente(parte, preparada):
                ok, detalhe = sqlite.integridade(parte.em(preparada))
                if not ok:
                    m.falhar("DADOS_INTEGRIDADE", f"{parte.caminho} não passou no integrity_check: {detalhe}")
                m.conferir(f"{parte.caminho}: integridade", True, "integrity_check ok")
        if indice is None:
            _marcar_importacao(m, conjunto, partes, preparada, marca)
        else:
            _identidade_do_backup(m, conjunto, indice, preparada)
        estado = ler_estado(conjunto, preparada, integridade=False)
        conjunto.trocar(preparada, partes, marca)
    m.conferir("dados restaurados", True, f"{len(partes)} parte(s) trocada(s) de uma vez")
    m.informar(identidade=estado.identidade, estrutura=estado.estrutura, dados_presentes=estado.presentes)


def migrar(m: Any) -> None:
    """Sem passos: só serve quando os dados já estão na estrutura pedida. Migração de verdade é da automação, com os
    passos dela: ``m.aplicar_migracoes({2: passo_2, 3: passo_3})``."""
    m.aplicar_migracoes({})


# -- apoio -----------------------------------------------------------------------------------------------------------

def _e_backup(origem: Path) -> bool:
    with zipfile.ZipFile(origem) as zipado:
        return _backup.INDICE in zipado.namelist()


def _copiar_do_zip(m: Any, conjunto: Conjunto, origem: Path, preparada: Path) -> list[Any]:
    """Um ``.zip`` comum (0.13.1): cada arquivo declarado que estiver nele, pelo caminho (``dados/empresas.db``) ou só
    pelo nome (``empresas.db``, quando o nome não se repete nas partes). Só sai do zip o que foi declarado, para a
    pasta de trabalho; banco precisa ser SQLite. Nenhum declarado no zip: recusa sem trocar nada."""
    nomes_das_partes: dict[str, list[Any]] = {}
    for parte in conjunto.partes:
        nomes_das_partes.setdefault(parte.caminho.rsplit("/", 1)[-1].lower(), []).append(parte)
    partes: list[Any] = []
    faltantes: list[Any] = []
    with zipfile.ZipFile(origem) as zipado:
        membros = [i for i in zipado.infolist() if not i.is_dir()]
        por_caminho = {i.filename.replace("\\", "/").lstrip("/"): i for i in membros}
        for parte in conjunto.partes:
            info = por_caminho.get(parte.caminho)
            if info is None:
                nome = parte.caminho.rsplit("/", 1)[-1].lower()
                candidatos = [i for i in membros if i.filename.replace("\\", "/").rsplit("/", 1)[-1].lower() == nome]
                if len(candidatos) == 1 and len(nomes_das_partes.get(nome, [])) == 1:
                    info = candidatos[0]
            if info is None:
                if parte.sqlite:
                    # Banco que não veio: o desta máquina segue igual (copiado para a troca); sem ele, nasce vazio. Os
                    # dois recebem a mesma identidade dos importados (as partes do conjunto têm uma identidade só).
                    faltantes.append(parte)
                continue  # arquivo comum que não veio: o atual fica
            alvo = parte.em(preparada)
            alvo.parent.mkdir(parents=True, exist_ok=True)
            with zipado.open(info) as lido, open(alvo, "wb") as gravado:
                shutil.copyfileobj(lido, gravado, 1024 * 1024)
            if parte.sqlite and not e_sqlite(alvo):
                m.falhar("DADOS_INTEGRIDADE", f"{info.filename} no zip não é um banco SQLite ({parte.caminho})")
            partes.append(parte)
    if not partes:
        esperados = ", ".join(p.caminho for p in conjunto.partes)
        m.falhar("DADOS_PEDIDO_INVALIDO", f"o zip não tem nenhum dos arquivos desta automação (esperados: {esperados})")
    for parte in faltantes:
        atual, alvo = parte.em(conjunto.pasta), parte.em(preparada)
        if atual.is_file() and e_sqlite(atual):
            _backup.copiar_banco_cru(atual, alvo)
        else:
            sqlite.marcar(alvo, None, None)  # cria o banco vazio (só a tabela da marca)
        partes.append(parte)
    return partes


def _copiar_da_pasta(m: Any, conjunto: Conjunto, origem: Path, preparada: Path) -> list[Any]:
    partes = []
    for parte in conjunto.partes:
        fonte = parte.em(origem)
        alvo = parte.em(preparada)
        if parte.sqlite:
            if not fonte.is_file():
                m.falhar("DADOS_ORIGEM_INACESSIVEL", f"falta {parte.caminho} na pasta de origem")
            if not e_sqlite(fonte):
                m.falhar("DADOS_INTEGRIDADE", f"{parte.caminho} na pasta de origem não é um banco SQLite")
            _backup.copiar_banco_cru(fonte, alvo)
        elif fonte.is_dir():
            shutil.copytree(fonte, alvo)
        elif fonte.is_file():
            alvo.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(fonte, alvo)
        else:
            continue  # arquivo comum que a origem não tem: o atual fica
        partes.append(parte)
    return partes


def _marcar_importacao(m: Any, conjunto: Conjunto, partes: list[Any], preparada: Path, marca: bool) -> None:
    """Banco de fora: grava a identidade (a nova, senão a do conjunto, senão a que o banco já tem) e a estrutura
    (``user_version`` maior que 0, senão ``persistencia.estrutura``)."""
    lidas = {sqlite.ler_marca(p.em(preparada))[0] for p in partes if p.sqlite and conjunto.presente(p, preparada)}
    lidas.discard(None)
    identidade = m.nova_identidade or m.identidade or (identidade_valida(next(iter(lidas))) if len(lidas) == 1 else None)
    identidade = identidade or str(uuid.uuid4())
    esperada = m.estrutura_esperada if m.estrutura_esperada is not None else 0
    estruturas = []
    for parte in partes:
        if parte.sqlite and conjunto.presente(parte, preparada):
            caminho = parte.em(preparada)
            estrutura = sqlite.ler_marca(caminho)[1] or esperada
            sqlite.marcar(caminho, identidade, estrutura)
            estruturas.append(estrutura)
    if marca:
        conjunto.gravar_marca(identidade, estruturas[0] if estruturas else esperada, preparada)
    m.conferir("identidade gravada", True, "nova identidade (cópia independente)" if m.nova_identidade else
               "identidade do conjunto")


def _identidade_do_backup(m: Any, conjunto: Conjunto, indice: dict[str, Any], preparada: Path) -> None:
    do_backup = identidade_valida(indice.get("identidade"))
    if m.nova_identidade:
        for parte in conjunto.bancos:
            if conjunto.presente(parte, preparada):
                sqlite.marcar(parte.em(preparada), m.nova_identidade, None)
        marca = conjunto.ler_marca(preparada)
        if marca is not None or conjunto.usa_marca:
            conjunto.gravar_marca(m.nova_identidade, (marca or {}).get("estrutura", indice.get("estrutura")), preparada)
        m.conferir("identidade gravada", True, "nova identidade (cópia independente)")
    elif m.identidade and do_backup != m.identidade:
        m.falhar("DADOS_IDENTIDADE_DIFERENTE", "o backup é de outro conjunto de dados")
