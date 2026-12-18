"""As dependências buscadas pelo Portal ao publicar (10/12/2026): um índice simulado, nunca o PyPI de verdade."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import urllib.error
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("packaging")

from portal_automacoes import dependencias, pacote  # noqa: E402
from portal_automacoes._versao import VERSAO  # noqa: E402
from portal_automacoes.pacote import Arquivo, decidir  # noqa: E402

PASTA_DO_SDK = Path(__file__).resolve().parents[1]
INDICE = "https://indice.exemplo/simple/"
MANIFESTO = """schema_version: '1.2'
automation: {id: exemplo, name: Exemplo, version: 1.0.0}
entrypoint: {type: python-module, module: exemplo.principal}
"""


def _wheel(nome: str, versao: str, tag: str = "py3-none-any", requisitos: tuple[str, ...] = (),
           pede_python: str | None = None) -> tuple[str, bytes]:
    distribuicao = f"{nome.replace('-', '_')}-{versao}"
    metadados = ["Metadata-Version: 2.1", f"Name: {nome}", f"Version: {versao}"]
    if pede_python:
        metadados.append(f"Requires-Python: {pede_python}")
    metadados += [f"Requires-Dist: {r}" for r in requisitos]
    memoria = io.BytesIO()
    with zipfile.ZipFile(memoria, "w") as zf:
        zf.writestr(f"{distribuicao.split('-')[0]}/__init__.py", "")
        zf.writestr(f"{distribuicao}.dist-info/METADATA", "\n".join(metadados) + "\n")
    return f"{distribuicao}-{tag}.whl", memoria.getvalue()


class _Resposta(io.BytesIO):
    def __enter__(self) -> "_Resposta":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


class IndiceSimulado:
    """A API simples em JSON (PEP 691) e os arquivos, em memória."""

    def __init__(self) -> None:
        self.projetos: dict[str, list[dict]] = {}
        self.arquivos: dict[str, bytes] = {}
        self.pedidos: list[str] = []
        self.adulterar: set[str] = set()

    def publicar(self, projeto: str, nome_do_arquivo: str, conteudo: bytes, *, retirado: bool = False,
                 sha256: str | None = None) -> str:
        url = f"https://arquivos.exemplo/{nome_do_arquivo}"
        self.arquivos[url] = conteudo
        self.projetos.setdefault(projeto, []).append({
            "filename": nome_do_arquivo, "url": url, "yanked": retirado,
            "hashes": {"sha256": sha256 or hashlib.sha256(conteudo).hexdigest()}})
        return hashlib.sha256(conteudo).hexdigest()

    def wheel(self, nome: str, versao: str, tag: str = "py3-none-any", requisitos: tuple[str, ...] = (), **kw) -> str:
        arquivo, conteudo = _wheel(nome, versao, tag, requisitos, kw.pop("pede_python", None))
        return self.publicar(nome, arquivo, conteudo, **kw)

    def __call__(self, pedido, timeout: float = 0) -> _Resposta:  # noqa: ARG002 - o urlopen
        url = pedido.full_url
        self.pedidos.append(url)
        if url.startswith(INDICE):
            projeto = url[len(INDICE):].strip("/")
            if projeto not in self.projetos:
                raise urllib.error.HTTPError(url, 404, "não existe", {}, None)
            return _Resposta(json.dumps({"meta": {"api-version": "1.1"}, "name": projeto,
                                         "files": self.projetos[projeto]}).encode())
        conteudo = self.arquivos[url]
        return _Resposta(conteudo + b"x" if url in self.adulterar else conteudo)


@pytest.fixture
def indice() -> IndiceSimulado:
    return IndiceSimulado()


def _preparar(indice: IndiceSimulado, texto: str, tmp_path: Path, **kw) -> dependencias.Preparadas:
    kw.setdefault("pasta_do_sdk", PASTA_DO_SDK)
    return dependencias.preparar(texto, "3.12.10", tmp_path / "cache", indice=dependencias.Indice(INDICE, abrir=indice), **kw)


def test_busca_a_wheel_da_maquina_confere_o_hash_e_acrescenta_o_que_falta(indice, tmp_path: Path) -> None:
    indice.wheel("alfa", "1.0", requisitos=("beta>=2", 'gama; sys_platform == "linux"', 'delta; extra == "x"'))
    indice.wheel("beta", "2.0")
    indice.wheel("beta", "2.5", tag="cp312-cp312-manylinux_2_17_x86_64")
    sha_beta = indice.wheel("beta", "2.5", tag="cp312-cp312-win_amd64")
    indice.wheel("beta", "3.0rc1")
    indice.wheel("beta", "2.9", retirado=True)
    indice.wheel("janelas", "3", tag="cp311-cp311-win_amd64")
    sha_janelas = indice.wheel("janelas", "3", tag="cp312-cp312-win_amd64")
    texto = ("alfa==1.0  # a principal\n"
             'janelas==3 ; sys_platform == "win32"\n'
             'so-linux==1 ; sys_platform == "linux"\n')
    preparadas = _preparar(indice, texto, tmp_path, pasta_do_sdk=None)
    assert preparadas.ok, [a.mensagem for a in preparadas.achados]
    por_nome = {w.nome: w for w in preparadas.wheels}
    assert set(por_nome) == {"alfa", "beta", "janelas"}  # sem gama (linux), delta (extra) e so-linux
    assert por_nome["beta"].versao == "2.5" and por_nome["beta"].nome_do_arquivo.endswith("win_amd64.whl")
    assert por_nome["beta"].sha256 == sha_beta and not por_nome["beta"].pedida
    assert por_nome["janelas"].sha256 == sha_janelas and por_nome["janelas"].nome_do_arquivo.startswith("janelas-3-cp312")
    for wheel in preparadas.wheels:
        assert hashlib.sha256(wheel.arquivo.read_bytes()).hexdigest() == wheel.sha256
    assert [a.codigo for a in preparadas.achados] == ["DEPENDENCIA_ACRESCENTADA"]
    assert "beta==2.5" in preparadas.achados[0].mensagem
    linhas = [l for l in preparadas.requirements.splitlines() if l and not l.startswith("#")]
    assert linhas == [f"alfa==1.0 --hash=sha256:{por_nome['alfa'].sha256}",
                      f"beta==2.5 --hash=sha256:{sha_beta}", f"janelas==3 --hash=sha256:{sha_janelas}"]
    boas, ruins = pacote.dependencias_fixadas(preparadas.requirements)  # o formato que o Agent aceita
    assert len(boas) == 3 and not ruins
    # De novo: vem do cache, sem baixar.
    baixados = sum(1 for p in indice.pedidos if p.startswith("https://arquivos."))
    assert _preparar(indice, texto, tmp_path, pasta_do_sdk=None).ok
    assert sum(1 for p in indice.pedidos if p.startswith("https://arquivos.")) == baixados


@pytest.mark.parametrize(("texto", "codigo"), [
    ("alfa>=1\n", "DEPENDENCIA_SEM_VERSAO_EXATA"),
    ("git+https://exemplo/alfa.git\n", "DEPENDENCIA_SEM_VERSAO_EXATA"),
    ("--index-url https://outro/simple\nalfa==1.0\n", "DEPENDENCIA_SEM_VERSAO_EXATA"),
    ("so-fonte==1.0\n", "DEPENDENCIA_SEM_WHEEL"),
    ("so-linux==1.0\n", "DEPENDENCIA_SEM_WHEEL"),
    ("retirada==1.0\n", "DEPENDENCIA_SEM_WHEEL"),
    ("nao-existe==1.0\n", "DEPENDENCIA_SEM_WHEEL"),
    ("alfa==1.0\nbeta==1.0\n", "DEPENDENCIA_EM_CONFLITO"),
    ("alfa==1.0\nalfa==2.0\n", "DEPENDENCIA_REPETIDA"),
    (f"beta==2.0 --hash=sha256:{'c' * 64}\n", "WHEEL_COM_HASH_DIFERENTE"),
    ("velha==1.0\n", "DEPENDENCIA_PARA_OUTRO_PYTHON"),
    ("adulterada==1.0\n", "INDICE_INDISPONIVEL"),
    ("portal-automacoes-sdk==0.0.1\n", "SDK_EM_OUTRA_VERSAO"),
])
def test_recusa_o_que_a_maquina_nao_instalaria(indice, tmp_path: Path, texto: str, codigo: str) -> None:
    indice.wheel("alfa", "1.0", requisitos=("beta>=2",))
    indice.wheel("beta", "1.0")
    indice.wheel("beta", "2.0")
    indice.publicar("so-fonte", "so_fonte-1.0.tar.gz", b"fonte")
    indice.wheel("so-linux", "1.0", tag="cp312-cp312-manylinux_2_17_x86_64")
    indice.wheel("retirada", "1.0", retirado=True)
    indice.wheel("velha", "1.0", pede_python="<3.12")
    indice.wheel("adulterada", "1.0")
    indice.adulterar.add("https://arquivos.exemplo/adulterada-1.0-py3-none-any.whl")
    preparadas = _preparar(indice, texto, tmp_path)
    assert not preparadas.ok
    assert codigo in [a.codigo for a in preparadas.achados], [a.mensagem for a in preparadas.achados]
    assert not list((tmp_path / "cache").rglob("*.parcial"))


def test_o_sdk_vem_da_pasta_do_portal_numa_wheel_que_nao_muda(indice, tmp_path: Path) -> None:
    indice.wheel("jsonschema", "4.26.0")
    indice.wheel("pillow", "13.0.0", tag="cp312-cp312-win_amd64")
    preparadas = _preparar(indice, f"portal-automacoes-sdk[imagens]=={VERSAO}\n", tmp_path)
    assert preparadas.ok, [a.mensagem for a in preparadas.achados]
    por_nome = {w.nome: w for w in preparadas.wheels}
    assert set(por_nome) == {"portal-automacoes-sdk", "jsonschema", "pillow"}  # o extra imagens traz o pillow
    sdk = por_nome["portal-automacoes-sdk"]
    assert sdk.fonte == "sdk" and sdk.nome_do_arquivo == f"portal_automacoes_sdk-{VERSAO}-py3-none-any.whl"
    outra = dependencias.montar_wheel_do_sdk(PASTA_DO_SDK, tmp_path / "outra")
    assert hashlib.sha256(outra.read_bytes()).hexdigest() == sdk.sha256  # determinística
    with zipfile.ZipFile(outra) as zf:
        nomes = zf.namelist()
        assert "portal_automacoes/_versao.py" in nomes and "portal_automacoes/contrato/automation-manifest.schema.json" in nomes
        assert not any("__pycache__" in n for n in nomes)
        info = f"portal_automacoes_sdk-{VERSAO}.dist-info"
        assert nomes[-1] == f"{info}/RECORD"
        metadados = zf.read(f"{info}/METADATA").decode()
        assert f"Version: {VERSAO}" in metadados and 'Requires-Dist: pillow>=10; extra == "imagens"' in metadados
        assert "portal-automacoes = portal_automacoes.trabalhador:main" in zf.read(f"{info}/entry_points.txt").decode()
        for linha in zf.read(f"{info}/RECORD").decode().splitlines():
            caminho, resumo, tamanho = linha.split(",")
            if resumo:
                dados = zf.read(caminho)
                assert resumo == "sha256=" + base64.urlsafe_b64encode(hashlib.sha256(dados).digest()).rstrip(b"=").decode()
                assert int(tamanho) == len(dados)


@pytest.mark.parametrize("texto", ["", "jsonschema==4.26.0\n", 'portal-automacoes-sdk==0.0.1 ; sys_platform == "linux"\n'])
def test_o_sdk_entra_mesmo_sem_linha_no_requirements(indice, tmp_path: Path, texto: str) -> None:
    """O DET foi publicado sem a linha do SDK (18/12/2026): a máquina montou o Python sem ele, e o preparo dos dados
    terminou em "No module named portal_automacoes"."""
    indice.wheel("jsonschema", "4.26.0")
    preparadas = _preparar(indice, texto, tmp_path)
    assert preparadas.ok, [a.mensagem for a in preparadas.achados]
    sdk = next(w for w in preparadas.wheels if w.nome == "portal-automacoes-sdk")
    assert (sdk.versao, sdk.fonte, sdk.pedida) == (VERSAO, "sdk", False)
    assert f"portal-automacoes-sdk=={VERSAO} --hash=sha256:{sdk.sha256}" in preparadas.requirements
    # Ninguém precisa fixar a versão do SDK: o aviso fala só das outras.
    assert not any("portal-automacoes-sdk" in a.mensagem for a in preparadas.achados)


def test_o_sdk_acrescentado_leva_os_extras_do_pyproject(indice, tmp_path: Path) -> None:
    indice.wheel("jsonschema", "4.26.0")
    indice.wheel("pillow", "13.0.0", tag="cp312-cp312-win_amd64")
    extras = dependencias.extras_do_sdk_em('[project]\ndependencies = ["outra[x]>=1", "Portal_Automacoes_SDK[imagens]>=0.16"]\n')
    assert extras == {"imagens"}
    assert dependencias.extras_do_sdk_em("") == dependencias.extras_do_sdk_em("[project") == set()
    preparadas = _preparar(indice, "", tmp_path, extras_do_sdk=extras)
    assert preparadas.ok and {w.nome for w in preparadas.wheels} == {"portal-automacoes-sdk", "jsonschema", "pillow"}


def test_wheel_do_repositorio_vale_e_nao_e_buscada(indice, tmp_path: Path) -> None:
    nome, conteudo = _wheel("alfa", "1.0")
    trazida = tmp_path / "projeto" / "wheels" / nome
    trazida.parent.mkdir(parents=True)
    trazida.write_bytes(conteudo)
    preparadas = _preparar(indice, "alfa==1.0\n", tmp_path, pasta_do_sdk=None,
                           no_repositorio={f"wheels/{nome}": trazida})
    assert preparadas.ok and preparadas.wheels[0].fonte == "repositorio"
    assert indice.pedidos == []


def test_o_pacote_leva_as_wheels_e_o_requirements_com_hash(indice, tmp_path: Path) -> None:
    raiz = tmp_path / "projeto"
    (raiz / "exemplo").mkdir(parents=True)
    (raiz / "automation.yaml").write_text(MANIFESTO, encoding="utf-8")
    (raiz / ".python-version").write_text("3.12.10\n", encoding="utf-8")
    (raiz / "exemplo" / "principal.py").write_text("print('oi')\n", encoding="utf-8")
    (raiz / "requirements.txt").write_text("alfa==1.0\n", encoding="utf-8")
    indice.wheel("alfa", "1.0")
    plano = pacote.planejar(raiz, dependencias_pelo_portal=True)
    assert plano.ok, [p.codigo for p in plano.pendencias]
    assert not pacote.planejar(raiz).ok  # sem o Portal, falta o hash e a wheel
    preparadas = _preparar(indice, "alfa==1.0\n", tmp_path)
    montado = pacote.montar(plano, dependencias.no_pacote(plano, raiz, preparadas), tmp_path / "pacote.zip")
    assert pacote.conferir_wheels(montado.arquivos, preparadas.requirements) == []
    with zipfile.ZipFile(montado.caminho) as zf:
        assert "wheels/alfa-1.0-py3-none-any.whl" in zf.namelist()
        assert zf.read("requirements.txt").decode() == preparadas.requirements
    assert (raiz / "requirements.txt").read_text(encoding="utf-8") == "alfa==1.0\n"  # o projeto não muda


def test_pelo_portal_basta_a_versao_exata_mas_faixa_nao_serve() -> None:
    arquivos = [Arquivo("automation.yaml", 1), Arquivo(".python-version", 8), Arquivo("exemplo/principal.py", 1),
                Arquivo("requirements.txt", 1)]
    textos = {"automation.yaml": MANIFESTO, ".python-version": "3.12.10\n"}
    assert decidir(arquivos, {**textos, "requirements.txt": "alfa==1.0\nbeta[x]==2 ; os_name == 'nt'\n"},
                   dependencias_pelo_portal=True).ok
    plano = decidir(arquivos, {**textos, "requirements.txt": "alfa==1.0\nbeta>=2\n"}, dependencias_pelo_portal=True)
    assert [(p.codigo, p.linha) for p in plano.pendencias] == [("DEPENDENCIA_SEM_VERSAO_EXATA", 2)]


def test_o_indice_so_aceita_https_e_arquivo_com_hash(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        dependencias.Indice("ftp://indice/simple")
    simulado = IndiceSimulado()
    simulado.projetos["alfa"] = [
        {"filename": "alfa-1.0-py3-none-any.whl", "url": "http://inseguro/alfa-1.0-py3-none-any.whl",
         "hashes": {"sha256": "a" * 64}},
        {"filename": "alfa-1.0-py3-none-any.whl", "url": "https://arquivos.exemplo/x.whl", "hashes": {}}]
    assert dependencias.Indice(INDICE, abrir=simulado).arquivos("Alfa") == []
