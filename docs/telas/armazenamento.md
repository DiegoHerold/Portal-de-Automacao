# Artefatos

Os arquivos que as automações geraram (planilhas, PDFs, textos, imagens), para achar, ver e baixar. A tela só
consulta: não envia, não apaga e não move arquivos. Até 17/12/2026 a aba se chamava Armazenamento (ADR-082).

A aba fica fora do menu por padrão, salvo na visão simples (sem Detalhes técnicos), em que é uma das sete abas.

## O que aparece

### Arquivos (todos)

- **Busca** pelo nome do arquivo ou pelo item, e **Filtros** (escondidos atrás do botão):
  automação, período (hoje, 7, 30, 90 dias ou qualquer data) e tipo (planilha, PDF, texto, imagem).
- Uma linha por arquivo, do mais novo para o mais antigo: nome, tipo, tamanho, automação, item, competência,
  data e hora, com **Ver** (abre no navegador o que ele mostra: PDF, imagem, texto) e **Baixar**.
- **Carregar mais** de 50 em 50.
- Só arquivos disponíveis de automações em que a pessoa tem "ver telas e logs"; ficam fora os prints dos passos.
  Nada de caminho, objeto armazenado, hash ou id interno.

### Armazenamento (técnico)

Só com **Detalhes técnicos**: a lista antiga de artefatos, com status, ID da execução, filtros por status,
detalhes (resumo, metadados com chaves sensíveis como `[REDACTED]`, técnico: ID, SHA-256, objeto armazenado,
sessão de upload) e download.

## O que dá para fazer

- **Ver** e **Baixar** um arquivo. O download confere de novo a automação no servidor.
- No técnico: localizar por nome, execução e status, ver detalhes e baixar (só **Disponível**; com S3, redireciona
  para um link temporário; indisponível responde 409, sumido 404).

## Quem pode

- A funcionalidade **armazenamento** (rótulo "Artefatos") só tem o nível **ver**. Ela dá `armazenamento.ver`,
  `artifact.read` e `artifact.download`.
- Arquivos: só das automações com "ver telas e logs" (concessão ou papel). Admin vê tudo.
- Técnico: `artifact.read` e Detalhes técnicos; sem Detalhes técnicos, `GET /artifacts` vem sem ids internos,
  hash, metadados e motivo de falha.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/storage/page.tsx`, `frontend/src/components/artefatos/pagina-de-artefatos.tsx`,
  `frontend/src/components/artefatos/artefatos-view.tsx` (lista e "Arquivos recentes" do Painel),
  `frontend/src/lib/artefatos.ts`, `frontend/src/components/storage/storage-manager.tsx` (técnico)
- API:
  - `GET /artefatos?busca=&automacao=&dias=&tipo=&antes=&limite=` — `{arquivos: [{id, nome, tipo, bytes, quando,
    automation_id, automacao, execucao_id, item, item_nome, competencia}], cursor, automacoes}`.
  - `GET /automations/{id}/arquivos/{arquivo}/baixar` — ver e baixar.
  - `GET /artifacts?limit=50&offset=&search=&execution_id=&status=` e `GET /artifacts/{id}/download` — técnico.
- Regras no backend: `backend/modules/storage/api/artefatos.py` (lista nova), `backend/modules/storage/api/routes.py`
  (técnico, corte dos campos internos), `backend/modules/storage/application/use_cases/artifacts.py`.
