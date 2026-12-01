"""Eco: a automação de certificação do Portal Biason (plano do Agent, Fase 5, item 11).

Passa por tudo o que uma automação de verdade usa, sem mexer em nada fora da própria pasta de trabalho, para provar
que uma máquina executa direito: etapas, itens, progresso, log, passo com print, arquivo entregue, segredo, e-mail pelo
Portal e "parar depois do item". Cada parte só roda quando o parâmetro dela vem no pedido:

- ``itens`` do job (ou um item ``eco`` quando não vem nenhum);
- ``segredo``: a chave de um segredo ligado à automação; o eco pede, confere que veio e escreve no log uma linha com o
  valor de propósito (o log no Portal tem de mostrar ``***``);
- ``email_para``: manda um e-mail pelo Portal e registra a situação;
- ``espera_s``: segundos parado em cada item (para testar "parar depois do item" e cancelar).

Termina com ``ok`` e uma linha do que fez; qualquer parte que falhar vira ``erro`` com o motivo.
"""

from __future__ import annotations

import os
import platform
import sys
import tempfile
import time
from pathlib import Path

from portal_automacoes import VERSAO_SDK, Automacao, job_atual

VERSAO = "1.0.0"


def _print(texto: str):
    """Uma imagem de verdade (gradiente e texto), para o passo: imagem de uma cor só não sai da máquina."""
    from PIL import Image, ImageDraw

    imagem = Image.new("RGB", (480, 160))
    desenho = ImageDraw.Draw(imagem)
    for x in range(480):
        desenho.line([(x, 0), (x, 159)], fill=(x // 2, 80, 255 - x // 2))
    desenho.text((16, 64), texto[:60], fill=(255, 255, 255))
    return imagem


def main() -> int:
    job = job_atual()
    parametros = job.get("parametros") or {}
    itens = job.get("itens") or [{"chave": "eco", "rotulo": "Eco"}]
    espera = float(parametros.get("espera_s") or 0)
    feitos: list[str] = []
    with Automacao.conectar(versao_automacao=VERSAO) as a:
        with a.etapa("iniciar"):
            a.log(f"eco {VERSAO}: Python {platform.python_version()}, SDK {VERSAO_SDK}, modo {a.modo}")
            a.log(f"isolado={sys.flags.isolated} sem_pycache={sys.dont_write_bytecode} venv={sys.prefix != sys.base_prefix}")
            if chave := parametros.get("segredo"):
                segredo = a.segredo(str(chave))
                ocultos = [campo for campo in segredo if campo in segredo.ocultos]
                a.log(f"segredo {chave}: {len(segredo)} campo(s), {len(ocultos)} oculto(s)")
                for campo in ocultos:
                    a.log(f"eco do segredo ({campo}): {segredo[campo]}")  # de propósito: tem de chegar como ***
                feitos.append("segredo")
        for indice, item in enumerate(itens, 1):
            chave = str(item.get("chave") or item.get("codigo") or indice) if isinstance(item, dict) else str(item)
            with a.item(chave, rotulo=(item.get("rotulo") if isinstance(item, dict) else None) or chave):
                with a.etapa("eco"):
                    a.progresso(indice, len(itens), f"item {chave}")
                    a.passo(f"eco do item {chave}", tipo="abriu", imagem=_print(f"eco {VERSAO} - item {chave}"))
                    if espera > 0:
                        time.sleep(espera)
                a.resumo(f"item {chave} ok")
            if a.deve_parar():
                a.log("parado depois do item, como pedido")
                feitos.append("parou")
                break
        with a.etapa("entregar"):
            pasta = Path(os.environ.get("AUTOMATION_TEMP_PATH") or tempfile.gettempdir())
            arquivo = pasta / "eco.txt"
            arquivo.write_text(f"eco {VERSAO}: {len(itens)} item(ns)\n", encoding="utf-8")
            a.arquivo(arquivo, nome="eco.txt")
            feitos.append("arquivo")
            if para := parametros.get("email_para"):
                enviado = a.email(str(para), f"Eco {VERSAO}", texto="Teste da automação de certificação do Portal Biason.",
                                  chave="eco")
                a.log(f"e-mail pelo Portal: {enviado.get('situacao')}")
                feitos.append("email")
        a.log(f"eco {VERSAO} terminou: {', '.join(feitos) or 'só eventos'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
