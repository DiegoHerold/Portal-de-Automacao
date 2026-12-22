"use client";

import { useEffect, useMemo, useState } from "react";
import { BellRing, MailX, RotateCcw } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { ENVIO, type Abrangencia, type Escolha, type EventoNaTela, type PreferenciaDeAvisos } from "@/lib/notificacoes";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";

type Escolhas = Record<string, Escolha>;

function iniciais(pref: PreferenciaDeAvisos): Escolhas {
  return Object.fromEntries(pref.grupos.flatMap((g) => g.eventos.map((e) => [e.evento, { ...e.escolha, automacoes: [...e.escolha.automacoes] }])));
}

/**
 * Configurações › Notificações (ADR-095): para cada aviso, de quem receber (abrangência) e por onde (sininho e/ou
 * e-mail). Só aparecem os avisos que o perfil da pessoa permite. Ter acesso a uma automação não liga aviso dela.
 */
export function NotificacoesPreferencias() {
  const { token } = useAuth();
  const { toast } = useToast();
  const pref = useApi<PreferenciaDeAvisos>("/notificacoes/preferencias");
  const [escolhas, setEscolhas] = useState<Escolhas>({});
  const [destino, setDestino] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const valida = Array.isArray(pref.data?.grupos);

  useEffect(() => {
    if (!pref.data || !Array.isArray(pref.data.grupos)) return;
    setEscolhas(iniciais(pref.data));
    setDestino(pref.data.email_destino ?? "");
  }, [pref.data]);

  const mudou = useMemo(() => {
    if (!pref.data || !valida) return false;
    return JSON.stringify(escolhas) !== JSON.stringify(iniciais(pref.data)) || destino.trim() !== (pref.data.email_destino ?? "");
  }, [escolhas, destino, pref.data, valida]);

  if (!pref.data || !valida) {
    if (pref.error || pref.data) {
      return <p className="text-destructive">Não foi possível carregar as notificações{pref.error ? `: ${pref.error}` : "."}</p>;
    }
    return <div className="skeleton h-48 rounded-xl" />;
  }
  const dados = pref.data;
  const mudar = (evento: string, parte: Partial<Escolha>) => setEscolhas((atual) => ({ ...atual, [evento]: { ...atual[evento], ...parte } }));

  async function enviar(caminho: string, metodo: "PUT" | "POST", corpo?: unknown) {
    setSalvando(true);
    setErro(null);
    try {
      await apiRequest(caminho, { method: metodo, token, body: corpo === undefined ? undefined : JSON.stringify(corpo) });
      await pref.refetch();
      toast({ title: metodo === "PUT" ? "Notificações salvas" : "Configurações padrão restauradas", kind: "success" });
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <section id="notificacoes" className="scroll-mt-20 space-y-5">
      <div>
        <h2 className="titulo-condensado text-2xl">Notificações</h2>
        <p className="text-muted-foreground">Escolha de quais acontecimentos quer ser avisado e por onde. Ter acesso a uma automação não liga os avisos dela.</p>
      </div>

      <div className="flex flex-wrap items-start gap-4 rounded-xl border border-border bg-card p-4 shadow-sm" data-testid="email-dos-avisos">
        {dados.envio_por_email === "ligado" ? <BellRing className="mt-1 h-5 w-5 shrink-0 text-primary" /> : <MailX className="mt-1 h-5 w-5 shrink-0 text-muted-foreground" />}
        <div className="min-w-0 flex-1 space-y-2">
          <p className="text-sm">{ENVIO[dados.envio_por_email]}</p>
          <label className="block max-w-md text-sm">
            <span className="font-medium text-titulo">E-mail para os avisos</span>
            <Input type="email" className="mt-1" value={destino} onChange={(e) => setDestino(e.target.value)}
              placeholder={dados.email_da_conta ?? "seu@email"} aria-label="E-mail para os avisos" />
            <span className="mt-1 block text-xs text-muted-foreground">
              Vazio: usa o e-mail da sua conta{dados.email_da_conta ? ` (${dados.email_da_conta})` : ""}.
            </span>
          </label>
        </div>
      </div>

      {dados.grupos.map((g) => (
        <div key={g.id} className="space-y-2" data-testid={`grupo-${g.id}`}>
          <h3 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">{g.titulo}</h3>
          <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
            {g.eventos.map((e) => escolhas[e.evento] && (
              <LinhaDoEvento key={e.evento} evento={e} escolha={escolhas[e.evento]} automacoes={dados.automacoes}
                mudar={(parte) => mudar(e.evento, parte)} />
            ))}
          </ul>
        </div>
      ))}

      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      <div className="flex flex-wrap items-center justify-end gap-2">
        <Button variant="ghost" disabled={salvando} onClick={() => void enviar("/notificacoes/preferencias/padrao", "POST")}>
          <RotateCcw className="h-4 w-4" /> Restaurar padrão
        </Button>
        <Button disabled={!mudou || salvando} onClick={() => void enviar("/notificacoes/preferencias", "PUT", { eventos: escolhas, email_destino: destino.trim() || null })}>
          {salvando ? "Salvando…" : "Salvar preferências"}
        </Button>
      </div>
    </section>
  );
}

function LinhaDoEvento({ evento: e, escolha, automacoes, mudar }: {
  evento: EventoNaTela; escolha: Escolha; automacoes: PreferenciaDeAvisos["automacoes"]; mudar: (parte: Partial<Escolha>) => void;
}) {
  const desligado = escolha.abrangencia === "nenhuma";
  return (
    <li className="grid gap-3 p-4 md:grid-cols-[minmax(0,1fr)_minmax(0,18rem)_auto] md:items-start" data-testid={`evento-${e.evento}`}>
      <div className="min-w-0">
        <p className="font-medium text-titulo">{e.nome}</p>
        <p className="text-sm text-muted-foreground">{e.descricao}</p>
      </div>
      <div className="space-y-2">
        <select className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm" aria-label={`De quem: ${e.nome}`}
          value={escolha.abrangencia} onChange={(ev) => mudar({ abrangencia: ev.target.value as Abrangencia })}>
          {e.abrangencias.map((a) => <option key={a.valor} value={a.valor}>{a.rotulo}</option>)}
        </select>
        {escolha.abrangencia === "selecionadas" && (
          <EscolherAutomacoes todas={automacoes} escolhidas={escolha.automacoes} nome={e.nome}
            mudar={(ids) => mudar({ automacoes: ids })} />
        )}
      </div>
      <div className={cn("flex gap-4 text-sm md:flex-col md:gap-1.5", desligado && "opacity-50")}>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="h-4 w-4 accent-[hsl(var(--primary))]" disabled={desligado} checked={!desligado && escolha.portal}
            onChange={(ev) => mudar({ portal: ev.target.checked })} aria-label={`No portal: ${e.nome}`} />
          No portal
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="h-4 w-4 accent-[hsl(var(--primary))]" disabled={desligado} checked={!desligado && escolha.email}
            onChange={(ev) => mudar({ email: ev.target.checked })} aria-label={`Por e-mail: ${e.nome}`} />
          Por e-mail
        </label>
      </div>
    </li>
  );
}

function EscolherAutomacoes({ todas, escolhidas, mudar, nome }: {
  todas: PreferenciaDeAvisos["automacoes"]; escolhidas: number[]; mudar: (ids: number[]) => void; nome: string;
}) {
  const [busca, setBusca] = useState("");
  const marcadas = new Set(escolhidas);
  const visiveis = todas.filter((a) => a.nome.toLowerCase().includes(busca.trim().toLowerCase()));
  return (
    <div className="rounded-md border border-border p-2">
      <Input className="h-8" placeholder="Buscar automação" value={busca} onChange={(e) => setBusca(e.target.value)} aria-label={`Buscar automação: ${nome}`} />
      <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto text-sm">
        {visiveis.map((a) => (
          <li key={a.id}>
            <label className="flex items-center gap-2">
              <input type="checkbox" className="h-4 w-4 accent-[hsl(var(--primary))]" checked={marcadas.has(a.id)}
                onChange={(e) => mudar(e.target.checked ? [...escolhidas, a.id] : escolhidas.filter((x) => x !== a.id))} />
              <span className="truncate">{a.nome}</span>
            </label>
          </li>
        ))}
        {visiveis.length === 0 && <li className="text-muted-foreground">Nenhuma automação.</li>}
      </ul>
      <p className="mt-1 text-xs text-muted-foreground">{escolhidas.length} escolhida(s)</p>
    </div>
  );
}
