"""Publicação das versões do Portal Biason (o Agent), neste PC (Fase 4, decisão D1 de 30/11/2026).

A chave que assina as versões fica num arquivo cifrado com senha, fora do repositório (por padrão em
``%USERPROFILE%\\Portal Biason - chaves``). O Portal recebe a versão já assinada e só distribui: quem invadir o
Portal não consegue mandar código para as máquinas. A raiz (``tools/raiz``) declara quais chaves valem.

Comandos:

- ``criar-chave``: cria a chave de um papel (``agent``; depois ``conteudo``): privada cifrada com senha
  (16 caracteres ou mais, a mesma cifragem da raiz) e pública ao lado.
- ``pedido``: o pedido de declaração com as chaves públicas, para a raiz assinar (``raiz.py assinar``).
- ``assinar-versao``: monta o ZIP do núcleo (sempre igual para os mesmos arquivos), o manifesto
  (``contracts/release/v1``, tipo ``agent``, chave ``portal-biason``, com cada arquivo do ZIP) e o assina.

Exemplos::

    python tools/publicacao/publicacao.py criar-chave --papel agent
    python tools/publicacao/publicacao.py pedido --sequencia 1 --saida pedido-de-declaracao.json
    python tools/raiz/raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\\raiz-privada.pem --raiz-publica E:\\raiz.pem
    python tools/publicacao/publicacao.py assinar-versao --pasta agent/artefatos/0.3.0/publicado/nucleo --versao 0.3.0 \\
        --versao-minima 0.2.0 --saida agent/versoes/0.3.0
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "raiz"))

import raiz  # noqa: E402  (a mesma cifragem por senha, o mesmo JSON canônico e a mesma assinatura ES256)
from cryptography.hazmat.primitives.asymmetric import ec  # noqa: E402

CHAVE_DO_AGENT = "portal-biason"
FORMATO_MANIFESTO = "biason-release/1"
NOME_DO_PACOTE = "nucleo.zip"
NOME_DO_ENVELOPE = "manifesto-assinado.json"
DATA_FIXA_DO_ZIP = (1980, 1, 1, 0, 0, 0)


def pasta_padrao() -> Path:
    return Path(os.environ.get("USERPROFILE", str(Path.home()))) / "Portal Biason - chaves"


def _agora() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%SZ")


def criar_chave(papel: str, pasta: Path, senha: str, iteracoes: int = raiz.ITERACOES) -> tuple[Path, Path]:
    """Cria ``chave-<papel>-privada.pem`` (cifrada) e ``chave-<papel>.pem`` (pública). Nunca sobrescreve."""
    if papel not in raiz.PAPEIS:
        raise raiz.Falha(f"papel desconhecido: {papel}")
    if len(senha) < raiz.SENHA_MINIMA:
        raise raiz.Falha(f"senha curta: {len(senha)} caracteres; o mínimo é {raiz.SENHA_MINIMA}.")
    privada, publica = pasta / f"chave-{papel}-privada.pem", pasta / f"chave-{papel}.pem"
    if privada.exists() or publica.exists():
        raise raiz.Falha(f"já existe uma chave {papel} em {pasta}: nada foi criado")
    pasta.mkdir(parents=True, exist_ok=True)
    chave = ec.generate_private_key(ec.SECP256R1())
    privada.write_bytes(raiz.cifrar_privada(chave, senha, iteracoes))
    publica.write_text(raiz.pem_publico(chave.public_key()), encoding="ascii")
    return privada, publica


def montar_pedido(chaves: list[tuple[Path, str]], sequencia: int, validade_dias: int = 365) -> dict[str, Any]:
    """O pedido de declaração (``release/v1/pedido-de-declaracao``) com as chaves públicas e o papel de cada uma."""
    itens = []
    for caminho, papel in chaves:
        publica = raiz.chave_publica(caminho.read_text(encoding="ascii"))
        itens.append({"key_id": raiz.key_id(publica), "papel": papel, "chave_publica": raiz.pem_publico(publica),
                      "descricao": f"chave {papel} deste PC ({caminho.name})"})
    return {"formato": raiz.FORMATO_PEDIDO, "gerado_em": _agora(), "sequencia": sequencia, "validade_dias": validade_dias,
            "chaves": itens}


def _arquivos(pasta: Path) -> list[Path]:
    arquivos = sorted((p for p in pasta.rglob("*") if p.is_file()), key=lambda p: p.relative_to(pasta).as_posix())
    if not arquivos:
        raise raiz.Falha(f"nenhum arquivo em {pasta}")
    return arquivos


def montar_pacote(pasta: Path, destino: Path) -> list[dict[str, Any]]:
    """O ZIP do núcleo, sempre igual para os mesmos arquivos (ordem e data fixas). Devolve a lista do manifesto."""
    lista = []
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zip_:
        for arquivo in _arquivos(pasta):
            caminho = arquivo.relative_to(pasta).as_posix()
            conteudo = arquivo.read_bytes()
            info = zipfile.ZipInfo(caminho, date_time=DATA_FIXA_DO_ZIP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zip_.writestr(info, conteudo)
            lista.append({"caminho": caminho, "sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho": len(conteudo)})
    return lista


def assinar_versao(pasta: Path, versao: str, versao_minima: str, chave_privada: ec.EllipticCurvePrivateKey,
                   saida: Path, commit: str | None = None, publicado_em: str | None = None) -> Path:
    """Monta ``nucleo.zip`` e ``manifesto-assinado.json`` em ``saida``. Versão já publicada não muda."""
    if (saida / NOME_DO_ENVELOPE).exists():
        raise raiz.Falha(f"a versão {versao} já está publicada em {saida}: versão publicada não muda")
    saida.mkdir(parents=True, exist_ok=True)
    pacote = saida / NOME_DO_PACOTE
    arquivos = montar_pacote(pasta, pacote)
    conteudo = pacote.read_bytes()
    manifesto: dict[str, Any] = {
        "formato": FORMATO_MANIFESTO, "tipo": "agent", "chave": CHAVE_DO_AGENT, "versao": versao,
        "versao_minima": versao_minima, "publicado_em": publicado_em or _agora(),
        "pacote": {"sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho": len(conteudo)}, "arquivos": arquivos,
    }
    if commit:
        manifesto["commit"] = commit
    assinatura = {"key_id": raiz.key_id(chave_privada.public_key()), "alg": "ES256", "assinatura": raiz.assinar(chave_privada, manifesto)}
    envelope = {"manifesto": manifesto, "assinaturas": [assinatura]}
    destino = saida / NOME_DO_ENVELOPE
    destino.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def _abrir_chave(caminho: Path, ler_senha: Callable[[str], str]) -> ec.EllipticCurvePrivateKey:
    if not caminho.is_file():
        raise raiz.Falha(f"chave não encontrada: {caminho} (crie com: publicacao.py criar-chave --papel agent)")
    return raiz.abrir_privada(caminho.read_bytes(), ler_senha(f"Senha da chave {caminho.name} (não aparece): "))


def main(argumentos: list[str] | None = None, ler_senha: Callable[[str], str] = getpass.getpass) -> int:
    leitor = argparse.ArgumentParser(description="Publicação das versões do Portal Biason (o Agent).")
    comandos = leitor.add_subparsers(dest="comando", required=True)
    criar = comandos.add_parser("criar-chave")
    criar.add_argument("--papel", default="agent", choices=raiz.PAPEIS)
    criar.add_argument("--pasta", type=Path, default=pasta_padrao())
    pedido = comandos.add_parser("pedido")
    pedido.add_argument("--pasta", type=Path, default=pasta_padrao())
    pedido.add_argument("--sequencia", type=int, required=True)
    pedido.add_argument("--dias", type=int, default=365)
    pedido.add_argument("--saida", type=Path, default=Path("pedido-de-declaracao.json"))
    versao = comandos.add_parser("assinar-versao")
    versao.add_argument("--pasta", type=Path, required=True, help="a pasta publicada do núcleo")
    versao.add_argument("--versao", required=True)
    versao.add_argument("--versao-minima", required=True)
    versao.add_argument("--saida", type=Path, required=True)
    versao.add_argument("--commit")
    versao.add_argument("--chave", type=Path, default=pasta_padrao() / "chave-agent-privada.pem")
    args = leitor.parse_args(argumentos)
    try:
        if args.comando == "criar-chave":
            senha = ler_senha(f"Senha da chave {args.papel} ({raiz.SENHA_MINIMA} caracteres ou mais, não aparece): ")
            if ler_senha("Repita a senha: ") != senha:
                raise raiz.Falha("as senhas não são iguais: nada foi criado")
            privada, publica = criar_chave(args.papel, args.pasta, senha)
            print(f"Chave {args.papel} criada: {privada} (cifrada) e {publica}.")
            print(f"key_id: {raiz.key_id(raiz.chave_publica(publica.read_text(encoding='ascii')))}")
        elif args.comando == "pedido":
            chaves = [(args.pasta / f"chave-{papel}.pem", papel) for papel in raiz.PAPEIS if (args.pasta / f"chave-{papel}.pem").is_file()]
            if not chaves:
                raise raiz.Falha(f"nenhuma chave pública em {args.pasta}")
            args.saida.write_text(json.dumps(montar_pedido(chaves, args.sequencia, args.dias), ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
            print(f"Pedido gravado em {args.saida}. Assine com a raiz: python tools/raiz/raiz.py assinar --pedido {args.saida} ...")
        else:
            chave = _abrir_chave(args.chave, ler_senha)
            destino = assinar_versao(args.pasta, args.versao, args.versao_minima, chave, args.saida, args.commit)
            print(f"Versão {args.versao} assinada: {destino}")
        return 0
    except raiz.Falha as exc:
        print(f"recusado: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
