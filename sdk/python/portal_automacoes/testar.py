"""``portal-automacoes testar``: confere a automação antes de publicar, sem o Portal.

    portal-automacoes testar [pasta]                      # validar + os testes do projeto (pytest)
    portal-automacoes testar [pasta] --rodar [--job ARQ]  # e roda a automação de verdade, com o Portal desligado

``--rodar`` roda o comando de início do ``automation.yaml`` com ``PORTAL_MODO=desligado`` e o job de exemplo
(``--job``, ou ``tests/job_exemplo.json``, ou ``job_exemplo.json``). O SDK grava cada evento num arquivo
(``PORTAL_REGISTRO_ARQUIVO``) e o teste confere o que o Portal veria: a execução começou e terminou, cada item do job
foi aberto e fechado, as etapas usadas estão declaradas. Não manda nada a lugar nenhum.

Automação de tela abre o programa de verdade: rode ``--rodar`` numa máquina onde isso pode acontecer.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .manifesto import ARQUIVO, ManifestoInvalido, comando_do_manifesto, ler_manifesto
from .transporte import TransporteDesligado

JOBS_DE_EXEMPLO = ("tests/job_exemplo.json", "job_exemplo.json")
TEMPO_PADRAO_S = 30 * 60


@dataclass
class Conferencia:
    nome: str
    ok: bool
    detalhe: str = ""


@dataclass
class Rodada:
    codigo_de_saida: int
    eventos: list[dict[str, Any]]
    conferencias: list[Conferencia] = field(default_factory=list)
    entregas: list[dict[str, Any]] = field(default_factory=list)  # arquivos, imagens e e-mails (0.15.0)

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.conferencias)

    @property
    def situacao(self) -> str | None:
        fim = next((e for e in reversed(self.eventos) if e.get("type") == "execucao.concluida"), None)
        return (fim or {}).get("payload", {}).get("situacao")


def rodar(pasta: Path, job: dict[str, Any], tempo_limite_s: float = TEMPO_PADRAO_S) -> Rodada:
    """Roda a automação da pasta com o job, sem Portal, e devolve os eventos que ela emitiu."""
    dados = ler_manifesto(pasta)
    if dados is None:
        raise ManifestoInvalido(f"falta o {ARQUIVO}")
    from .trabalhador import partes_do_comando, programa_do_comando

    comando = partes_do_comando(comando_do_manifesto(dados))
    # "python" é o Python que roda o portal-automacoes: o da .venv da automação, onde o SDK está.
    programa = sys.executable if comando[0].lower() in ("python", "python.exe", "py") else (
        programa_do_comando(comando, pasta) or comando[0])
    with tempfile.TemporaryDirectory(prefix="portal-testar-") as temporaria:
        pasta_temp = Path(temporaria)
        arquivo_job = pasta_temp / "job.json"
        arquivo_job.write_text(json.dumps(job, ensure_ascii=False), encoding="utf-8")
        registro = pasta_temp / "eventos.jsonl"
        ambiente = {chave: valor for chave, valor in os.environ.items()
                    if not chave.startswith(("PORTAL_", "AUTOMATION_"))}  # nada de um Portal de verdade
        ambiente.update({"PORTAL_MODO": "desligado", "PORTAL_JOB_ARQUIVO": str(arquivo_job),
                         "PORTAL_REGISTRO_ARQUIVO": str(registro), "PORTAL_FILA_DIR": str(pasta_temp / "fila"),
                         "PYTHONIOENCODING": "utf-8"})
        try:
            codigo = subprocess.run([programa, *comando[1:]], cwd=str(pasta), env=ambiente, timeout=tempo_limite_s,
                                    check=False).returncode
        except subprocess.TimeoutExpired:
            codigo = -1
        eventos = _linhas_json(registro)
        entregas = _linhas_json(TransporteDesligado.arquivo_de_entregas(registro))
    rodada = Rodada(codigo, eventos, entregas=entregas)
    rodada.conferencias = conferir(dados, job, rodada)
    return rodada


def _linhas_json(arquivo: Path) -> list[dict[str, Any]]:
    if not arquivo.is_file():
        return []
    return [json.loads(linha) for linha in arquivo.read_text(encoding="utf-8").splitlines() if linha.strip()]


def conferir(dados: dict[str, Any], job: dict[str, Any], rodada: Rodada) -> list[Conferencia]:
    eventos = rodada.eventos
    tipos = [e.get("type") for e in eventos]
    saida = [Conferencia("O comando terminou", rodada.codigo_de_saida == 0,
                         "saiu com 0" if rodada.codigo_de_saida == 0 else
                         "passou do tempo" if rodada.codigo_de_saida == -1 else f"saiu com {rodada.codigo_de_saida}"),
             Conferencia("Usa o SDK (execução iniciada)", "execucao.iniciada" in tipos,
                         "" if "execucao.iniciada" in tipos else "nenhum evento: o código não chamou Automacao.conectar()"),
             Conferencia("Execução concluída", "execucao.concluida" in tipos,
                         f"situação {rodada.situacao}" if rodada.situacao else "sem execucao.concluida")]
    if rodada.situacao is not None:
        saida.append(Conferencia("Terminou bem", rodada.situacao in ("ok", "atencao"), f"situação {rodada.situacao}"))
    abertos = {e["payload"]["item"] for e in eventos if e.get("type") == "item.iniciado"}
    fechados = {e["payload"]["item"] for e in eventos if e.get("type") == "item.concluido"}
    esperados = [str(i.get("chave") if isinstance(i, dict) else i) for i in job.get("itens") or []]
    if esperados:
        faltam = [c for c in esperados if c not in fechados]
        saida.append(Conferencia("Cada item do job foi feito", not faltam,
                                 f"{len(esperados)} item(ns)" if not faltam else f"sem fim: {', '.join(faltam[:10])}"))
    sem_fim = sorted(abertos - fechados)
    saida.append(Conferencia("Todo item aberto foi fechado", not sem_fim, ", ".join(sem_fim[:10])))
    declaradas = [str(e.get("chave")) for e in dados.get("etapas") or [] if isinstance(e, dict)]
    usadas = list(dict.fromkeys(e["payload"]["etapa"] for e in eventos if e.get("type") == "etapa.iniciada"))
    if declaradas:
        fora = [u for u in usadas if u not in declaradas]
        saida.append(Conferencia("Etapas usadas estão declaradas", not fora,
                                 f"{len(usadas)} etapa(s) usada(s)" if not fora else f"não declaradas: {', '.join(fora)}"))
    return saida


def job_de_exemplo(pasta: Path, arquivo: Path | None) -> tuple[dict[str, Any], str]:
    candidatos = [arquivo] if arquivo is not None else [pasta / nome for nome in JOBS_DE_EXEMPLO]
    for candidato in candidatos:
        if candidato is not None and candidato.is_file():
            return json.loads(candidato.read_text(encoding="utf-8")), str(candidato)
    if arquivo is not None:
        raise FileNotFoundError(f"job não encontrado: {arquivo}")
    return {"parametros": {}, "itens": []}, "nenhum (sem parâmetros nem itens)"


def main(pasta: Path, rodar_tambem: bool = False, arquivo_job: Path | None = None, pytest: bool = True) -> int:
    from .conformidade import formatar, validar

    resultado = validar(pasta)
    print(formatar(resultado))
    if not resultado.ok:
        return 1
    if pytest and any((pasta / nome).is_dir() for nome in ("tests", "test")):
        print("\nTestes do projeto (pytest):")
        if subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=str(pasta), check=False).returncode != 0:
            print("Os testes do projeto falharam.")
            return 1
    if not rodar_tambem:
        print("\nPara rodar a automação de verdade, sem o Portal: portal-automacoes testar --rodar")
        return 0
    job, origem = job_de_exemplo(pasta, arquivo_job)
    print(f"\nRodando a automação sem o Portal (job: {origem})...")
    rodada = rodar(pasta, job)
    for conferencia in rodada.conferencias:
        marca = "ok   " if conferencia.ok else "FALHA"
        print(f"  {marca} {conferencia.nome}" + (f": {conferencia.detalhe}" if conferencia.detalhe else ""))
    contagem: dict[str, int] = {}
    for evento in rodada.eventos:
        contagem[evento.get("type", "?")] = contagem.get(evento.get("type", "?"), 0) + 1
    print("  Eventos: " + ", ".join(f"{tipo} {n}" for tipo, n in sorted(contagem.items())))
    entregas: dict[str, int] = {}
    for entrega in rodada.entregas:
        entregas[entrega.get("tipo", "?")] = entregas.get(entrega.get("tipo", "?"), 0) + 1
    if entregas:
        print("  Entregas: " + ", ".join(f"{tipo} {n}" for tipo, n in sorted(entregas.items())))
    print("Tudo certo: pode publicar." if rodada.ok else "Corrija o que falhou antes de publicar.")
    return 0 if rodada.ok else 1
