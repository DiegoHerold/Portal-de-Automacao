import { useEffect, useState } from "react";
import { Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import type { Consultar } from "./execucoes-locais";

type Item = { chave: string; rotulo: string; grupo: string | null };
type Pagina = { itens: Item[]; proximo: number | null };
type Props = {
  automacao: number;
  rotulo: string;
  grupo: boolean;
  escolhidos: string[];
  filiais: boolean;
  bloqueado: boolean;
  consultar: Consultar;
  escolher(chave: string, marcada: boolean): void;
  incluirFiliais(marcado: boolean): void;
};

export function ItensDaExecucao({ automacao, rotulo, grupo, escolhidos, filiais, bloqueado,
  consultar, escolher, incluirFiliais }: Props) {
  const [busca, setBusca] = useState("");
  const [pular, setPular] = useState(0);
  const [itens, setItens] = useState<Item[]>([]);
  const [proximo, setProximo] = useState<number | null>(null);
  const [falhou, setFalhou] = useState(false);
  const [carregando, setCarregando] = useState(true);
  const [tentativa, setTentativa] = useState(0);
  const termo = busca.trim();

  useEffect(() => {
    const controle = new AbortController();
    const atraso = window.setTimeout(async () => {
      const resposta = await consultar({ acao: "itens", automacao, busca: termo, pular }, controle.signal);
      if (controle.signal.aborted) return;
      if (resposta.estado === "ok") {
        const pagina = resposta.dados as Pagina;
        setItens(atuais => {
          if (pular === 0) return pagina.itens;
          const vistos = new Set(atuais.map(item => item.chave));
          return [...atuais, ...pagina.itens.filter(item => !vistos.has(item.chave))];
        });
        setProximo(pagina.proximo);
      } else setFalhou(true);
      setCarregando(false);
    }, termo && pular === 0 ? 250 : 0);
    return () => {
      controle.abort();
      window.clearTimeout(atraso);
    };
  }, [automacao, consultar, pular, tentativa, termo]);

  function atualizarBusca(valor: string) {
    setBusca(valor);
    if (termo === valor.trim()) return;
    setPular(0);
    setProximo(null);
    setItens([]);
    setFalhou(false);
    setCarregando(true);
  }

  return <fieldset className="min-w-0 space-y-3 rounded-2xl border bg-background/45 p-4" disabled={bloqueado}>
    <legend className="px-2 font-bold text-titulo">Selecionar · {rotulo}</legend>
    <label className="relative block">
      <Search aria-hidden className="pointer-events-none absolute left-3 top-3 size-4 text-muted-foreground" />
      <input type="search" maxLength={120} value={busca} onChange={e => atualizarBusca(e.target.value)}
        aria-label={`Buscar por nome ou código · ${rotulo}`} placeholder="Buscar por nome ou código"
        className="h-10 w-full rounded-lg border bg-card pl-9 pr-3 text-sm focus-visible:outline focus-visible:outline-ring" />
    </label>
    <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
      <span aria-live="polite" className="font-bold text-primary">{escolhidos.length} {escolhidos.length === 1 ? "selecionado" : "selecionados"}</span>
      {grupo && <label className="flex cursor-pointer items-center gap-2">
        <input type="checkbox" className="size-4 accent-[hsl(var(--primary))]" checked={filiais} onChange={e => incluirFiliais(e.target.checked)} />
        Incluir filiais
      </label>}
    </div>
    {itens.length > 0 && <ul className="max-h-44 divide-y overflow-y-auto rounded-lg border bg-card">
      {itens.map(item => {
        const porGrupo = filiais && item.grupo !== null && escolhidos.includes(item.grupo);
        return <li key={item.chave}>
          <label className="flex cursor-pointer items-center gap-2 px-3 py-2.5 text-sm hover:bg-muted">
            <input type="checkbox" className="size-4 shrink-0 accent-[hsl(var(--primary))]"
              checked={porGrupo || escolhidos.includes(item.chave)} disabled={porGrupo}
              onChange={e => escolher(item.chave, e.target.checked)} />
            <span className="min-w-0 flex-1 break-words">{item.rotulo}</span>
            <span className="shrink-0 tabular-nums text-muted-foreground">{item.chave}</span>
          </label>
        </li>;
      })}
    </ul>}
    {carregando ? <p role="status" className="text-sm text-muted-foreground">Buscando itens…</p>
      : falhou ? <div className="flex flex-wrap items-center gap-2">
        <p role="status" className="text-sm text-destructive">Não foi possível carregar os itens.</p>
        <Button variant="outline" size="sm" onClick={() => { setFalhou(false); setCarregando(true); setTentativa(n => n + 1); }}>Tentar novamente</Button>
      </div> : proximo !== null ? <Button size="sm" variant="outline" onClick={() => { setCarregando(true); setPular(proximo); }}>Mais resultados</Button>
        : itens.length === 0 && <p className="text-sm text-muted-foreground">{termo ? "Nenhum resultado para a busca." : "Nenhum item ativo."}</p>}
  </fieldset>;
}
