"use client";

import { useEffect, useState } from "react";
import { CheckCircle2, Database, HardDrive, Loader2, Server, XCircle } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Select } from "@/components/ui/input";
import { useAuth } from "@/hooks/use-auth";
import {
  NOMES_DAS_OPERACOES,
  NOMES_DOS_ESTADOS,
  definirPreparacao,
  formatoDoDump,
  removerPreparacao,
  tamanho,
  type DadosDaAutomacao,
  type PreparacaoDosDados as Preparacao,
} from "@/lib/dados";
import { cn, formatDateTime } from "@/lib/utils";

/*
 * Preparação inicial dos dados (ADR-073, 12/12/2026): no passo "Dados" do assistente de publicação e na aba Dados.
 * A pessoa escolhe a máquina que fica com os dados e como prepará-los antes de a versão chegar lá; quando ela fica
 * instalada, o Portal inicia a operação de sempre (o Agent confere e restaura; o Portal só coordena) e esta tela mostra
 * os passos reais. Dump ou backup nunca passam pelo Portal: o arquivo já está na máquina (ou numa pasta de rede que a
 * conta que executa alcança). Com os dados já preparados (atualização), não há o que escolher: nada é restaurado.
 */

const TIPOS: { valor: Preparacao["tipo"]; titulo: string; texto: string }[] = [
  { valor: "inicializar", titulo: "Banco novo, ou adotar o que já está na máquina",
    texto: "Cria o banco vazio; se a pasta de dados já tem os bancos, adota (grava a identidade dentro deles). Não apaga nada." },
  { valor: "importar", titulo: "Importar um dump",
    texto: "Um arquivo que já está na máquina (ou numa pasta de rede que a conta que executa alcança). O Agent confere e restaura." },
  { valor: "restaurar", titulo: "Restaurar um backup",
    texto: "Um backup que o Portal Biason já registrou para esta automação." },
];
const DA_PREPARACAO = new Set(["inicializar", "importar", "restaurar"]);

