"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowRight, CheckCircle2, Cog, Globe, Info, Monitor, Plus } from "lucide-react";

import { LigacaoDaAutomacao, type CodigoGerado } from "@/components/automacao/ligacao-da-automacao";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { Category } from "@/types/category";

/*
 * Nova automação instalada numa máquina (modo direto), sem manifesto nem script: nome, categoria,
 * como executa e a máquina. O Portal cria a automação, publica a versão e gera o código já com a
 * máquina; a tela passa para a ligação (comando para a máquina e o que falta, conferido sozinho).
 */

const MODOS = [
  { id: "tela", rotulo: "Usa a tela", ajuda: "Programa de janela, como a Domínio. Ocupa a máquina sozinha.", icone: Monitor },
  { id: "navegador", rotulo: "Usa o navegador", ajuda: "Sites, como eCAC e Portal NFS-e.", icone: Globe },
  { id: "segundo_plano", rotulo: "Segundo plano", ajuda: "Sem tela: arquivos, banco de dados, APIs.", icone: Cog },
] as const;

// Preso ao pé da janela (a área do Modal rola): o botão fica sempre à vista. -bottom-5 desconta o
// p-5 da área que rola (o sticky para na borda do padding, e o conteúdo aparecia por baixo).
const RODAPE = "sticky -bottom-5 z-10 -mx-5 -mb-5 flex flex-wrap items-center justify-end gap-x-4 gap-y-2 border-t border-border " +
  "bg-card px-5 py-4";

type Criada = { id: number; nome: string; chave: string };
type Maquina = { id: string; nome: string; status: string };

