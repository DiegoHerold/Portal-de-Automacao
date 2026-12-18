"""``portal-automacoes conferir``: tudo o que o Portal exige, de uma vez, num relatório só (0.15.0).

    portal-automacoes conferir [pasta] [--job ARQ] [--rodar | --sem-rodar] [--sem-prontidao] [--sem-pytest] [--json]

Roda o validador, os testes do projeto, a automação sem o Portal (o job de exemplo), os testes de prontidão desta
máquina e o empacotador, e mostra o resultado organizado pelas seções da lista de critérios da skill
(``skills/portal-automacao/references/criterios.md``): o que está certo, o que impede publicar, o que fica fora do
padrão e o que só uma pessoa consegue conferir. No fim, o que configurar no Portal depois de publicar.

Automação de tela abre o programa de verdade: ela só roda com ``--rodar``, numa máquina onde isso pode acontecer.
Sai com 0 quando nada impede publicar.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .conformidade import AVISO, ERRO, validar
from .conformidade.projeto import ler, ler_codigo
from .conformidade.regras import codigo_da_automacao

OK = "ok"
REVISAR = "revisar"  # ninguém confere sozinho: a pessoa garante e diz no relatório
PULADO = "pulado"
NO_PORTAL = "no_portal"  # seção 8: o que configurar no Portal depois de publicar (não conta como pendência)

SECOES = (
    ("identidade", "1. Identidade, código e pacote"),
    ("pedido", "2. O pedido: parâmetros e itens"),
    ("mostra", "3. O que o Portal mostra enquanto roda"),
    ("resultado", "4. O resultado"),
    ("pessoa", "5. Quando precisa de uma pessoa"),
    ("parar", "6. Parar, cancelar e continuar"),
    ("maquina", "7. A máquina"),
    ("portal", "8. Depois de publicar, no Portal"),
)

# Os códigos do validador e do empacotador em cada seção; o que não está aqui fica em "identidade".
CODIGOS_POR_SECAO = {
    "pedido": {"ITENS_NAO_DECLARADOS", "COMPETENCIA_COM_OUTRO_NOME"},
    "mostra": {"ETAPAS_NAO_DECLARADAS", "ETAPA_NAO_DECLARADA", "ETAPA_SEM_USO"},
    "parar": {"SEM_PARADA"},
    "maquina": {"PROGRAMA_REPETIDO", "SEM_TEMPO_LIMITE", "SDK_NAO_USADO", "COMUNICACAO_FORA_DO_SDK", "VARIAVEL_DO_PORTAL",
                "SEM_TESTE_DE_PRONTIDAO", "TESTE_DE_PRONTIDAO_NAO_ENCONTRADO", "TESTE_DE_PRONTIDAO_REPETIDO",
                "TESTE_SEM_CONFERENCIA", "SEGREDO_NAO_DECLARADO", "SEGREDO_SEM_USO", "CONFIGURACAO_NAO_DECLARADA",
                "VARIAVEL_NAO_DECLARADA", "VARIAVEL_SEM_USO", "VARIAVEL_SEGREDO_NAO_DECLARADO",
                "PERSISTENCIA_NAO_DECLARADA", "MANUTENCAO_INCOMPLETA", "MANUTENCAO_NAO_ENCONTRADA", "SEGREDO_NO_CODIGO",
                "CREDENCIAL_EM_VARIAVEL", "CAMINHO_ABSOLUTO", "ENDERECO_FIXO"},
}
MODOS_COM_TELA = ("tela", "navegador")


@dataclass
class Linha:
    situacao: str  # ok | erro | aviso | revisar | pulado | no_portal
    texto: str
    detalhe: str = ""
    como_resolver: str = ""
    codigo: str = ""


@dataclass
class Relatorio:
    automacao: dict[str, Any]
    secoes: dict[str, list[Linha]] = field(default_factory=lambda: {chave: [] for chave, _ in SECOES})

    def add(self, secao: str, situacao: str, texto: str, detalhe: str = "", como_resolver: str = "",
            codigo: str = "") -> None:
        self.secoes[secao].append(Linha(situacao, texto, detalhe, como_resolver, codigo))

    def contar(self, situacao: str) -> int:
        return sum(1 for linhas in self.secoes.values() for linha in linhas if linha.situacao == situacao)

    @property
    def pode_publicar(self) -> bool:
        return self.contar(ERRO) == 0

    def veredito(self) -> str:
        if not self.pode_publicar:
            return f"Não dá para publicar: {self.contar(ERRO)} erro(s)."
        partes = [f"{n} {nome}" for n, nome in ((self.contar(AVISO), "aviso(s)"), (self.contar(REVISAR), "para revisar"),
                                                (self.contar(PULADO), "pulado(s)")) if n]
        return "Pode publicar" + (f" · {', '.join(partes)}." if partes else ": tudo certo.")

    def como_dict(self) -> dict[str, Any]:
        return {"automacao": self.automacao, "pode_publicar": self.pode_publicar, "veredito": self.veredito(),
                "secoes": [{"chave": chave, "titulo": titulo, "linhas": [asdict(l) for l in self.secoes[chave]]}
                           for chave, titulo in SECOES]}


def secao_do_codigo(codigo: str) -> str:
    return next((secao for secao, codigos in CODIGOS_POR_SECAO.items() if codigo in codigos), "identidade")


# -- cada parte -----------------------------------------------------------------------------------------------------

def _achados(relatorio: Relatorio, achados: list[Any]) -> None:
    for achado in achados:
        relatorio.add(secao_do_codigo(achado.codigo), achado.gravidade, achado.mensagem, achado.onde,
                      achado.sugestao or "", achado.codigo)


def _manifesto(relatorio: Relatorio, dados: dict[str, Any]) -> None:
    identidade = dados.get("automation") if isinstance(dados.get("automation"), dict) else dados
    relatorio.add("identidade", OK, f"{identidade.get('name') or identidade.get('id')}: {identidade.get('id')} "
                                    f"{identidade.get('version') or ''}".rstrip())
    campos = dados.get("parametros") if "parametros" in dados else dados.get("parameters")
    campos = [c for c in campos or [] if isinstance(c, dict)]
    if campos:
        relatorio.add("pedido", OK, f"{len(campos)} parâmetro(s): " + ", ".join(str(c.get("chave")) for c in campos))
        competencia = next((c for c in campos if "competencia" in str(c.get("chave") or "").lower()), None)
        if competencia is not None:
            relatorio.add("pedido", OK if competencia.get("tipo") == "mes_ano" else AVISO,
                          f"competência em {competencia.get('chave')!r} ({competencia.get('tipo') or 'texto'})",
                          como_resolver="" if competencia.get("tipo") == "mes_ano" else
                          "tipo: mes_ano (o formulário Executar sugere o mês anterior)")
    else:
        relatorio.add("pedido", REVISAR, "nenhum parâmetro: confirme que nada se informa ao pedir a execução")
    itens = dados.get("itens")
    if isinstance(itens, dict):
        relatorio.add("pedido", OK, f"o item é {itens.get('nome')} (chave {itens.get('chave')}"
                                    + (f", grupo {itens.get('grupo')}" if itens.get("grupo") else "") + ")")
    etapas = [e for e in dados.get("etapas") or [] if isinstance(e, dict)]
    if etapas:
        relatorio.add("mostra", OK, f"{len(etapas)} etapa(s) declarada(s): "
                                    + ", ".join(str(e.get("nome") or e.get("chave")) for e in etapas))


def _uso_no_codigo(relatorio: Relatorio, pasta: Path, modo: str) -> set[str]:
    projeto = ler(pasta)
    codigo = ler_codigo(projeto)
    chamadas = {c.nome for c in codigo.chamadas if codigo_da_automacao(c.arquivo, projeto)}
    com_tela = modo in MODOS_COM_TELA
    if "passo" not in chamadas:
        relatorio.add("mostra", REVISAR if com_tela else OK, "nenhum a.passo(...): o Portal não mostra a trajetória"
                      if com_tela else "sem passos com a tela (automação em segundo plano)",
                      como_resolver="a.passo('rótulo', imagem=...) nos pontos que alguém vai querer ver" if com_tela else "")
    if "atencao" in chamadas:
        relatorio.add("pessoa", OK, "pede ajuda a uma pessoa com a.atencao(...)")
    else:
        relatorio.add("pessoa", REVISAR, "nunca pede ajuda a uma pessoa: confirme que nada precisa de decisão "
                      "(conta, cadastro, divergência)")
    if "ao_cancelar" in chamadas:
        relatorio.add("parar", OK, "fecha o que precisa ao cancelar (@a.ao_cancelar)")
    elif com_tela:
        relatorio.add("parar", REVISAR, "nada fecha o programa ou o navegador ao cancelar",
                      como_resolver="@a.ao_cancelar com o fechamento (o SDK dá 60 s)")
    if "ja_feita" in chamadas:
        relatorio.add("parar", OK, "na continuação, pula o que já foi feito (item.ja_feita)")
    else:
        relatorio.add("parar", REVISAR, "a continuação refaz cada item do começo",
                      como_resolver="pule as etapas já feitas com item.ja_feita('etapa'), se refazer não é seguro")
    if "sleep" in chamadas:
        relatorio.add("parar", AVISO, "espera com time.sleep: o cancelar só é atendido depois",
                      como_resolver="a.dormir(segundos)")
    return chamadas


def _python_do_projeto(relatorio: Relatorio, pasta: Path) -> None:
    """Testes e prontidão rodam com este Python: o da pasta do projeto tem as bibliotecas dele."""
    for nome in (".venv", "venv"):
        ambiente = pasta / nome
        if not (ambiente / "pyvenv.cfg").is_file():
            continue
        if Path(sys.prefix).resolve() != ambiente.resolve():
            comando = ambiente / ("Scripts" if os.name == "nt" else "bin") / "portal-automacoes"
            relatorio.add("maquina", AVISO, f"o conferir rodou com outro Python ({sys.prefix}): os testes e a prontidão "
                          "podem falhar por falta das bibliotecas do projeto", como_resolver=f"{comando} conferir")
        return


def _pytest(relatorio: Relatorio, pasta: Path) -> None:
    if not any((pasta / nome).is_dir() for nome in ("tests", "test")):
        relatorio.add("resultado", AVISO, "o projeto não tem testes", como_resolver="tests/test_*.py, que rodam sem o Portal")
        return
    saida = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=str(pasta),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    ultimas = [linha for linha in (saida.stdout or "").splitlines() if linha.strip()]
    resumo = ultimas[-1] if ultimas else ""
    if saida.returncode == 0:
        relatorio.add("resultado", OK, "testes do projeto passaram", resumo)
    else:
        relatorio.add("resultado", ERRO, "testes do projeto falharam", "\n".join(ultimas[-15:]),
                      "rode pytest na pasta do projeto e corrija")


def _rodar(relatorio: Relatorio, pasta: Path, dados: dict[str, Any], arquivo_job: Path | None) -> None:
    from .testar import job_de_exemplo, rodar

    try:
        job, origem = job_de_exemplo(pasta, arquivo_job)
    except FileNotFoundError as exc:
        relatorio.add("resultado", ERRO, str(exc))
        return
    if not job.get("itens") and isinstance(dados.get("itens"), dict):
        relatorio.add("resultado", AVISO, f"o job de exemplo não tem itens ({origem})",
                      como_resolver="tests/job_exemplo.json com dois ou três itens, um deles ignorado")
    rodada = rodar(pasta, job)
    for conferencia in rodada.conferencias:
        secao = "mostra" if conferencia.nome.startswith("Etapas") else "resultado"
        relatorio.add(secao, OK if conferencia.ok else ERRO, conferencia.nome, conferencia.detalhe)
    if rodada.situacao is not None:
        relatorio.add("resultado", OK, f"rodou sem o Portal com o job {Path(origem).name}: situação {rodada.situacao}")
    tipos = [e.get("type") for e in rodada.eventos]
    passos = [e for e in rodada.eventos if e.get("type") == "passo"]
    com_imagem = sum(1 for p in passos if (p.get("payload") or {}).get("imagem_id"))
    if passos:
        relatorio.add("mostra", OK, f"{len(passos)} passo(s) na trajetória, {com_imagem} com a tela")
    if tipos.count("log"):
        relatorio.add("mostra", OK, f"{tipos.count('log')} linha(s) de log")
    if "atencao" in tipos:
        relatorio.add("pessoa", OK, f"o job de exemplo abriu {tipos.count('atencao')} pendência(s)")
    arquivos = [e for e in rodada.entregas if e.get("tipo") == "arquivo"]
    if arquivos:
        relatorio.add("resultado", OK, f"{len(arquivos)} arquivo(s) entregue(s) ao Portal: "
                      + ", ".join(str(a.get("nome")) for a in arquivos[:5]))
    else:
        relatorio.add("resultado", REVISAR, "nenhum arquivo entregue (a.arquivo): confirme que a automação não produz "
                      "nada para baixar")
    emails = [e for e in rodada.entregas if e.get("tipo") in ("email", "email_pela_maquina")]
    if emails:
        relatorio.add("resultado", OK, f"{len(emails)} e-mail(s) pedido(s) ao Portal")


def _prontidao(relatorio: Relatorio, pasta: Path) -> None:
    from .prontidao import APROVADO, NAO_VERIFICAVEL, rodar

    resultado = rodar(pasta)
    for teste in resultado["testes"]:
        nome = f"prontidão: {teste['nome']}" + ("" if teste["obrigatorio"] else " (opcional)")
        detalhe = teste.get("erro") or (f"esperado: {teste.get('esperado')}; obtido: {teste.get('obtido')}"
                                        if teste.get("esperado") else "")
        if teste["situacao"] == APROVADO:
            relatorio.add("maquina", OK, nome)
        elif teste["situacao"] == NAO_VERIFICAVEL:
            relatorio.add("maquina", REVISAR, nome, detalhe, "alguém confere na máquina de destino")
        else:
            relatorio.add("maquina", ERRO if teste["obrigatorio"] else AVISO, nome, detalhe,
                          "nesta máquina não passou; se for só daqui (programa que só a de destino tem), diga no relatório")


def _pacote(relatorio: Relatorio, pasta: Path, codigos_do_validador: set[tuple[str, str | None, int | None]]) -> None:
    from .pacote import _tamanho, planejar, procurar_segredos

    plano = planejar(pasta, dependencias_pelo_portal=True)  # como o Portal publica: ele busca as wheels e os hashes
    plano.pendencias += procurar_segredos(plano, pasta) if plano.incluidos else []
    relatorio.add("identidade", OK, f"pacote: {len(plano.incluidos)} arquivo(s), {_tamanho(plano.tamanho_incluido)} "
                                    f"(fora: {plano.arquivos_excluidos})")
    sensiveis = [a for a in plano.pendencias if a.codigo == "ARQUIVO_SENSIVEL"]
    if sensiveis:  # uma linha só: ficaram fora, como devem
        relatorio.add("identidade", AVISO, "ficaram fora do pacote por segurança: " + ", ".join(a.onde for a in sensiveis[:8]),
                      como_resolver=sensiveis[0].sugestao or "", codigo="ARQUIVO_SENSIVEL")
    for achado in plano.pendencias:
        if achado.codigo == "ARQUIVO_SENSIVEL" or (achado.codigo, achado.arquivo, achado.linha) in codigos_do_validador:
            continue
        if achado.codigo == "SEGREDO_NO_PACOTE" and any(c == "SEGREDO_NO_CODIGO" and a == achado.arquivo
                                                        for c, a, _ in codigos_do_validador):
            continue
        relatorio.add(secao_do_codigo(achado.codigo), achado.gravidade, achado.mensagem, achado.onde,
                      achado.sugestao or "", achado.codigo)


def _no_portal(relatorio: Relatorio, dados: dict[str, Any], chamadas: set[str]) -> None:
    segredos = [s.get("chave") for s in dados.get("segredos") or [] if isinstance(s, dict)]
    if segredos:
        relatorio.add("portal", NO_PORTAL, "ENV e segredos: ligar os segredos " + ", ".join(map(str, segredos)))
    variaveis = [v for v in dados.get("ambiente") or [] if isinstance(v, dict) and not v.get("segredo")
                 and v.get("obrigatorio", True) and v.get("padrao") is None]
    if variaveis:
        relatorio.add("portal", NO_PORTAL, "ENV e segredos: preencher " + ", ".join(str(v.get("nome")) for v in variaveis)
                      + (" (alguma por máquina)" if any(v.get("escopo") == "maquina" for v in variaveis) else ""))
    configuracao = [c for c in dados.get("configuracao") or [] if isinstance(c, dict) and c.get("obrigatorio")
                    and c.get("padrao") is None]
    if configuracao:
        relatorio.add("portal", NO_PORTAL, "Configuração de cada máquina: " + ", ".join(str(c.get("chave")) for c in configuracao))
    persistencia = dados.get("persistencia")
    if isinstance(persistencia, dict) and persistencia.get("tipo") not in (None, "nenhuma"):
        relatorio.add("portal", NO_PORTAL, "Dados: escolher a máquina principal e o banco inicial")
    relatorio.add("portal", NO_PORTAL, "Assinar e instalar: assinar a versão e escolher as máquinas")
    relatorio.add("portal", NO_PORTAL, "Técnico › Como roda: as máquinas em ordem de preferência e a prioridade padrão")
    acesso = "Acesso: quem vê, executa e vê telas e logs"
    if "atencao" in chamadas:
        acesso += ", e quem tem Resolver pendências"
    relatorio.add("portal", NO_PORTAL, acesso)


def _sem_quebrar(relatorio: Relatorio, secao: str, nome: str, parte: Any) -> None:
    """Uma parte que quebra vira um erro no relatório; as outras seguem."""
    try:
        parte()
    except Exception as exc:  # noqa: BLE001 - o relatório mostra; nada derruba a conferência inteira
        relatorio.add(secao, ERRO, f"{nome}: não deu para conferir", f"{type(exc).__name__}: {exc}")


# -- o comando ------------------------------------------------------------------------------------------------------

def conferir(pasta: Path, *, arquivo_job: Path | None = None, rodar: bool | None = None, prontidao: bool = True,
             pytest: bool = True) -> Relatorio:
    """``rodar``: None roda, menos na automação de tela (abre o programa de verdade); True ou False forçam."""
    pasta = pasta.resolve()
    resultado = validar(pasta)
    projeto = ler(pasta)
    dados = projeto.manifesto or {}
    relatorio = Relatorio(resultado.automacao)
    _achados(relatorio, resultado.achados)
    if not dados:
        return relatorio  # sem automation.yaml, o validador já disse o que fazer
    _manifesto(relatorio, dados)
    execucao = dados.get("execution") if isinstance(dados.get("execution"), dict) else {}
    modo = str(execucao.get("mode") or "segundo_plano")
    chamadas = _uso_no_codigo(relatorio, pasta, modo)
    _python_do_projeto(relatorio, pasta)
    if not resultado.ok:
        relatorio.add("resultado", PULADO, "testes e rodada sem o Portal: corrija antes os erros do validador")
    else:
        if pytest:
            _pytest(relatorio, pasta)
        if rodar is False:
            relatorio.add("resultado", PULADO, "rodada sem o Portal (--sem-rodar)")
        elif rodar is None and modo == "tela":
            relatorio.add("resultado", PULADO, "automação de tela abre o programa de verdade: rode com --rodar numa "
                          "máquina onde isso pode acontecer")
        else:
            _sem_quebrar(relatorio, "resultado", "rodada sem o Portal", lambda: _rodar(relatorio, pasta, dados, arquivo_job))
    if prontidao:
        _sem_quebrar(relatorio, "maquina", "testes de prontidão", lambda: _prontidao(relatorio, pasta))
    else:
        relatorio.add("maquina", PULADO, "testes de prontidão (--sem-prontidao)")
    do_validador = {(a.codigo, a.arquivo, a.linha) for a in resultado.achados}
    _sem_quebrar(relatorio, "identidade", "pacote", lambda: _pacote(relatorio, pasta, do_validador))
    _no_portal(relatorio, dados, chamadas)
    return relatorio


MARCAS = {OK: "ok     ", ERRO: "ERRO   ", AVISO: "AVISO  ", REVISAR: "REVISAR", PULADO: "PULADO ", NO_PORTAL: "FAZER  "}
ORDEM = [ERRO, AVISO, REVISAR, PULADO, NO_PORTAL, OK]


def formatar(relatorio: Relatorio) -> str:
    a = relatorio.automacao
    linhas = [f"Conferência de {a.get('name') or a.get('id') or 'automação'} ({a.get('id')} {a.get('version') or ''})"
              .replace(" )", ")"), ""]
    for chave, titulo in SECOES:
        itens = relatorio.secoes[chave]
        if not itens:
            continue
        linhas.append(titulo)
        for linha in sorted(itens, key=lambda l: ORDEM.index(l.situacao)):
            codigo = f" [{linha.codigo}]" if linha.codigo else ""
            junto = f": {linha.detalhe}" if linha.situacao == OK and linha.detalhe else ""
            linhas.append(f"  {MARCAS.get(linha.situacao, linha.situacao)} {linha.texto}{junto}{codigo}")
            for parte in linha.detalhe.splitlines() if linha.situacao != OK else []:
                linhas.append(f"            {parte}")
            if linha.como_resolver:
                linhas.append(f"            como resolver: {linha.como_resolver}")
        linhas.append("")
    linhas.append(relatorio.veredito())
    if relatorio.pode_publicar:
        linhas.append("REVISAR é o que só você consegue garantir: diga no relatório da entrega. FAZER é o que "
                      "configurar no Portal depois de publicar. Cada seção é explicada na lista de critérios da skill "
                      "portal-automacao (references/criterios.md).")
    return "\n".join(linhas)


def main(pasta: Path, *, arquivo_job: Path | None = None, rodar: bool | None = None, prontidao: bool = True,
         pytest: bool = True, em_json: bool = False) -> int:
    if not pasta.is_dir():
        print(f"pasta não encontrada: {pasta}", file=sys.stderr)
        return 2
    relatorio = conferir(pasta, arquivo_job=arquivo_job, rodar=rodar, prontidao=prontidao, pytest=pytest)
    texto = json.dumps(relatorio.como_dict(), ensure_ascii=False, indent=2) if em_json else formatar(relatorio)
    try:
        print(texto)
    except UnicodeEncodeError:  # console antigo do Windows: troca o que não cabe
        print(texto.encode(sys.stdout.encoding or "ascii", errors="replace").decode(sys.stdout.encoding or "ascii"))
    return 0 if relatorio.pode_publicar else 1