export function PreparacaoDosDados({ id, d, podeMudar, trocar }: {
  id: string; d: DadosDaAutomacao; podeMudar: boolean; trocar: (novo: DadosDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const principal = d.maquinas.find((m) => m.papel === "principal") ?? null;
  const prontos = Boolean(principal && (principal.validacao === "ok" || principal.dados_presentes));
  const [editando, setEditando] = useState(false);
  const [maquina, setMaquina] = useState(d.preparacao?.maquina_id ?? principal?.id ?? "");
  const [tipo, setTipo] = useState<Preparacao["tipo"]>(d.preparacao?.tipo ?? "inicializar");
  const [caminho, setCaminho] = useState(d.preparacao?.caminho ?? "");
  const [backup, setBackup] = useState(d.preparacao?.backup_id ?? "");
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  useEffect(() => { if (!maquina && principal) setMaquina(principal.id); }, [principal, maquina]);

  if (!d.declaracao) return null;
  const operacao = d.operacoes.find((o) => DA_PREPARACAO.has(o.tipo));
  const tecnologia = d.declaracao.tecnologia;

  if (d.declaracao.tipo === "banco_externo") {
    return (
      <Cartao icone={Server} titulo="Banco externo">
        <p className="text-base">
          Os dados ficam no servidor do banco ({tecnologia ?? "tecnologia declarada"}). As máquinas usam a conexão das variáveis e do
          segredo da etapa ENV e segredos; não há banco a preparar nas máquinas.
        </p>
      </Cartao>
    );
  }

  async function salvar() {
    setSalvando(true);
    setErro(null);
    try {
      trocar(await definirPreparacao(token, id, { maquina_id: maquina, tipo,
        ...(tipo === "importar" ? { caminho: caminho.trim() } : {}), ...(tipo === "restaurar" ? { backup_id: backup } : {}) }));
      setEditando(false);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
    } finally {
      setSalvando(false);
    }
  }

  async function desfazer() {
    setSalvando(true);
    try {
      trocar(await removerPreparacao(token, id));
    } finally {
      setSalvando(false);
    }
  }

  const escolhida = d.preparacao;
  const formulario = podeMudar && !prontos && (editando || !escolhida) && !(operacao && operacao.estado === "em_andamento");
  return (
    <Cartao icone={Database} titulo="Banco de dados da automação" testid="preparacao">
      <p className="text-sm text-muted-foreground">
        {d.declaracao.tipo === "banco_local" ? "Banco local" : d.declaracao.tipo} {tecnologia ? `(${tecnologia})` : ""}
        {d.declaracao.arquivos.length ? `: ${d.declaracao.arquivos.join(", ")}` : ""}. Os arquivos ficam na pasta de dados da automação na
        máquina principal; o Portal guarda só o registro.
      </p>

      {prontos && principal ? (
        <p className="flex items-start gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-base" data-testid="dados-prontos">
          <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden />
          Os dados já estão na principal ({principal.nome}). Numa versão nova eles continuam lá: nada é restaurado sozinho.
        </p>
      ) : escolhida && !editando ? (
        <div className="space-y-2 rounded-lg border border-border p-4" data-testid="preparacao-escolhida">
          <p className="text-base">
            <b>{TIPOS.find((t) => t.valor === escolhida.tipo)?.titulo}</b> em <b>{escolhida.maquina_nome}</b>.
          </p>
          {escolhida.caminho && <Dump caminho={escolhida.caminho} tecnologia={tecnologia} />}
          {escolhida.erro ? (
            <p role="alert" className="text-sm text-destructive" data-testid="erro-da-preparacao">{escolhida.erro}</p>
          ) : (
            <p className="flex items-center gap-2 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden /> Começa sozinha quando a versão estiver instalada nessa máquina.
            </p>
          )}
          {podeMudar && (
            <div className="flex gap-2 pt-1">
              <Button size="sm" variant="outline" onClick={() => setEditando(true)} disabled={salvando}>Trocar</Button>
              <Button size="sm" variant="ghost" onClick={() => void desfazer()} disabled={salvando}>Desfazer a escolha</Button>
            </div>
          )}
        </div>
      ) : null}

      {formulario && (
        <div className="space-y-4">
          <Field>
            <Label htmlFor="prep-maquina">Máquina que fica com os dados</Label>
            <Select id="prep-maquina" value={maquina} onChange={(e) => setMaquina(e.target.value)} disabled={Boolean(principal)}
              data-testid="prep-maquina">
              <option value="">Escolha a máquina</option>
              {(d.candidatas ?? []).map((m) => (
                <option key={m.id} value={m.id}>{m.nome}{m.conectada ? "" : " (desconectada)"}</option>
              ))}
            </Select>
            {principal && <p className="text-sm text-muted-foreground">A principal já é {principal.nome}; para trocar, use a aba Dados.</p>}
          </Field>
          <fieldset className="space-y-2">
            <legend className="mb-1 text-sm font-medium text-titulo">Como preparar</legend>
            {TIPOS.filter((t) => t.valor !== "restaurar" || d.backups.length > 0).map((t) => (
              <label key={t.valor} className={cn("flex cursor-pointer gap-3 rounded-lg border p-3",
                tipo === t.valor ? "border-primary bg-primary/5" : "border-border")}>
                <input type="radio" name="prep-tipo" className="mt-1 h-4 w-4" checked={tipo === t.valor} onChange={() => setTipo(t.valor)}
                  data-testid={`prep-${t.valor}`} />
                <span className="space-y-0.5">
                  <span className="block text-base font-medium">{t.titulo}</span>
                  <span className="block text-sm text-muted-foreground">{t.texto}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {tipo === "importar" && (
            <Field>
              <Label htmlFor="prep-caminho">Caminho do dump na máquina</Label>
              <Input id="prep-caminho" value={caminho} onChange={(e) => setCaminho(e.target.value)} spellCheck={false}
                placeholder="C:\Dumps\folha.db  ou  \\servidor\backups\folha.zip" data-testid="prep-caminho" />
              {caminho.trim() && <Dump caminho={caminho.trim()} tecnologia={tecnologia} />}
            </Field>
          )}
          {tipo === "restaurar" && (
            <Field>
              <Label htmlFor="prep-backup">Backup</Label>
              <Select id="prep-backup" value={backup} onChange={(e) => setBackup(e.target.value)}>
                <option value="">Escolha o backup</option>
                {d.backups.map((b) => (
                  <option key={b.id} value={b.id}>{formatDateTime(b.criado_em)} · {b.maquina_nome ?? "?"} · {tamanho(b.tamanho)}</option>
                ))}
              </Select>
            </Field>
          )}
          <div className="flex flex-wrap justify-end gap-2">
            {editando && <Button variant="ghost" onClick={() => setEditando(false)}>Cancelar</Button>}
            <Button onClick={() => void salvar()} data-testid="prep-salvar"
              disabled={salvando || !maquina || (tipo === "importar" && !caminho.trim()) || (tipo === "restaurar" && !backup)}>
              {salvando ? "Salvando…" : "Salvar a escolha"}
            </Button>
          </div>
        </div>
      )}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}

      {operacao && <Andamento operacao={operacao} />}
      {!prontos && (d.declaracao.capacidades?.replicacao || d.maquinas.length > 1) && (
        <p className="text-sm text-muted-foreground">
          Outras máquinas podem usar o banco da principal pela rede ou ter uma cópia: escolha na aba Dados depois que a versão chegar a elas.
        </p>
      )}
    </Cartao>
  );
}

function Dump({ caminho, tecnologia }: { caminho: string; tecnologia: string | null }) {
  const { formato, compativel } = formatoDoDump(caminho, tecnologia);
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="dump">
      <HardDrive className="h-4 w-4 text-muted-foreground" aria-hidden />
      <span className="font-mono">{caminho}</span>
      <Badge tone="neutral">{formato}</Badge>
      {compativel === true && <Badge tone="success">combina com {tecnologia}</Badge>}
      {compativel === false && <Badge tone="warning">não parece {tecnologia}</Badge>}
      <span className="text-muted-foreground">O tamanho e a integridade o Agent confere na máquina, antes de restaurar.</span>
    </p>
  );
}

function Andamento({ operacao }: { operacao: DadosDaAutomacao["operacoes"][number] }) {
  return (
    <div className="space-y-2 rounded-lg border border-border p-4" data-testid="andamento-da-preparacao" data-estado={operacao.estado}>
      <p className="text-sm font-medium">
        {NOMES_DAS_OPERACOES[operacao.tipo] ?? operacao.tipo}{operacao.automatica ? " (pela escolha)" : ""}:{" "}
        {NOMES_DOS_ESTADOS[operacao.estado] ?? operacao.estado}
      </p>
      <ol className="space-y-1">
        {operacao.passos.filter((p) => !p.recuperacao || p.estado !== "pendente").map((p) => (
          <li key={p.chave} className="flex items-center gap-2 text-sm">
            {p.estado === "concluido" ? <CheckCircle2 className="h-4 w-4 text-success" aria-hidden />
              : p.estado === "falhou" || p.estado === "recusado" ? <XCircle className="h-4 w-4 text-destructive" aria-hidden />
              : p.estado === "pendente" || p.estado === "pulado" ? <span className="h-4 w-4 rounded-full border border-border" aria-hidden />
              : <Loader2 className="h-4 w-4 animate-spin text-primary" aria-hidden />}
            <span>{p.titulo}</span>
            {p.detalhe && <span className="text-muted-foreground">· {p.detalhe}</span>}
          </li>
        ))}
      </ol>
      {operacao.erro && <p role="alert" className="text-sm text-destructive">{operacao.erro}</p>}
    </div>
  );
}

function Cartao({ icone: Icone, titulo, testid, children }: {
  icone: typeof Database; titulo: string; testid?: string; children: React.ReactNode;
}) {
  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid={testid}>
      <h3 className="flex items-center gap-2 titulo-condensado text-xl">
        <Icone className="h-5 w-5 text-muted-foreground" aria-hidden /> {titulo}
      </h3>
      {children}
    </section>
  );
}
