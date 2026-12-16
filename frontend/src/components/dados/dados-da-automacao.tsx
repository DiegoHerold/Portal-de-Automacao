"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, ArchiveRestore, CheckCircle2, Database, HardDrive, Monitor, PackageOpen, ShieldCheck } from "lucide-react";

import { CadastroDaOperacao, ImportarBancos, PreparacaoDosDados } from "@/components/dados/preparacao-dos-dados";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import {
  NOMES_DAS_OPERACOES,
  NOMES_DOS_ESTADOS,
  NOMES_DOS_PAPEIS,
  cancelarOperacao,
  caminhoDosDados,
  definirPapel,
  iniciarOperacao,
  salvarBackupAutomatico,
  tamanho,
  type DadosDaAutomacao,
  type MaquinaDosDados,
  type OperacaoDeDados,
  type Papel,
  type PedidoDeOperacao,
} from "@/lib/dados";
import { horario } from "@/lib/fila";
import { cn } from "@/lib/utils";

/*
 * Aba Dados da automação (ADR-071): a máquina principal (dados oficiais), as cópias, as operações (preparar, importar,
 * copiar, transferir a principal, migrar, backup) com os passos, e os backups. O Portal guarda só o registro: dados,
 * dumps e backups ficam nas máquinas. Quem publica versões da automação faz as operações.
 */

const ABERTAS = new Set(["em_andamento", "recuperando"]);
const BLOQUEIOS: Record<string, string> = {
  transferencia: "em transferência", migracao: "em migração", transferido: "dados transferidos", manutencao: "em manutenção",
};

export function DadosDaAutomacaoView({ id }: { id: string }) {
  const req = useApi<DadosDaAutomacao>(caminhoDosDados(id));
  const d = req.data;
  const aberta = (d?.operacoes ?? []).some((o) => ABERTAS.has(o.estado)) || Boolean(d?.preparacao && !d.preparacao.erro);
  // Com operação andando (ou a preparação escolhida esperando a versão), relê a cada 4 s (os passos chegam do Agent).
  useEffect(() => {
    if (!aberta) return;
    const t = window.setInterval(() => void req.refetch(), 4000);
    return () => window.clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aberta]);
  const [pedido, setPedido] = useState<PedidoDeOperacao | null>(null);

  if (req.error && !d) return <ErrorState message={req.error} onRetry={() => void req.refetch()} />;
  if (!d) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-80 rounded-lg" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    );
  }
  const trocar = (novo: DadosDaAutomacao | undefined) => (novo ? req.mutate({ ...novo, pode_mudar: d.pode_mudar }) : void req.refetch());
  const podeMudar = Boolean(d.pode_mudar);

  return (
    <div className="space-y-8" data-testid="dados" data-pode-mudar={podeMudar ? "sim" : "nao"}>
      <div className="space-y-2">
        <h2 className="titulo-condensado text-2xl">Dados</h2>
        <p className="text-base text-muted-foreground">
          Onde ficam os dados que a automação guarda entre execuções. O Portal só registra quem tem os dados oficiais, as
          cópias e os backups: os dados ficam nas máquinas, nunca no Portal.
        </p>
      </div>

      {!d.versao ? (
        <EmptyState icon={PackageOpen} title="Nenhuma versão publicada" description="A persistência vem do automation.yaml. Publique uma versão." />
      ) : !d.declaracao ? (
        <EmptyState icon={ShieldCheck} title="Esta automação não guarda dados entre execuções"
          description={`A v${d.versao.versao} declara persistência "nenhuma" (ou é de um contrato anterior ao 1.3). Nada a cuidar aqui.`} />
      ) : !d.conjunto ? (
        <PreparacaoDosDados id={id} d={d} podeMudar={podeMudar} trocar={trocar} />
      ) : (
        <>
          <Pendencias d={d} />
          {!d.maquinas.some((m) => m.papel === "principal" && (m.validacao === "ok" || m.dados_presentes)) && (
            <PreparacaoDosDados id={id} d={d} podeMudar={podeMudar} trocar={trocar} />
          )}
          <Resumo d={d} />
          <Maquinas id={id} d={d} podeMudar={podeMudar} trocar={trocar} pedir={setPedido} />
          <Operacoes id={id} d={d} podeMudar={podeMudar} trocar={trocar} />
          <Backups id={id} d={d} podeMudar={podeMudar} trocar={trocar} pedir={setPedido} />
        </>
      )}
      {pedido && <NovaOperacao id={id} d={d} inicial={pedido} fechar={() => setPedido(null)} feito={() => void req.refetch()} />}
    </div>
  );
}

