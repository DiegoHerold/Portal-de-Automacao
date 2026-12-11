"""Dados das automações (0.13.0; contrato ``contracts/dados/v1``, ADR-071).

O Portal administra onde ficam os dados de cada automação e coordena backup, cópia, transferência e migração; o
conteúdo nunca passa pelo Portal. Na máquina, quem mexe nos dados são as rotinas de ``manutencao`` do
``automation.yaml``, rodadas pelo ``portal-automacoes manutencao`` (veja ``portal_automacoes.manutencao``).

- ``padrao``: as rotinas prontas (``validar``, ``inicializar``, ``backup``, ``restaurar``, ``migrar``) para SQLite e
  arquivos, a partir de ``persistencia.arquivos``. Aponte para elas no manifesto
  (``portal_automacoes.dados.padrao:backup``) ou chame dentro das suas.
- ``sqlite``: backup consistente com o banco em uso, ``integrity_check`` e a marca do conjunto dentro do banco.
- ``backup``: o arquivo ``biason-backup/1`` (zip com ``conjunto.json`` e o SHA-256 de cada arquivo).
- ``conjunto``: as partes do conjunto na pasta de dados.
"""

from .conjunto import (ARQUIVO_DO_CONJUNTO, FORMATO_DO_BACKUP, TABELA, Conjunto, ErroDosDados, Parte,
                       descricao_do_arquivo, identidade_valida)

__all__ = ["ARQUIVO_DO_CONJUNTO", "FORMATO_DO_BACKUP", "TABELA", "Conjunto", "ErroDosDados", "Parte",
           "descricao_do_arquivo", "identidade_valida"]