export function NovaInstalada({ categories, criada }: { categories: Category[]; criada: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const maquinas = useApi<{ maquinas: Maquina[] }>("/maquinas");
  const ativas = (Array.isArray(maquinas.data?.maquinas) ? maquinas.data.maquinas : []).filter((m) => m.status === "ativa");
  const [nome, setNome] = useState("");
  const [categoria, setCategoria] = useState("");
  const [descricao, setDescricao] = useState("");
  const [modo, setModo] = useState<(typeof MODOS)[number]["id"]>("tela");
  const [maquina, setMaquina] = useState("");
  const [novaMaquina, setNovaMaquina] = useState("");
  const [horas, setHoras] = useState(12);
  const [mudandoTempo, setMudandoTempo] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [pronta, setPronta] = useState<{ automacao: Criada; codigo: CodigoGerado | null } | null>(null);

  const cadastrandoMaquina = maquina === "nova";
  const podeCriar = nome.trim().length >= 3 && !!categoria && (cadastrandoMaquina ? novaMaquina.trim().length >= 2 : !!maquina);

  async function criar() {
    setSalvando(true);
    setErro(null);
    try {
      let maquinaId = maquina;
      if (cadastrandoMaquina) {
        maquinaId = (await apiRequest<{ id: string }>("/maquinas", { method: "POST", token, body: JSON.stringify({ nome: novaMaquina.trim() }) })).id;
        await maquinas.refetch();
        setMaquina(maquinaId);
      }
      const automacao = await apiRequest<Criada>("/automations/instalada", {
        method: "POST", token,
        body: JSON.stringify({ nome: nome.trim(), categoria_id: Number(categoria), descricao: descricao.trim() || null, modo,
          tempo_maximo_horas: horas }),
      });
      criada();
      let codigo: CodigoGerado | null = null;
      try {
        codigo = await apiRequest<CodigoGerado>(`/automations/${automacao.id}/instancias-diretas/codigos`,
          { method: "POST", token, body: JSON.stringify({ maquina_id: maquinaId }) });
      } catch (err) {
        toast({ title: "Automação criada, mas o código não saiu", description: err instanceof Error ? err.message : undefined, kind: "warning" });
      }
      setPronta({ automacao, codigo });
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não foi possível criar.");
    } finally {
      setSalvando(false);
    }
  }

  if (pronta) {
    return (
      <div className="space-y-5" data-testid="nova-instalada-pronta">
        <p className="rounded-lg border border-success/30 bg-success/10 px-4 py-3">
          <span className="font-semibold">{pronta.automacao.nome}</span> criada. A lista abaixo anda sozinha conforme a máquina liga.
        </p>
        <LigacaoDaAutomacao automationId={pronta.automacao.id} chave={pronta.automacao.chave} codigoInicial={pronta.codigo} />
        <div className={RODAPE}>
          <span className="text-sm text-muted-foreground">Pode fechar: a ligação continua na aba Técnico da automação.</span>
          <Button asChild><Link href={`/automations/${pronta.automacao.id}#tecnico`}>Ir para a automação <ArrowRight className="h-4 w-4" /></Link></Button>
        </div>
      </div>
    );
  }

  const falta = [nome.trim().length < 3 && "nome", !categoria && "categoria",
    !maquina && "máquina", cadastrandoMaquina && novaMaquina.trim().length < 2 && "nome da máquina"].filter(Boolean) as string[];

  return (
    <form className="space-y-7" data-testid="nova-instalada" onSubmit={(e) => { e.preventDefault(); if (podeCriar) void criar(); }}>
      <p className="flex items-start gap-2.5 rounded-lg bg-muted/60 px-4 py-3 text-sm text-muted-foreground">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-primary" />
        <span>Só isto. O que ela pede para executar, os itens e as etapas ela mesma informa quando se conecta.</span>
      </p>

      <Secao numero={1} titulo="A automação">
        <div className="grid gap-4 sm:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Campo id="ni-nome" rotulo="Nome">
            <Input id="ni-nome" value={nome} onChange={(e) => setNome(e.target.value)} placeholder="Ex.: Integração Contábil · Folha"
              className="h-11 text-base" autoFocus />
          </Campo>
          <Campo id="ni-categoria" rotulo="Categoria">
            <Select id="ni-categoria" value={categoria} onChange={(e) => setCategoria(e.target.value)} className="h-11 text-base">
              <option value="">Escolha…</option>
              {categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          </Campo>
          <Campo id="ni-descricao" rotulo="O que ela faz" opcional className="sm:col-span-2">
            <Input id="ni-descricao" value={descricao} onChange={(e) => setDescricao(e.target.value)}
              placeholder="Uma frase, aparece no Catálogo" className="h-11 text-base" />
          </Campo>
        </div>
      </Secao>

      <Secao numero={2} titulo="Como ela executa">
        <div className="grid gap-3 sm:grid-cols-3" role="radiogroup" aria-label="Como ela executa">
          {MODOS.map((m) => {
            const escolhido = modo === m.id;
            const Icone = m.icone;
            return (
              <label key={m.id} className={cn("relative flex cursor-pointer flex-col gap-2 rounded-xl border-2 p-4 transition-colors",
                escolhido ? "border-primary bg-primary/5" : "border-border hover:border-primary/40")}>
                <input type="radio" name="ni-modo" value={m.id} checked={escolhido} onChange={() => setModo(m.id)} className="sr-only" />
                {escolhido && <CheckCircle2 className="absolute right-3 top-3 h-5 w-5 text-primary" aria-hidden />}
                <span className={cn("flex h-10 w-10 items-center justify-center rounded-lg",
                  escolhido ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
                  <Icone className="h-5 w-5" />
                </span>
                <span className="font-semibold text-titulo">{m.rotulo}</span>
                <span className="text-sm leading-snug text-muted-foreground">{m.ajuda}</span>
              </label>
            );
          })}
        </div>
      </Secao>

      <Secao numero={3} titulo="Onde ela roda">
        <Campo id="ni-maquina" rotulo="Máquina">
          <Select id="ni-maquina" value={maquina} onChange={(e) => setMaquina(e.target.value)} className="h-11 text-base">
            <option value="">Escolha…</option>
            {ativas.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
            <option value="nova">+ Cadastrar outra máquina</option>
          </Select>
        </Campo>
        {cadastrandoMaquina && (
          <Input aria-label="Nome da nova máquina" value={novaMaquina} onChange={(e) => setNovaMaquina(e.target.value)}
            placeholder="Nome da máquina nova, como MAQ194" className="h-11 text-base" autoFocus />
        )}
        {mudandoTempo ? (
          <Campo id="ni-horas" rotulo="Tempo máximo de uma execução (horas)">
            <Input id="ni-horas" type="number" min={1} max={72} value={horas} className="h-11 w-32 text-base"
              onChange={(e) => setHoras(Math.max(1, Math.min(72, Number(e.target.value) || 1)))} />
          </Campo>
        ) : (
          <p className="text-sm text-muted-foreground">
            Uma execução pode durar até {horas} h.{" "}
            <button type="button" onClick={() => setMudandoTempo(true)} className="font-medium text-primary hover:underline">Mudar</button>
          </p>
        )}
      </Secao>

      {erro && <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive">{erro}</p>}
      <div className={RODAPE}>
        {falta.length > 0 && <span className="text-sm text-muted-foreground">Falta: {falta.join(", ")}</span>}
        <Button type="submit" size="lg" disabled={!podeCriar || salvando}>
          <Plus className="h-4 w-4" /> {salvando ? "Criando…" : "Criar e gerar o código"}
        </Button>
      </div>
    </form>
  );
}

function Secao({ numero, titulo, children }: { numero: number; titulo: string; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <h3 className="flex items-center gap-2.5 text-base font-semibold text-titulo">
        <span className="flex h-6 w-6 items-center justify-center rounded-full bg-primary/10 text-sm text-primary">{numero}</span>
        {titulo}
      </h3>
      {children}
    </section>
  );
}

function Campo({ id, rotulo, opcional, className, children }: {
  id: string; rotulo: string; opcional?: boolean; className?: string; children: React.ReactNode;
}) {
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={id} className="text-sm font-medium">
        {rotulo}{opcional && <span className="font-normal text-muted-foreground"> (opcional)</span>}
      </label>
      {children}
    </div>
  );
}