function Pendencias({ d }: { d: DadosDaAutomacao }) {
  if (!d.pendencias.length) {
    return (
      <p role="status" className="flex items-center gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-base" data-testid="dados-prontos">
        <CheckCircle2 className="h-5 w-5 shrink-0 text-success" aria-hidden /> Dados prontos: a principal está conectada e validada.
      </p>
    );
  }
  return (
    <div role="status" className="space-y-1 rounded-lg border border-warning/40 bg-warning/10 p-3 text-base" data-testid="dados-pendencias">
      {d.pendencias.map((p) => (
        <p key={p} className="flex items-start gap-2"><AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden /> {p}</p>
      ))}
    </div>
  );
}

function Resumo({ d }: { d: DadosDaAutomacao }) {
  const c = d.conjunto!;
  const principal = d.maquinas.find((m) => m.papel === "principal");
  const compat = { ok: ["success", "compatível"], migrar: ["warning", "precisa migrar"], incompativel: ["destructive", "incompatível"],
    desconhecida: ["neutral", "ainda não lida"] }[c.compatibilidade] as ["success" | "warning" | "destructive" | "neutral", string];
  return (
    <section className="grid gap-4 rounded-xl border border-border bg-card p-5 shadow-sm sm:grid-cols-2 lg:grid-cols-4" data-testid="dados-resumo">
      <Info rotulo="Conjunto" valor={c.chave} detalhe={c.tecnologia ? `${c.tecnologia} · ${rotuloDoTipo(c.tipo)}` : rotuloDoTipo(c.tipo)} />
      <Info rotulo="Principal" valor={principal?.nome ?? (c.tipo === "banco_externo" ? "Banco externo" : "Não definida")}
        detalhe={principal ? (principal.conectada ? "conectada" : "desconectada") : undefined} />
      <Info rotulo="Estrutura" valor={c.estrutura != null ? `v${c.estrutura}` : "—"}
        detalhe={c.estrutura_da_versao != null ? `a versão pede v${c.estrutura_da_versao}` : undefined}
        selo={<Badge tone={compat[0]}>{compat[1]}</Badge>} />
      <Info rotulo="Identidade" valor={c.identidade.slice(0, 8)} detalhe="gravada dentro dos dados" mono />
    </section>
  );
}

function Info({ rotulo, valor, detalhe, selo, mono }: { rotulo: string; valor: string; detalhe?: string; selo?: React.ReactNode; mono?: boolean }) {
  return (
    <div className="space-y-0.5">
      <p className="text-sm text-muted-foreground">{rotulo}</p>
      <p className={cn("flex flex-wrap items-center gap-2 text-lg font-semibold text-titulo", mono && "font-mono")}>{valor} {selo}</p>
      {detalhe && <p className="text-sm text-muted-foreground">{detalhe}</p>}
    </div>
  );
}

function rotuloDoTipo(tipo: string): string {
  return ({ arquivos: "arquivos", banco_local: "banco na máquina", banco_compartilhado: "banco compartilhado", banco_externo: "banco externo" } as Record<string, string>)[tipo] ?? tipo;
}

// ---- Máquinas ----

