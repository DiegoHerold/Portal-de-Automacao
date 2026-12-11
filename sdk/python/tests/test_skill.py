"""A skill ``skills/portal-automacao`` não inventa: todo método, código, campo e comando que ela cita existe."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml

import portal_automacoes
from portal_automacoes import Automacao
from portal_automacoes.automacao import Etapa
from portal_automacoes.conformidade.projeto import ler, ler_codigo
from portal_automacoes.conformidade.regras import contrato

RAIZ_REPO = Path(__file__).resolve().parents[3]
SKILL = RAIZ_REPO / "skills" / "portal-automacao"
REGRAS = RAIZ_REPO / "sdk" / "python" / "portal_automacoes" / "conformidade" / "regras.py"
EMPACOTADOR = RAIZ_REPO / "sdk" / "python" / "portal_automacoes" / "pacote.py"
DEPENDENCIAS = RAIZ_REPO / "sdk" / "python" / "portal_automacoes" / "dependencias.py"
CONTRATO = RAIZ_REPO / "contracts" / "manifests" / "automation-manifest.schema.json"


def textos() -> dict[str, str]:
    return {p.relative_to(SKILL).as_posix(): p.read_text(encoding="utf-8") for p in sorted(SKILL.rglob("*.md"))}


def test_a_skill_tem_o_que_o_skill_md_manda_ler() -> None:
    principal = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert principal.startswith("---\nname: portal-automacao\ndescription: ")
    for citado in re.findall(r"`(references/[a-z]+\.md)`", principal):
        assert (SKILL / citado).is_file(), citado


def test_todo_metodo_citado_existe_no_sdk() -> None:
    for nome, texto in textos().items():
        for metodo in set(re.findall(r"\ba\.([a-z_]+)\b", texto)):
            assert hasattr(Automacao, metodo), f"{nome}: a.{metodo} não existe no SDK"
        for metodo in set(re.findall(r"\betapa\.([a-z_]+)\(", texto)):
            assert hasattr(Etapa, metodo), f"{nome}: etapa.{metodo} não existe no SDK"


def test_todo_nome_importado_do_sdk_existe() -> None:
    for nome, texto in textos().items():
        for importados in re.findall(r"from portal_automacoes import ([A-Za-z_, ]+)", texto):
            for importado in (n.strip() for n in importados.split(",")):
                assert importado in portal_automacoes.__all__, f"{nome}: {importado} não é exportado pelo SDK"


def test_todo_comando_citado_existe() -> None:
    from portal_automacoes.trabalhador import main

    citados = {c for texto in textos().values() for c in re.findall(r"portal-automacoes ([a-z]+)", texto)}
    assert {"nova", "validar", "testar"} <= citados
    for comando in citados:
        with pytest.raises(SystemExit) as saida:
            main([comando, "--help"])
        assert saida.value.code == 0, comando


def test_codigos_do_validador_e_da_skill_sao_os_mesmos() -> None:
    do_validador = {codigo for fonte in (REGRAS, EMPACOTADOR, DEPENDENCIAS)
                    for codigo in re.findall(r'Achado\(\s*"([A-Z_]+)"', fonte.read_text(encoding="utf-8"))}
    documentados = set(re.findall(r"^\| `([A-Z_]+)` \|", (SKILL / "references" / "codigos.md").read_text(encoding="utf-8"),
                                  re.MULTILINE))
    assert do_validador == documentados, {"sem documentação": do_validador - documentados,
                                          "documentado e não existe": documentados - do_validador}


def test_todo_campo_do_contrato_esta_no_guia_do_manifesto() -> None:
    guia = (SKILL / "references" / "manifesto.md").read_text(encoding="utf-8")
    campos = json.loads(CONTRATO.read_text(encoding="utf-8"))["properties"]
    faltam = [campo for campo in campos if f"`{campo}`" not in guia]
    assert not faltam, f"campos do contrato fora de references/manifesto.md: {faltam}"


def test_exemplo_do_guia_segue_o_contrato(tmp_path: Path) -> None:
    guia = (SKILL / "references" / "manifesto.md").read_text(encoding="utf-8")
    exemplo = re.search(r"```yaml\n(.*?)```", guia, re.DOTALL)
    assert exemplo, "o guia precisa de um exemplo completo em ```yaml"
    (tmp_path / "automation.yaml").write_text(exemplo.group(1), encoding="utf-8")
    assert yaml.safe_load(exemplo.group(1))["schema_version"] == "1.3"
    projeto = ler(tmp_path)
    assert [a.mensagem for a in contrato(projeto, ler_codigo(projeto))] == []
