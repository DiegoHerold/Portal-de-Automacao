"""Comando ``portal-automacoes``: liga qualquer automação ao Portal no modo direto e confere se ela segue o padrão.

    portal-automacoes nova minha_automacao --nome "Minha automação"   (ver ``modelo``)
    portal-automacoes validar [pasta] [--corrigir] [--json]   (ver ``conformidade``)
    portal-automacoes testar [pasta] [--rodar] [--job job.json]   (ver ``testar``)
    portal-automacoes inscrever --portal https://MAQ65.intranet.biason.net --codigo ABCD-EFGH-JKLM-NPQR --nome folha
    portal-automacoes status --nome folha
    portal-automacoes trabalhar --nome folha -- python -m minha_automacao
    portal-automacoes trabalhar --nome folha --declaracao portal/declaracao.json -- python -m minha_automacao

``trabalhar`` espera os jobs do Portal (um por vez) e, para cada um, roda o comando com:

- ``PORTAL_MODO``, ``PORTAL_URL``, ``PORTAL_JOB_ID`` e ``PORTAL_JOB_TOKEN`` (o
  ``Automacao.conectar()`` do SDK lê sozinho) e ``PORTAL_ENVIO_EM_SEGUNDO_PLANO=1``;
- ``PORTAL_JOB_ARQUIVO``: JSON com ``parametros`` e ``itens`` do job (``job_atual()`` lê).

``inscrever``, rodado na pasta da automação (ou com ``--pasta``), lê o ``automation.yaml`` e manda ao Portal como ela
inicia (``manifesto.comando_de_inicio``): a tela do Portal já mostra o ``trabalhar`` completo. Com a inscrição já
aprovada, manda também as entradas e o item do arquivo (``manifesto.declaracao_do_manifesto``). Com o comando de
início no arquivo, segue direto para o ``trabalhar`` na mesma janela (teste de conexão incluído); ``--nao-trabalhar``
só inscreve.

``--declaracao``: JSON com o que a automação pede para executar, o que é um item e a tabela
(ver ``Instancia.declarar``). Lido e enviado sempre que a instância passa a receber jobs. Sem ele, vale o
``automation.yaml`` da pasta (``--pasta``, padrão a atual), se tiver entradas ou item.

O token do job vai por variável de ambiente do processo filho, nunca na linha de comando.
Automação em Python pode, em vez do comando, chamar ``trabalhar(instancia, executar)``.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .automacao import VERSAO_SDK
from .instancia import Instancia, Job, trabalhar
from .manifesto import (
    ARQUIVO,
    CadastroIndisponivel,
    ManifestoInvalido,
    cadastro_do_manifesto,
    comando_do_manifesto,
    declaracao_do_manifesto,
    ler_cadastro,
    ler_manifesto,
)
from .transporte import FalhaDeTransporte, Recusado


def job_atual(ambiente: dict[str, str] | None = None) -> dict[str, Any]:
    """``parametros`` e ``itens`` do job em andamento (vazio fora de um job)."""
    env = os.environ if ambiente is None else ambiente
    arquivo = env.get("PORTAL_JOB_ARQUIVO")
    if not arquivo:
        return {"parametros": {}, "itens": []}
    return json.loads(Path(arquivo).read_text(encoding="utf-8"))


def gravar_job(job: Job, pasta: Path) -> Path:
    arquivo = pasta / f"{job.job_id}.json"
    arquivo.write_text(json.dumps({"job_id": job.job_id, "execucao_id": job.execucao_id, "tentativa": job.tentativa,
                                   "parametros": job.parametros, "itens": job.itens}, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    return arquivo


def programa_do_comando(comando: list[str], pasta: Path) -> str | None:
    """O caminho completo do programa do comando: o que o teste de conexão confere é o que o job roda. Sem isso, no
    Windows, ``python`` sem caminho num processo filho acha antes o Python de onde o SDK foi carregado (o global, por
    baixo da .venv), e não o da PATH: o teste passava e o job não achava o módulo."""
    local = pasta / comando[0]
    return shutil.which(comando[0]) or (str(local) if local.is_file() else None)


def rodar_comando(comando: list[str], job: Job, ambiente: dict[str, str], avisar: Any = print,
                  pasta: Path | None = None) -> int:
    """Roda o comando para um job, na pasta da automação (padrão: a atual). Se ele sair com erro sem ter encerrado a
    execução, o Portal fica sabendo (execução concluída com erro), em vez de esperar para sempre."""
    from .automacao import Automacao

    pasta = pasta or Path.cwd()
    programa = programa_do_comando(comando, pasta) or comando[0]
    with tempfile.TemporaryDirectory(prefix="portal-job-") as temporaria:
        arquivo = gravar_job(job, Path(temporaria))
        env = {**os.environ, **ambiente, "PORTAL_JOB_ARQUIVO": str(arquivo), "PORTAL_ENVIO_EM_SEGUNDO_PLANO": "1"}
        codigo = subprocess.run([programa, *comando[1:]], env=env, cwd=str(pasta), check=False).returncode
    if codigo == 130:  # o SDK encerrou o processo depois de cancelar: o fim já foi registrado
        avisar(f"job {job.job_id}: encerrado pelo cancelamento")
    elif codigo != 0:
        avisar(f"job {job.job_id}: o comando saiu com {codigo}")
        automacao = Automacao.conectar(ambiente=ambiente)
        automacao._emitir("execucao.concluida", {"situacao": "erro",
                                                 "resumo": f"a automação saiu com o código {codigo}"})
        automacao.fechar()
    return codigo


class LeituraDaPasta:
    """O que o ``automation.yaml`` da pasta manda ao Portal (entradas, item e o cadastro do ``direto.cadastro``), lido
    a cada envio. Guarda o que deu certo ou não na última leitura, para o teste de conexão."""

    def __init__(self, pasta: Path) -> None:
        self.pasta = pasta
        self.manifesto: tuple[bool, str] | None = None  # None: sem o arquivo
        self.cadastro: tuple[bool, str] | None = None  # None: o arquivo não tem direto.cadastro
        self.dados: dict[str, Any] | None = None

    def ler(self) -> dict[str, Any] | None:
        """O manifesto já lido (``None`` sem o arquivo). ``ManifestoInvalido`` se não der para ler."""
        try:
            self.dados = ler_manifesto(self.pasta)
        except ManifestoInvalido as exc:
            self.manifesto = (False, str(exc))
            raise
        self.manifesto = None if self.dados is None else (True, "lido")
        return self.dados

    def declaracao(self) -> dict[str, Any] | None:
        dados = self.ler()
        if dados is None:
            return None
        saida = declaracao_do_manifesto(dados)
        self.cadastro = None
        try:
            comando = cadastro_do_manifesto(dados)
            if comando:
                tabela = ler_cadastro(comando, self.pasta)
                self.cadastro = (True, f"{len(tabela)} registro(s) lido(s) com {comando}")
                if saida is not None:
                    saida["tabela"] = tabela
        except (ManifestoInvalido, CadastroIndisponivel) as exc:
            self.cadastro = (False, str(exc))
        return saida


def enviar_entradas(instancia: Instancia, declaracao: dict[str, Any]) -> None:
    """Manda ao Portal as entradas do ``automation.yaml`` logo na inscrição: a tela já mostra os campos."""
    try:
        instancia.declarar(declaracao)
    except (Recusado, FalhaDeTransporte) as exc:
        print(f"Aviso: as entradas do {ARQUIVO} não foram ao Portal ({exc}). O trabalhar manda de novo.", file=sys.stderr)
        return
    campos = [str(c.get("chave")) for c in declaracao.get("parametros") or [] if isinstance(c, dict)]
    item = declaracao.get("itens") or {}
    tabela = declaracao.get("tabela")
    print(f"Entradas enviadas ao Portal: {', '.join(campos) or 'nenhuma'}"
          + (f"; item: {item.get('nome')}" if item.get("nome") else "")
          + (f"; cadastro: {len(tabela)} registro(s)" if isinstance(tabela, list) else "") + ".")


_ACHA_MODULO = ("import importlib.util, sys\n"
                "try:\n    achou = importlib.util.find_spec(sys.argv[1]) is not None\n"
                "except ImportError:\n    achou = False\n"
                "sys.exit(0 if achou else 3)")


def verificar_maquina(comando: list[str], pasta: Path, leitura: LeituraDaPasta | None = None) -> list[dict[str, Any]]:
    """O teste de conexão do ``trabalhar``: o Portal responde (já respondeu, para chegar aqui), o programa da automação
    existe nesta máquina e, em ``python -m``, o Python dela acha o módulo; mais o que deu a leitura da pasta."""
    itens: list[dict[str, Any]] = [{"nome": "Portal responde", "ok": True, "detalhe": "sessão aberta, instância aprovada"}]
    programa = programa_do_comando(comando, pasta)
    itens.append({"nome": f"Programa {comando[0]}", "ok": bool(programa),
                  "detalhe": programa or "não encontrado nesta máquina: ative a .venv da automação antes do trabalhar"})
    if programa and len(comando) >= 3 and comando[1] == "-m":
        modulo = comando[2]
        try:
            r = subprocess.run([programa, "-c", _ACHA_MODULO, modulo], cwd=str(pasta), capture_output=True, timeout=60,
                               check=False, encoding="utf-8", errors="replace")
            ok = r.returncode == 0
            detalhe = "encontrado" if ok else (f"o Python da automação não acha {modulo}: rode o trabalhar na pasta da "
                                               "automação, com a .venv dela ativa")
        except (OSError, subprocess.TimeoutExpired) as exc:
            ok, detalhe = False, f"não deu para conferir: {exc}"
        itens.append({"nome": f"Módulo {modulo}", "ok": ok, "detalhe": detalhe})
    if leitura is not None and leitura.manifesto is not None:
        itens.append({"nome": ARQUIVO, "ok": leitura.manifesto[0], "detalhe": leitura.manifesto[1]})
    if leitura is not None and leitura.cadastro is not None:
        itens.append({"nome": "Cadastro", "ok": leitura.cadastro[0], "detalhe": leitura.cadastro[1]})
    return itens


def partes_do_comando(texto: str) -> list[str]:
    """O comando de início (uma linha, como o ``automation.yaml`` dá) em partes, no jeito do Windows: barra invertida
    é caminho, não escape; aspas agrupam e saem."""
    partes = shlex.split(texto, posix=False)
    return [parte[1:-1] if len(parte) >= 2 and parte[0] == parte[-1] == '"' else parte for parte in partes]


def ligar(instancia: Instancia, comando: list[str], pasta: Path, arquivo_declaracao: Path | None = None) -> int:
    """O ``trabalhar``: manda a declaração (do arquivo, ou do ``automation.yaml`` da pasta), faz o teste de conexão e
    espera os jobs, rodando ``comando`` para cada um."""
    declaracao: Any = None
    leitura = LeituraDaPasta(pasta)
    if arquivo_declaracao is not None:
        declaracao = lambda: json.loads(arquivo_declaracao.read_text(encoding="utf-8"))  # noqa: E731 - lida a cada envio
    elif (pasta / ARQUIVO).is_file():
        # Lida a cada envio; yaml que deixou de valer manda nada (o Portal fica com o que tinha) e o teste mostra.
        def declaracao() -> dict[str, Any]:
            try:
                return leitura.declaracao() or {}
            except ManifestoInvalido:
                return {}
        print(f"As entradas do {ARQUIVO} vão ao Portal quando a instância puder receber jobs.")
    trabalhar(instancia, lambda job, ambiente: rodar_comando(comando, job, ambiente, pasta=pasta) and None, declaracao=declaracao,
              verificacao=lambda: verificar_maquina(comando, pasta, leitura))
    return 0


def validar_pasta(pasta: Path, corrigir: bool = False, em_json: bool = False, completo: bool = False) -> int:
    from .conformidade import como_json, formatar, validar

    if not pasta.is_dir():
        print(f"pasta não encontrada: {pasta}", file=sys.stderr)
        return 2
    resultado = validar(pasta, corrigir=corrigir)
    texto = como_json(resultado) if em_json else formatar(resultado, completo=completo)
    try:
        print(texto)
    except UnicodeEncodeError:  # console antigo do Windows: troca o que não cabe
        print(texto.encode(sys.stdout.encoding or "ascii", errors="replace").decode(sys.stdout.encoding or "ascii"))
    return 0 if resultado.ok else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="portal-automacoes", description=__doc__.split("\n\n")[0])
    sub = p.add_subparsers(dest="comando_cli", required=True)

    s = sub.add_parser("inscrever", help="inscreve esta máquina com o código de uso único gerado no Portal")
    s.add_argument("--portal", required=True, help="endereço do Portal (https://...)")
    s.add_argument("--codigo", help="código de uso único (ou PORTAL_CODIGO_INSCRICAO)")
    s.add_argument("--nome", required=True, help="nome local da credencial (ex.: integracao-contabil)")
    s.add_argument("--ca", help="arquivo da CA da empresa, se não estiver no Windows")
    s.add_argument("--permitir-http", action="store_true",
                   help="provisório: aceita http:// só na rede interna (sem TLS)")
    s.add_argument("--pasta", type=Path, default=Path("."),
                   help="pasta da automação, com o automation.yaml (padrão: a pasta atual)")
    s.add_argument("--nao-trabalhar", action="store_true",
                   help="só inscreve; sem isso, com o comando de início no automation.yaml, já segue trabalhando")

    s = sub.add_parser("status", help="mostra se a instância está aprovada e recebe jobs")
    s.add_argument("--nome", required=True)

    s = sub.add_parser("trabalhar", help="espera jobs e roda o comando para cada um")
    s.add_argument("--nome", required=True)
    s.add_argument("--declaracao", type=Path, help="JSON da declaração (parâmetros, itens, tabela)")
    s.add_argument("--pasta", type=Path, default=Path("."),
                   help="pasta da automação, com o automation.yaml (padrão: a pasta atual)")
    s.add_argument("comando", nargs=argparse.REMAINDER, help="-- comando da automação")

    s = sub.add_parser("validar", help="confere se a automação segue o padrão do Portal (sai com 1 se houver erro)")
    s.add_argument("pasta", nargs="?", type=Path, default=Path("."), help="pasta da automação (padrão: a atual)")
    s.add_argument("--corrigir", action="store_true", help="aplica as correções sem risco antes de conferir")
    s.add_argument("--json", action="store_true", help="resultado em JSON, com todos os achados")
    s.add_argument("--completo", action="store_true", help="no texto, mostra todos os achados (sem resumir)")

    s = sub.add_parser("nova", help="cria o projeto de uma automação já no padrão do Portal")
    s.add_argument("pasta", type=Path, help="pasta nova; o nome dela vira o nome do pacote Python")
    s.add_argument("--nome", help='nome que aparece no Portal (ex.: "Integração Contábil")')
    s.add_argument("--id", dest="id_", help="identidade no Portal (padrão: o nome do pacote; ex.: dominio.folha)")
    s.add_argument("--item", help="o que é um item (padrão: Item; ex.: Empresa)")
    s.add_argument("--modo", choices=["segundo_plano", "tela", "navegador"],
                   help="tela: usa a tela da máquina (sozinha nela); navegador; segundo_plano (padrão)")
    s.add_argument("--descricao", help="uma linha sobre o que a automação faz")
    s.add_argument("--python", help="versão exata do Python (padrão: a deste Python; ex.: 3.12.10)")

    s = sub.add_parser("testar", help="valida, roda os testes do projeto e, com --rodar, a automação sem o Portal")
    s.add_argument("pasta", nargs="?", type=Path, default=Path("."), help="pasta da automação (padrão: a atual)")
    s.add_argument("--rodar", action="store_true", help="roda a automação de verdade, com o Portal desligado")
    s.add_argument("--job", type=Path, help="JSON do job de exemplo (padrão: tests/job_exemplo.json)")
    s.add_argument("--sem-pytest", action="store_true", help="não roda os testes do projeto")

    s = sub.add_parser("prontidao", help="roda os testes de prontidão: esta máquina consegue rodar a automação? "
                                         "(sai com 1 se algum obrigatório não passou)")
    s.add_argument("pasta", nargs="?", type=Path, default=Path("."), help="pasta da automação (padrão: a atual)")
    s.add_argument("--json", action="store_true", help="resultado em JSON (o que o Agent manda ao Portal)")
    s.add_argument("--so", action="append", metavar="CHAVE", help="roda só este teste (pode repetir)")
    s.add_argument("--configuracao", type=Path, help="JSON com a configuração da máquina (padrão: PORTAL_CONFIGURACAO_ARQUIVO)")
    s.add_argument("--evidencias", type=Path, help="pasta onde guardar as evidências (padrão: uma pasta temporária)")

    s = sub.add_parser("conferir", help="tudo o que o Portal exige, de uma vez: validar, testes, rodada sem o Portal, "
                                        "prontidão e pacote, por seção dos critérios (sai com 1 se algo impede publicar)")
    s.add_argument("pasta", nargs="?", type=Path, default=Path("."), help="pasta da automação (padrão: a atual)")
    s.add_argument("--job", type=Path, help="JSON do job de exemplo (padrão: tests/job_exemplo.json)")
    rodada = s.add_mutually_exclusive_group()
    rodada.add_argument("--rodar", action="store_true", help="roda também a automação de tela (abre o programa)")
    rodada.add_argument("--sem-rodar", action="store_true", help="não roda a automação")
    s.add_argument("--sem-prontidao", action="store_true", help="não roda os testes de prontidão")
    s.add_argument("--sem-pytest", action="store_true", help="não roda os testes do projeto")
    s.add_argument("--json", action="store_true", help="relatório em JSON")

    from .manutencao import adicionar_comando as manutencao

    manutencao(sub)

    s = sub.add_parser("pacote", help="mostra o que vai para as máquinas (e por que o resto fica fora) e, com --saida, "
                                      "monta o pacote; sai com 1 se algo impede publicar")
    s.add_argument("pasta", nargs="?", type=Path, default=Path("."), help="pasta da automação (padrão: a atual)")
    s.add_argument("--saida", type=Path, help="arquivo .zip onde montar o pacote (sem isto, só o relatório)")
    s.add_argument("--json", action="store_true", help="relatório em JSON (o mesmo que o Portal mostra)")
    s.add_argument("--sem-validar", action="store_true", help="não roda o validador junto")

    a = p.parse_args(argv)
    if a.comando_cli == "pacote":
        from .pacote import main as pacote

        return pacote(str(a.pasta), saida=str(a.saida) if a.saida else None, em_json=a.json, validar=not a.sem_validar)
    if a.comando_cli == "manutencao":
        from .manutencao import executar_comando

        return executar_comando(a)
    if a.comando_cli == "prontidao":
        from .prontidao import main as prontidao

        return prontidao(a.pasta, em_json=a.json, so=a.so, configuracao=a.configuracao, evidencias=a.evidencias)
    if a.comando_cli == "conferir":
        from .conferir import main as conferir

        return conferir(a.pasta, arquivo_job=a.job, rodar=True if a.rodar else False if a.sem_rodar else None,
                        prontidao=not a.sem_prontidao, pytest=not a.sem_pytest, em_json=a.json)
    if a.comando_cli == "validar":
        return validar_pasta(a.pasta, corrigir=a.corrigir, em_json=a.json, completo=a.completo)
    if a.comando_cli == "nova":
        from .modelo import main as nova

        return nova(a.pasta, nome=a.nome, id_=a.id_, item=a.item, modo=a.modo, descricao=a.descricao, python=a.python)
    if a.comando_cli == "testar":
        from .testar import main as testar

        return testar(a.pasta.resolve(), rodar_tambem=a.rodar, arquivo_job=a.job, pytest=not a.sem_pytest)
    if a.comando_cli == "inscrever":
        codigo = a.codigo or os.environ.get("PORTAL_CODIGO_INSCRICAO")
        if not codigo:
            p.error("informe --codigo ou PORTAL_CODIGO_INSCRICAO")
        if a.permitir_http:
            print("ATENÇÃO: conexão sem TLS (http), aceita só na rede interna e provisoriamente.", file=sys.stderr)
        inicio, declaracao = None, None
        leitura = LeituraDaPasta(a.pasta)
        try:
            declaracao = leitura.declaracao()
            if leitura.dados is None:
                print(f"Sem {ARQUIVO} nesta pasta: no Portal, informe como a automação inicia e o que ela pede.")
            else:
                if leitura.cadastro is not None and not leitura.cadastro[0]:
                    print(f"Aviso: {leitura.cadastro[1]}. As entradas vão sem o cadastro.", file=sys.stderr)
                inicio = comando_do_manifesto(leitura.dados)
                print(f"Inicia com: {inicio} (do {ARQUIVO})")
        except ManifestoInvalido as exc:
            print(f"Aviso: {exc}. A inscrição segue; no Portal, informe como a automação inicia.", file=sys.stderr)
        try:
            instancia = Instancia.inscrever(a.portal, codigo=codigo, nome=a.nome, arquivo_ca=a.ca,
                                            permitir_http=a.permitir_http, inicio=inicio, versao_sdk=VERSAO_SDK)
        except FileExistsError as exc:
            # Já inscrita com este nome: o próximo passo é o trabalhar, não outra inscrição.
            print(f"Esta máquina já está inscrita como {a.nome} ({exc.filename}).", file=sys.stderr)
            print(f"  Para ligar:   portal-automacoes trabalhar --nome {a.nome} -- <comando da automação>", file=sys.stderr)
            print(f"  Para conferir: portal-automacoes status --nome {a.nome}", file=sys.stderr)
            print("  Para inscrever de novo: revogue a instância antiga no Portal e apague esse arquivo.", file=sys.stderr)
            return 1
        except Recusado as exc:
            print(f"{exc}. Gere um código novo no Portal (aba Técnico da automação) e copie o comando da tela.",
                  file=sys.stderr)
            return 1
        except FalhaDeTransporte as exc:
            print(f"{exc}. Confira o endereço em --portal: é o da máquina do Portal na rede, não localhost.",
                  file=sys.stderr)
            return 1
        aprovada = getattr(instancia, "status_da_inscricao", "pendente") == "aprovada"
        if aprovada:
            print(f"Inscrita e já aprovada: instância {instancia.id}.")
            if declaracao is not None:
                enviar_entradas(instancia, declaracao)
        else:
            print(f"Inscrita: instância {instancia.id}. Agora aprove no Portal (Máquinas > Gerenciar) escolhendo a máquina.")
        if not inicio or a.nao_trabalhar:
            if aprovada:
                print(f"Para ligar: portal-automacoes trabalhar --nome {a.nome} -- "
                      f"{inicio or '<comando da automação>'}")
            return 0
        # Já sabe como a automação inicia: segue trabalhando aqui mesmo (pendente, espera a aprovação).
        print(f"Trabalhando: esperando os pedidos do Portal. Deixe esta janela aberta (Ctrl+C para parar).\n"
              f"Para ligar de novo depois: portal-automacoes trabalhar --nome {a.nome} -- {inicio}")
        return ligar(instancia, partes_do_comando(inicio), a.pasta.resolve())
    try:
        instancia = Instancia.carregar(a.nome)
    except FileNotFoundError:
        print(f"Esta máquina não tem a credencial {a.nome}: ela ainda não foi inscrita com esse nome (ou o arquivo foi "
              "apagado). No Portal, revogue a inscrição antiga se houver, gere um código na aba Técnico da automação e rode "
              f"o portal-automacoes inscrever ... --nome {a.nome}.", file=sys.stderr)
        return 1
    if a.comando_cli == "status":
        print(json.dumps(instancia.status(), ensure_ascii=False, indent=2))
        return 0
    comando = a.comando[1:] if a.comando[:1] == ["--"] else a.comando
    if not comando:
        p.error("informe o comando da automação depois de --")
    if a.declaracao is not None and not a.declaracao.is_file():
        p.error(f"declaração não encontrada: {a.declaracao}")
    return ligar(instancia, comando, a.pasta.resolve(), a.declaracao)


if __name__ == "__main__":
    sys.exit(main())