function Maquinas({ id, d, podeMudar, trocar, pedir }: {
  id: string; d: DadosDaAutomacao; podeMudar: boolean; trocar: (n: DadosDaAutomacao | undefined) => void; pedir: (p: PedidoDeOperacao) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const temPrincipal = d.maquinas.some((m) => m.papel === "principal");
  const ocupada = d.operacoes.some((o) => ABERTAS.has(o.estado));
  // Com uma operação andando, só Validar (o Portal recusa as outras até ela terminar).
  const possiveis = new Set((d.conjunto?.operacoes_possiveis ?? []).filter((t) => !ocupada || t === "validar"));

  async function papel(m: MaquinaDosDados, novo: Papel) {
    try {
      trocar(await definirPapel(token, id, m.id, novo));
      toast({ title: `${m.nome}: ${NOMES_DOS_PAPEIS[novo]}`, kind: "success" });
    } catch (e) {
      toast({ title: "Não foi possível mudar", description: e instanceof Error ? e.message : undefined, kind: "error" });
    }
  }

  return (
    <section className="space-y-3">
      <h3 className="titulo-condensado text-xl">Máquinas</h3>
      {d.maquinas.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-6 py-8 text-center text-muted-foreground">
          Nenhuma máquina recebeu esta automação ainda.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
          {d.maquinas.map((m) => (
            <li key={m.id} className="space-y-2 px-5 py-4" data-maquina={m.nome}>
              <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                <p className="flex min-w-[10rem] items-center gap-2">
                  <Monitor className="h-4 w-4 text-muted-foreground" aria-hidden />
                  <span className="text-lg font-semibold text-titulo">{m.nome}</span>
                </p>
                <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                  <Badge tone={m.papel === "principal" ? "primary" : "neutral"} data-testid="papel">{NOMES_DOS_PAPEIS[m.papel]}</Badge>
                  {!m.conectada && <Badge tone="warning">desconectada</Badge>}
                  {m.bloqueio && <Badge tone="warning">{BLOQUEIOS[m.bloqueio] ?? m.bloqueio}</Badge>}
                  {m.validacao === "ok" && <Badge tone="success">validada {m.validado_em ? horario(m.validado_em) : ""}</Badge>}
                  {m.validacao && m.validacao !== "ok" && <Badge tone="destructive">{m.validacao_codigo ?? "validação falhou"}</Badge>}
                  {m.dados_presentes === false && <Badge tone="neutral">sem dados</Badge>}
                  {m.estrutura != null && <span className="text-sm text-muted-foreground">estrutura v{m.estrutura}</span>}
                </div>
                {podeMudar && (
                  <div className="flex flex-wrap gap-2">
                    {!ocupada && !temPrincipal && m.papel !== "principal" && d.conjunto?.tipo !== "banco_externo" && (
                      <Button size="sm" onClick={() => void papel(m, "principal")}>Tornar principal</Button>
                    )}
                    {!ocupada && m.opcoes.filter((o) => o !== m.papel && o !== "principal").map((o) => (
                      <Button key={o} size="sm" variant="outline" onClick={() => void papel(m, o)}>{NOMES_DOS_PAPEIS[o]}</Button>
                    ))}
                    {m.papel === "principal" && possiveis.has("importar") && (
                      <Button size="sm" onClick={() => pedir({ tipo: "importar", maquina_id: m.id })} data-testid="importar-dados">Importar dados</Button>
                    )}
                    {m.papel === "principal" && possiveis.has("inicializar") && (
                      <Button size="sm" variant="outline" onClick={() => pedir({ tipo: "inicializar", maquina_id: m.id })}>Preparar os dados</Button>
                    )}
                    {possiveis.has("validar") && m.papel !== "usa_principal" && (
                      <Button size="sm" variant="outline" onClick={() => pedir({ tipo: "validar", maquina_id: m.id })}>Validar</Button>
                    )}
                    {m.papel === "principal" && possiveis.has("migrar") && d.conjunto?.compatibilidade === "migrar" && (
                      <Button size="sm" onClick={() => pedir({ tipo: "migrar", maquina_id: m.id })}>Migrar a estrutura</Button>
                    )}
                    {m.papel === "principal" && possiveis.has("backup") && (
                      <Button size="sm" variant="outline" onClick={() => pedir({ tipo: "backup", maquina_id: m.id })}>Backup</Button>
                    )}
                    {m.papel !== "principal" && m.papel !== "usa_principal" && temPrincipal && possiveis.has("copiar") && (
                      <Button size="sm" variant="outline" onClick={() => pedir({ tipo: "copiar", destino_id: m.id })}>Receber cópia</Button>
                    )}
                    {m.papel !== "principal" && m.papel !== "usa_principal" && temPrincipal && possiveis.has("transferir_principal") && (
                      <Button size="sm" variant="outline" onClick={() => pedir({ tipo: "transferir_principal", destino_id: m.id })}>Transferir a principal para cá</Button>
                    )}
                  </div>
                )}
              </div>
              {m.validacao && m.validacao !== "ok" && m.validacao_detalhe && (
                <p className="text-sm text-destructive">{m.validacao_detalhe}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// ---- Operações ----

function Operacoes({ id, d, podeMudar, trocar }: {
  id: string; d: DadosDaAutomacao; podeMudar: boolean; trocar: (n: DadosDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  if (!d.operacoes.length) return null;
  const nomes = Object.fromEntries(d.maquinas.map((m) => [m.id, m.nome]));

  async function cancelar(o: OperacaoDeDados) {
    try {
      trocar(await cancelarOperacao(token, id, o.id));
      toast({ title: "Desfazendo a operação", description: "A origem é desbloqueada e os temporários apagados.", kind: "success" });
    } catch (e) {
      toast({ title: "Não foi possível cancelar", description: e instanceof Error ? e.message : undefined, kind: "error" });
    }
  }

  return (
    <section className="space-y-3">
      <h3 className="titulo-condensado text-xl">Operações</h3>
      <ul className="space-y-3" data-testid="operacoes">
        {d.operacoes.slice(0, 10).map((o) => (
          <li key={o.id} className="rounded-xl border border-border bg-card p-4 shadow-sm" data-operacao={o.tipo} data-estado={o.estado}>
            <div className="flex flex-wrap items-center gap-3">
              <span className="font-semibold text-titulo">{NOMES_DAS_OPERACOES[o.tipo] ?? o.tipo}</span>
              <Badge tone={o.estado === "concluida" ? "success" : o.estado === "falhou" ? "destructive" : ABERTAS.has(o.estado) ? "info" : "neutral"}>
                {NOMES_DOS_ESTADOS[o.estado] ?? o.estado}
              </Badge>
              {o.automatica && <Badge tone="neutral">automática</Badge>}
              <span className="text-sm text-muted-foreground">
                {[o.origem && nomes[o.origem], o.destino && `→ ${nomes[o.destino] ?? o.destino}`].filter(Boolean).join(" ")} · {horario(o.criada_em)}
              </span>
              {podeMudar && o.estado === "em_andamento" && (
                <Button size="sm" variant="ghost" className="ml-auto" onClick={() => void cancelar(o)}>Cancelar</Button>
              )}
            </div>
            {o.erro && <p className="mt-2 text-sm text-destructive">{o.erro}</p>}
            <ol className="mt-3 space-y-1 text-sm">
              {o.passos.map((p) => (
                <li key={p.chave} className="flex flex-wrap items-center gap-2">
                  <span className={cn("h-2 w-2 shrink-0 rounded-full",
                    p.estado === "concluido" ? "bg-success" : p.estado === "falhou" || p.estado === "recusado" ? "bg-destructive"
                      : p.estado === "pulado" ? "bg-muted-foreground/40" : p.estado === "pendente" ? "bg-border" : "animate-pulse bg-info")} />
                  <span className={cn(p.recuperacao && "italic")}>{p.titulo}</span>
                  {p.detalhe && <span className="text-muted-foreground">· {p.detalhe}</span>}
                </li>
              ))}
            </ol>
            <div className="mt-3"><CadastroDaOperacao id={id} operacao={o} /></div>
          </li>
        ))}
      </ul>
    </section>
  );
}

// ---- Backups ----

function Backups({ id, d, podeMudar, trocar, pedir }: {
  id: string; d: DadosDaAutomacao; podeMudar: boolean; trocar: (n: DadosDaAutomacao | undefined) => void; pedir: (p: PedidoDeOperacao) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const atual = d.conjunto?.politica_de_backup ?? { ativo: false, intervalo_horas: 24, retencao_dias: 30, testar: true };
  const [politica, setPolitica] = useState(atual);
  useEffect(() => setPolitica(atual), [JSON.stringify(atual)]); // eslint-disable-line react-hooks/exhaustive-deps
  const possiveis = new Set(d.conjunto?.operacoes_possiveis ?? []);

  async function salvar() {
    try {
      trocar(await salvarBackupAutomatico(token, id, politica));
      toast({ title: politica.ativo ? "Backup automático ligado" : "Backup automático desligado", kind: "success" });
    } catch (e) {
      toast({ title: "Não foi possível salvar", description: e instanceof Error ? e.message : undefined, kind: "error" });
    }
  }

  return (
    <section className="space-y-3">
      <div>
        <h3 className="titulo-condensado text-xl">Backups</h3>
        <p className="text-sm text-muted-foreground">Ficam na pasta da máquina (ou no local indicado). O Portal guarda só o registro: tamanho, hash e o teste de restauração.</p>
      </div>
      {possiveis.has("backup") && (
        <div className="flex flex-wrap items-end gap-4 rounded-xl border border-border bg-card p-4 shadow-sm" data-testid="backup-automatico">
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={politica.ativo} disabled={!podeMudar} onChange={(e) => setPolitica({ ...politica, ativo: e.target.checked })} />
            Backup automático
          </label>
          <label className="space-y-1 text-sm">
            <span className="text-muted-foreground">A cada (horas)</span>
            <Input type="number" min={1} max={720} className="w-24" disabled={!podeMudar} value={politica.intervalo_horas}
              onChange={(e) => setPolitica({ ...politica, intervalo_horas: Number(e.target.value) })} />
          </label>
          <label className="space-y-1 text-sm">
            <span className="text-muted-foreground">Guardar (dias)</span>
            <Input type="number" min={1} max={3650} className="w-24" disabled={!podeMudar} value={politica.retencao_dias}
              onChange={(e) => setPolitica({ ...politica, retencao_dias: Number(e.target.value) })} />
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={politica.testar} disabled={!podeMudar} onChange={(e) => setPolitica({ ...politica, testar: e.target.checked })} />
            Testar a restauração
          </label>
          {podeMudar && <Button size="sm" onClick={() => void salvar()} disabled={JSON.stringify(politica) === JSON.stringify(atual)}>Salvar</Button>}
        </div>
      )}
      {d.backups.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-6 py-6 text-center text-muted-foreground">Nenhum backup ainda.</p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm" data-testid="backups">
          {d.backups.slice(0, 20).map((b) => (
            <li key={b.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3">
              <HardDrive className="h-4 w-4 text-muted-foreground" aria-hidden />
              <span className="font-medium">{horario(b.criado_em)}</span>
              <span className="text-sm text-muted-foreground">{b.maquina_nome} · {tamanho(b.tamanho)}{b.estrutura != null ? ` · estrutura v${b.estrutura}` : ""}</span>
              {b.tipo !== "manual" && <Badge tone="neutral">{b.tipo}</Badge>}
              {b.validacao === "ok" ? <Badge tone="success">restauração testada</Badge>
                : b.validacao ? <Badge tone="destructive">teste falhou</Badge> : null}
              {podeMudar && (
                <span className="ml-auto flex gap-2">
                  {possiveis.has("testar_backup") && (
                    <Button size="sm" variant="ghost" onClick={() => pedir({ tipo: "testar_backup", backup_id: b.id })}>Testar</Button>
                  )}
                  {possiveis.has("restaurar") && (
                    <Button size="sm" variant="outline" onClick={() => pedir({ tipo: "restaurar", backup_id: b.id, maquina_id: b.maquina ?? undefined })}>
                      <ArchiveRestore className="h-4 w-4" /> Restaurar
                    </Button>
                  )}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// ---- Confirmar uma operação ----

const EXPLICACOES: Record<string, string> = {
  inicializar: "Prepara os dados na máquina: cria o banco vazio, ou adota o banco que já está lá (grava a identidade dentro dele). Não apaga nada.",
  importar: "Importa os bancos (escolhidos aqui, ou um dump que está na máquina). Antes, faz um backup de proteção do que houver. Banco com dados só é substituído se você marcar. Restaurado, as empresas do empresas.db entram também no cadastro do Portal.",
  copiar: "Copia os dados da principal para esta máquina, direto de um Agent ao outro (criptografado, com hash). A cópia ganha identidade própria e não volta para a principal.",
  transferir_principal: "Leva os dados oficiais para esta máquina: bloqueia a principal, faz backup, transfere, valida e só então troca a principal. A origem fica intacta (não é apagada).",
  restaurar: "Restaura o backup na máquina dele. Antes, faz um backup de proteção dos dados atuais.",
  testar_backup: "Restaura o backup numa pasta temporária e valida, sem tocar nos dados.",
  migrar: "Atualiza a estrutura dos dados para a da versão nova. Antes, faz um backup de proteção.",
  backup: "Faz um backup agora, na pasta de backups da máquina.",
  validar: "Lê a identidade e a estrutura dentro dos dados e confere a integridade.",
};

function NovaOperacao({ id, d, inicial, fechar, feito }: {
  id: string; d: DadosDaAutomacao; inicial: PedidoDeOperacao; fechar: () => void; feito: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [pedido, setPedido] = useState<PedidoDeOperacao>(inicial);
  const [modo, setModo] = useState<"vazio" | "dump">("vazio");
  // Importar: os bancos escolhidos aqui sobem cifrados (ADR-075), ou o caminho de um dump que já está na máquina.
  const [deOnde, setDeOnde] = useState<"arquivos" | "caminho">("arquivos");
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);
  const nomes = Object.fromEntries(d.maquinas.map((m) => [m.id, m.nome]));
  const alvo = pedido.destino_id ?? pedido.maquina_id;
  const tipo = pedido.tipo === "inicializar" && modo === "dump" ? "importar" : pedido.tipo;

  async function enviar(envio_id?: string) {
    setEnviando(true);
    setErro(null);
    try {
      // Importar é pôr estes bancos no lugar: substitui por padrão (com o backup de proteção antes).
      const base = tipo === "importar" ? { ...pedido, tipo, substituir: pedido.substituir ?? true } : { ...pedido, tipo };
      const corpo = tipo === "importar" && envio_id ? { ...base, caminho: undefined, envio_id } : base;
      await iniciarOperacao(token, id, corpo);
      toast({ title: `${NOMES_DAS_OPERACOES[tipo]}: começou`, description: "Acompanhe os passos em Operações.", kind: "success" });
      feito();
      fechar();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível começar.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`${NOMES_DAS_OPERACOES[tipo] ?? tipo}${alvo ? ` · ${nomes[alvo] ?? ""}` : ""}`}
      footer={(
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={fechar}>Voltar</Button>
          {!(tipo === "importar" && deOnde === "arquivos") && (
            <Button onClick={() => void enviar()} disabled={enviando || (tipo === "importar" && !pedido.caminho)} data-testid="confirmar-operacao">
              {enviando ? "Começando…" : "Começar"}
            </Button>
          )}
        </div>
      )}>
      <div className="space-y-4">
        {pedido.tipo === "inicializar" && d.declaracao?.rotinas.includes("restaurar") && (
          <fieldset className="space-y-2">
            <label className="flex items-center gap-2"><input type="radio" checked={modo === "vazio"} onChange={() => setModo("vazio")} />
              Banco vazio, ou usar o que já está na máquina</label>
            <label className="flex items-center gap-2"><input type="radio" checked={modo === "dump"} onChange={() => setModo("dump")} />
              Importar os bancos (dump)</label>
          </fieldset>
        )}
        <p className="text-muted-foreground">{EXPLICACOES[tipo]}</p>
        {tipo === "importar" && (
          <>
            {deOnde === "arquivos" && d.declaracao ? (
              <ImportarBancos id={id} arquivos={d.declaracao.arquivos} tecnologia={d.declaracao.tecnologia} desabilitado={enviando}
                rotulo="Enviar e importar" onEnviado={(e) => enviar(e.id)} />
            ) : (
              <label className="block space-y-1 text-sm">
                <span className="text-muted-foreground">Caminho na máquina (C:\… ou \\servidor\pasta\…)</span>
                <Input value={pedido.caminho ?? ""} spellCheck={false} onChange={(e) => setPedido({ ...pedido, caminho: e.target.value })} />
              </label>
            )}
            <button type="button" className="text-sm font-medium text-primary underline" data-testid="importar-de-onde"
              onClick={() => setDeOnde(deOnde === "arquivos" ? "caminho" : "arquivos")}>
              {deOnde === "arquivos" ? "O dump já está na máquina? Informar o caminho" : "Escolher os arquivos aqui"}
            </button>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={pedido.substituir ?? true} onChange={(e) => setPedido({ ...pedido, substituir: e.target.checked })} />
              Substituir se a máquina já tiver dados (o que houver vai para um backup de proteção)
            </label>
          </>
        )}
        {erro && <p role="alert" className="text-sm text-destructive" data-testid="erro-da-operacao">{erro}</p>}
        {d.conjunto && <p className="flex items-center gap-2 text-sm text-muted-foreground"><Database className="h-4 w-4" aria-hidden /> {d.conjunto.chave} · {d.conjunto.tecnologia ?? rotuloDoTipo(d.conjunto.tipo)}</p>}
      </div>
    </Modal>
  );
}
