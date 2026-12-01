"""Publicação neste PC (Fase 4, decisão D1 de 30/11/2026; automações na Fase 5): versões do Portal Biason (o Agent)
e versões de automação.

As chaves que assinam ficam em arquivos cifrados com senha, fora do repositório (por padrão em
``%USERPROFILE%\\Portal Biason - chaves``): a de papel ``agent`` (versões do Agent) e a de papel ``conteudo``
(automações). O Portal recebe o que já vem assinado e só distribui: quem invadir o Portal não consegue mandar
código para as máquinas. A raiz (``tools/raiz``) declara quais chaves valem.

Comandos:

- ``criar-chave``: cria a chave de um papel (``agent`` ou ``conteudo``): privada cifrada com senha
  (16 caracteres ou mais, a mesma cifragem da raiz) e pública ao lado. Nunca sobrescreve.
- ``pedido``: o pedido de declaração com as chaves públicas da pasta, para a raiz assinar (``raiz.py
  assinar``). Exige as duas (``agent`` e ``conteudo``): a declaração nova substitui a vigente.
- ``assinar-versao``: monta o ZIP do núcleo (sempre igual para os mesmos arquivos), o manifesto
  (``contracts/release/v1``, tipo ``agent``, chave ``portal-biason``, com cada arquivo do ZIP) e o assina.
- ``assinar-runtime``: o Python das automações (Fase 5). Recebe a pasta ``python`` de um
  ``python-build-standalone`` (install_only, Windows x64) já extraída, confere que o ``python.exe`` dela é da versão
  pedida, monta o ``runtime.zip`` sem o que a máquina não usa (testes, IDLE, Tk, documentação, cabeçalhos, ``Scripts``,
  ``site-packages`` e ``__pycache__``) e assina com a chave de conteúdo (tipo ``runtime``, chave ``python``). Grava em
  ``agent/runtimes/python/<versao>/``; o Portal entrega a cada máquina que roda uma automação desse Python.
- ``assinar-automacao``: lê o ``pedido-de-assinatura.json`` baixado do Portal (Automações › Técnico ›
  Assinar e publicar), confere com o contrato, mostra o que vai ser assinado, pede SIM e a senha e grava o
  ``manifesto-assinado.json``, que volta ao Portal pelo botão Enviar assinatura.

Exemplos::

    python tools/publicacao/publicacao.py criar-chave --papel agent
    python tools/publicacao/publicacao.py criar-chave --papel conteudo
    python tools/publicacao/publicacao.py pedido --sequencia 1 --saida pedido-de-declaracao.json
    python tools/raiz/raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\\raiz-privada.pem --raiz-publica E:\\raiz.pem
    python tools/publicacao/publicacao.py assinar-versao --pasta agent/artefatos/0.3.0/publicado/nucleo --versao 0.3.0 \\
        --versao-minima 0.2.0 --saida agent/versoes/0.3.0
    python tools/publicacao/publicacao.py assinar-runtime --pasta C:\\baixados\\python --versao 3.13.9
    python tools/publicacao/publicacao.py assinar-automacao --pedido pedido-de-assinatura.json --saida manifesto-assinado.json

``assinar-automacao`` confere o pedido com os schemas de ``contracts/release/v1`` e precisa do pacote ``jsonschema``
(o Python do backend já tem: ``backend\\.venv\\Scripts\\python.exe``).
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
FORMATO_DO_PEDIDO_DE_ASSINATURA = "biason-pedido-de-assinatura/1"
NOME_DO_PACOTE = "nucleo.zip"
NOME_DO_PACOTE_DO_RUNTIME = "runtime.zip"
CHAVE_DO_PYTHON = "python"
MAXIMO_DE_ARQUIVOS = 5000
# O que o Python da máquina não usa: as automações só rodam (nada é compilado, nada vem de fora do venv).
FORA_DO_RUNTIME = ("lib/test", "lib/idlelib", "lib/tkinter", "lib/turtledemo", "lib/site-packages", "include", "libs",
                   "scripts", "tcl", "share", "doc", "tools")
NOME_DO_ENVELOPE = "manifesto-assinado.json"
DATA_FIXA_DO_ZIP = (1980, 1, 1, 0, 0, 0)
CONTRATO = Path(__file__).resolve().parents[2] / "contracts" / "release" / "v1"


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


def _arquivos(pasta: Path, incluir: Callable[[str], bool] = lambda _: True) -> list[Path]:
    arquivos = sorted((p for p in pasta.rglob("*") if p.is_file() and incluir(p.relative_to(pasta).as_posix())),
                      key=lambda p: p.relative_to(pasta).as_posix())
    if not arquivos:
        raise raiz.Falha(f"nenhum arquivo em {pasta}")
    return arquivos


def montar_pacote(pasta: Path, destino: Path, incluir: Callable[[str], bool] = lambda _: True) -> list[dict[str, Any]]:
    """O ZIP, sempre igual para os mesmos arquivos (ordem e data fixas). Devolve a lista do manifesto."""
    lista = []
    with zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zip_:
        for arquivo in _arquivos(pasta, incluir):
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


def no_runtime(caminho: str) -> bool:
    """Se o arquivo (relativo, com '/') entra no ``runtime.zip``."""
    minusculo = caminho.lower()
    if "__pycache__" in minusculo.split("/") or minusculo.endswith((".pyc", ".pdb")):
        return False
    return not any(minusculo == fora or minusculo.startswith(fora + "/") for fora in FORA_DO_RUNTIME)


def versao_do_python(python: Path) -> str:
    """A versão que o ``python.exe`` diz ter (isolado: nada do PATH nem das variáveis de ambiente entra)."""
    import subprocess

    try:
        saida = subprocess.run([str(python), "-I", "-c", "import platform; print(platform.python_version())"],
                               capture_output=True, text=True, timeout=60, check=True).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise raiz.Falha(f"não consegui rodar {python}: {exc}") from None
    return saida.strip()


def assinar_runtime(pasta: Path, versao: str, chave_privada: ec.EllipticCurvePrivateKey, saida: Path, *,
                    chave: str = CHAVE_DO_PYTHON, publicado_em: str | None = None,
                    versao_do_python: Callable[[Path], str] = versao_do_python) -> Path:
    """Monta ``runtime.zip`` e ``manifesto-assinado.json`` em ``saida``. Versão já publicada não muda.

    ``versao_minima`` é ``0.0.0``: cada automação fixa o Python dela (``.python-version`` no pacote assinado), então
    uma máquina pode ter várias versões lado a lado e nenhuma barra a outra."""
    if (saida / NOME_DO_ENVELOPE).exists():
        raise raiz.Falha(f"o {chave} {versao} já está publicado em {saida}: versão publicada não muda")
    python = pasta / "python.exe"
    if not python.is_file():
        raise raiz.Falha(f"não há python.exe em {pasta}: aponte para a pasta python do python-build-standalone extraído")
    encontrada = versao_do_python(python)
    if encontrada != versao:
        raise raiz.Falha(f"o python.exe de {pasta} é {encontrada or 'desconhecido'}, não {versao}")
    if len(_arquivos(pasta, no_runtime)) > MAXIMO_DE_ARQUIVOS:
        raise raiz.Falha(f"mais de {MAXIMO_DE_ARQUIVOS} arquivos em {pasta} (o contrato não aceita)")
    saida.mkdir(parents=True, exist_ok=True)
    pacote = saida / NOME_DO_PACOTE_DO_RUNTIME
    arquivos = montar_pacote(pasta, pacote, no_runtime)
    conteudo = pacote.read_bytes()
    manifesto: dict[str, Any] = {
        "formato": FORMATO_MANIFESTO, "tipo": "runtime", "chave": chave, "versao": versao, "versao_minima": "0.0.0",
        "publicado_em": publicado_em or _agora(),
        "pacote": {"sha256": hashlib.sha256(conteudo).hexdigest(), "tamanho": len(conteudo)}, "arquivos": arquivos,
    }
    assinatura = raiz.assinar(chave_privada, manifesto)
    if not raiz.assinatura_confere(chave_privada.public_key(), manifesto, assinatura):
        pacote.unlink()
        raise raiz.Falha("a assinatura feita não confere: nada foi gravado")
    envelope = {"manifesto": manifesto, "assinaturas": [{"key_id": raiz.key_id(chave_privada.public_key()), "alg": "ES256",
                                                         "assinatura": assinatura}]}
    destino = saida / NOME_DO_ENVELOPE
    destino.write_text(json.dumps(envelope, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return destino


def _abrir_chave(caminho: Path, ler_senha: Callable[[str], str], papel: str = "agent") -> ec.EllipticCurvePrivateKey:
    if not caminho.is_file():
        raise raiz.Falha(f"chave não encontrada: {caminho} (crie com: publicacao.py criar-chave --papel {papel})")
    return raiz.abrir_privada(caminho.read_bytes(), ler_senha(f"Senha da chave {caminho.name} (não aparece): "))


# ------------------------------------------------------------------------------ automações


def _validador_do_pedido() -> Any:
    """O schema ``pedido-de-assinatura`` com os outros de ``contracts/release/v1`` (o manifesto e os comuns)."""
    try:
        from jsonschema import Draft202012Validator
        from referencing import Registry, Resource
    except ImportError:
        raise raiz.Falha("falta o pacote jsonschema para conferir o pedido: rode com backend\\.venv\\Scripts\\python.exe "
                         "ou instale (python -m pip install jsonschema)") from None
    schemas = {arquivo.name: json.loads(arquivo.read_text(encoding="utf-8")) for arquivo in CONTRATO.glob("*.schema.json")}
    if "pedido-de-assinatura.schema.json" not in schemas:
        raise raiz.Falha(f"não achei os schemas do contrato em {CONTRATO}")
    registro = Registry().with_resources((schema["$id"], Resource.from_contents(schema)) for schema in schemas.values())
    return Draft202012Validator(schemas["pedido-de-assinatura.schema.json"], registry=registro)


def ler_pedido_de_assinatura(conteudo: bytes) -> dict[str, Any]:
    """O ``pedido-de-assinatura.json`` do Portal, conferido: JSON do contrato, schema, o que o schema não diz
    (caminhos e wheels únicos, ``entrada.caminho`` entre os arquivos) e o hash do manifesto. Recusa com
    ``raiz.Recusada`` (``MANIFESTO_INVALIDO``)."""
    pedido = raiz.ler_json(conteudo)
    erros = sorted(_validador_do_pedido().iter_errors(pedido), key=lambda erro: [str(p) for p in erro.absolute_path])
    if erros:
        onde = "/".join(str(parte) for parte in erros[0].absolute_path) or "(raiz)"
        raise raiz.Recusada("MANIFESTO_INVALIDO", f"o pedido sai do contrato em {onde}: {erros[0].message[:200]}")
    manifesto = pedido["manifesto"]
    caminhos = [arquivo["caminho"] for arquivo in manifesto.get("arquivos", [])]
    wheels = [wheel["nome"] for wheel in (manifesto.get("dependencias") or {}).get("wheels", [])]
    if len(set(caminhos)) != len(caminhos) or len(set(wheels)) != len(wheels):
        raise raiz.Recusada("MANIFESTO_INVALIDO", "caminho ou wheel repetido no manifesto")
    caminho_da_entrada = manifesto["entrada"].get("caminho")
    if caminho_da_entrada is not None and caminho_da_entrada not in caminhos:
        raise raiz.Recusada("MANIFESTO_INVALIDO", f"entrada.caminho fora dos arquivos do pacote: {raiz._visivel(caminho_da_entrada)}")
    if hashlib.sha256(raiz.canonicalizar(manifesto)).hexdigest() != pedido["hash_do_manifesto"]:
        raise raiz.Recusada("MANIFESTO_INVALIDO", "o hash do manifesto não confere com o do pedido")
    return pedido


def _descrever_entrada(entrada: dict[str, Any]) -> str:
    alvo = entrada.get("caminho") or entrada.get("modulo")
    if entrada.get("funcao"):
        alvo = f"{alvo}:{entrada['funcao']}"
    texto = f"{entrada['tipo']} {alvo} (modo {entrada['modo']})"
    if entrada.get("argumentos"):
        texto += " com argumentos " + " ".join(repr(argumento) for argumento in entrada["argumentos"])
    return raiz._visivel(texto)


def assinar_automacao(pedido_caminho: Path, saida: Path, chave_caminho: Path, *, ler_senha: Callable[[str], str],
                      perguntar: Callable[[str], str], escrever: Callable[[str], None] = print,
                      agora: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> Path:
    """Assina o manifesto do pedido com a chave de conteúdo e grava o envelope em ``saida`` (nunca sobrescreve)."""
    if saida.exists():
        raise raiz.Falha(f"já existe {saida}; nada foi sobrescrito (use outro --saida)")
    pedido = ler_pedido_de_assinatura(raiz._ler(pedido_caminho, "pedido de assinatura"))
    if datetime.strptime(pedido["valido_ate"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) <= agora():
        raise raiz.Falha(f"o pedido venceu em {pedido['valido_ate']}: prepare outro no Portal (Assinar e publicar)")
    manifesto = pedido["manifesto"]
    escrever("Versão de automação a assinar")
    escrever(f"  automação:  {raiz._visivel(pedido['automacao'])} ({manifesto['chave']})")
    escrever(f"  versão:     {manifesto['versao']} (mínima aceita: {manifesto['versao_minima']})")
    escrever(f"  commit:     {manifesto.get('commit') or 'sem commit informado'}")
    escrever(f"  pacote:     SHA-256 {manifesto['pacote']['sha256']}, {manifesto['pacote']['tamanho']} bytes")
    escrever(f"  arquivos:   {len(manifesto.get('arquivos', []))}, cada um com o seu SHA-256")
    escrever(f"  como roda:  {_descrever_entrada(manifesto['entrada'])}")
    escrever(f"  hash do manifesto: {pedido['hash_do_manifesto']}")
    escrever(f"  pedido {pedido['pedido']}, vale até {pedido['valido_ate']}")
    escrever("Confira com o que o Portal mostra em Assinar e publicar.")
    if perguntar("Digite SIM para assinar: ").strip() != "SIM":
        raise raiz.Falha("cancelado: nada foi assinado")
    chave = _abrir_chave(chave_caminho, ler_senha, "conteudo")
    assinatura = raiz.assinar(chave, manifesto)
    if not raiz.assinatura_confere(chave.public_key(), manifesto, assinatura):
        raise raiz.Falha("a assinatura feita não confere: nada foi gravado")
    key_id = raiz.key_id(chave.public_key())
    envelope = {"manifesto": manifesto, "assinaturas": [{"key_id": key_id, "alg": "ES256", "assinatura": assinatura}]}
    raiz._gravar_novo(saida, (json.dumps(envelope, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    escrever(f"Assinada com a chave {key_id} e gravada em {saida}.")
    escrever("Envie esse arquivo no Portal (Assinar e publicar > Enviar assinatura): o Portal confere a cadeia antes de publicar.")
    return saida


def main(argumentos: list[str] | None = None, ler_senha: Callable[[str], str] = getpass.getpass,
         perguntar: Callable[[str], str] = input) -> int:
    leitor = argparse.ArgumentParser(description="Publicação neste PC: versões do Portal Biason (o Agent) e de automações.")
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
    runtime = comandos.add_parser("assinar-runtime")
    runtime.add_argument("--pasta", type=Path, required=True, help="a pasta python do python-build-standalone extraído")
    runtime.add_argument("--versao", required=True, help="a versão do Python (3.13.9)")
    runtime.add_argument("--saida", type=Path, help="padrão: agent/runtimes/python/<versao>")
    runtime.add_argument("--chave", type=Path, default=pasta_padrao() / "chave-conteudo-privada.pem")
    automacao = comandos.add_parser("assinar-automacao")
    automacao.add_argument("--pedido", type=Path, required=True, help="pedido-de-assinatura.json baixado do Portal")
    automacao.add_argument("--saida", type=Path, default=Path(NOME_DO_ENVELOPE), help="o manifesto assinado (nunca sobrescreve)")
    automacao.add_argument("--chave", type=Path, default=pasta_padrao() / "chave-conteudo-privada.pem")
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
            # A declaração nova substitui a vigente: sem um dos papéis, o que ele assina deixa de valer nas máquinas.
            faltando = [papel for papel in raiz.PAPEIS if papel not in {p for _, p in chaves}]
            if faltando:
                raise raiz.Falha(f"falta a chave {' e '.join(faltando)} em {args.pasta}; crie com: publicacao.py criar-chave "
                                 f"--papel {faltando[0]} (a declaração precisa das duas: agent e conteudo)")
            args.saida.write_text(json.dumps(montar_pedido(chaves, args.sequencia, args.dias), ensure_ascii=False, indent=2) + "\n",
                                  encoding="utf-8")
            print(f"Pedido gravado em {args.saida}. Assine com a raiz: python tools/raiz/raiz.py assinar --pedido {args.saida} ...")
        elif args.comando == "assinar-runtime":
            saida = args.saida or Path(__file__).resolve().parents[2] / "agent" / "runtimes" / CHAVE_DO_PYTHON / args.versao
            chave = _abrir_chave(args.chave, ler_senha, "conteudo")
            destino = assinar_runtime(args.pasta, args.versao, chave, saida)
            print(f"Python {args.versao} assinado: {destino}")
        elif args.comando == "assinar-automacao":
            assinar_automacao(args.pedido, args.saida, args.chave, ler_senha=ler_senha, perguntar=perguntar)
        else:
            chave = _abrir_chave(args.chave, ler_senha)
            destino = assinar_versao(args.pasta, args.versao, args.versao_minima, chave, args.saida, args.commit)
            print(f"Versão {args.versao} assinada: {destino}")
        return 0
    except raiz.Falha as exc:
        print(f"recusado: {raiz._visivel(exc)}", file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("cancelado: nada foi gravado", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
