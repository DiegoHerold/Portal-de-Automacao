"use client";

import { useEffect, useMemo, useState } from "react";
import { ArrowDown, ArrowUp, CornerDownRight, Play, Search } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { ErroComCampos, enviar, valoresIniciais, type Formulario } from "@/lib/campos";
import { codigoAoLado, colunaDoCodigo } from "@/lib/codigo-do-item";
import { veDetalhesTecnicos } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { CampoDeEntrada } from "@/components/campos/campo-de-entrada";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";

type ItemLista = { chave: string; rotulo: string; grupo: string | null; ativo: boolean };
type ListaDeItens = { itens: ItemLista[]; contagem: { ativos: number; total: number } };

/**
 * Acionar a automação: escolher os itens (quando ela tem itens) e preencher as informações
 * do pedido, geradas pelos campos da automação. O Portal confere tudo antes de pôr na fila.
 */
export function ExecutarAutomacao({ id, nome, aberto, fechar, preEscolhidos = [], pedido, maquinaId, confirmarLocal }: {
  id: string;
  nome: string;
  aberto: boolean;
  fechar: () => void;
  preEscolhidos?: string[];
  pedido?: () => void;
  /** A janela da máquina (ADR-033): cada job só roda nesta máquina. */
  maquinaId?: string;
  /**
   * Pasta local (Fase 5b): antes de pedir, a janela da máquina mostra a pasta e o comando e a pessoa confirma lá (o Agent
   * só aceita a execução confirmada). ``false``: não confirmou, nada é pedido.
   */
  confirmarLocal?: () => Promise<boolean>;
}) {
  const { token, user } = useAuth();
  const { toast } = useToast();
  const form = useApi<Formulario>(aberto ? `/automations/${id}/formulario` : null);
  // ADR-082: escolher máquina é detalhe técnico; sem ele o pedido segue a ordem da automação.
  const escolheMaquina = !maquinaId && !confirmarLocal && veDetalhesTecnicos(user);
  const destinos = useApi<Array<{ id: string; nome: string; tem_a_automacao?: boolean }>>(
    aberto && escolheMaquina ? `/automations/${id}/itens/destinos` : null);
  // As máquinas deste pedido, em ordem de prioridade (17/12/2026): vazio = a ordem da automação (Técnico › Como roda).
  const [ordem, setOrdem] = useState<string[]>([]);
  const temItens = !!form.data?.item;
  const cadastroInteiro = temItens && form.data?.item?.selecionar === false;
  // 22/12/2026: a caixa das filiais só para quem declara matriz e filial (itens.grupo), como a Integração Contábil.
  const temGrupo = !!form.data?.item?.grupo;
  // itens.juntos (ex.: o DET): roda a lista inteira a cada vez; escolher alguns itens é opcional.
  const juntos = !!form.data?.item?.juntos;
  // Sempre a lista de agora (16/12/2026): a da memória da sessão pode ser de antes de o dump entrar no cadastro.
  const lista = useApi<ListaDeItens>(aberto && temItens ? `/automations/${id}/itens?ativos=true&limite=${cadastroInteiro ? 1 : 500}` : null, { semMemoria: true });
  const [escolhidos, setEscolhidos] = useState<Set<string>>(new Set(preEscolhidos));
  const [comFiliais, setComFiliais] = useState(true);
  const [escolher, setEscolher] = useState(preEscolhidos.length > 0);
  const [busca, setBusca] = useState("");
  const [valores, setValores] = useState<Record<string, unknown>>({});
  const [erros, setErros] = useState<Record<string, string>>({});
  const [geral, setGeral] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    if (aberto) {
      setEscolhidos(new Set(preEscolhidos));
      setEscolher(preEscolhidos.length > 0);
      setOrdem([]);
      setErros({});
      setGeral(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [aberto]);
  useEffect(() => {
    if (form.data) setValores(valoresIniciais(form.data.entrada.filter((c) => !c.fora_de_uso)));
  }, [form.data]);

  const nomeItem = form.data?.item?.nome ?? "Item";
  const itens = lista.data?.itens ?? [];
  const visiveis = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    return termo ? itens.filter((i) => i.chave.toLowerCase().includes(termo) || i.rotulo.toLowerCase().includes(termo)) : itens;
  }, [itens, busca]);
  const larguraDoCodigo = useMemo(() => colunaDoCodigo(itens), [itens]);
  const filiais = !cadastroInteiro && temGrupo && comFiliais;
  const todos = temItens && (cadastroInteiro || (juntos && !escolher));  // o pedido vai com todos os itens ativos
  const ativos = lista.data?.contagem.ativos ?? 0;
  const filiaisDe = (chave: string) => itens.filter((i) => i.grupo === chave).length;
  const comAsFiliais = filiais ? [...escolhidos].reduce((n, c) => n + filiaisDe(c), 0) : 0;
  const quantos = todos ? ativos : escolhidos.size + comAsFiliais;

  const nomeDaMaquina = (m: string) => destinos.data?.find((d) => d.id === m)?.nome ?? m;
  function alternarMaquina(m: string) {
    setOrdem((atual) => (atual.includes(m) ? atual.filter((x) => x !== m) : [...atual, m]));
  }
  function moverMaquina(de: number, para: number) {
    setOrdem((atual) => {
      if (para < 0 || para >= atual.length) return atual;
      const nova = [...atual];
      const [m] = nova.splice(de, 1);
      nova.splice(para, 0, m);
      return nova;
    });
  }

  function alternar(chave: string) {
    setEscolhidos((atual) => {
      const novo = new Set(atual);
      if (novo.has(chave)) novo.delete(chave);
      else novo.add(chave);
      return novo;
    });
  }

  async function acionar() {
    setEnviando(true);
    setErros({});
    setGeral(null);
    try {
      if (confirmarLocal && !(await confirmarLocal())) return;
      const r = await enviar<{ jobs: Array<{ existente: boolean }> }>(`/automations/${id}/itens/pedir-execucao`, "POST", {
        ...(todos ? { todos: true } : { chaves: [...escolhidos], com_filiais: filiais }), parametros: valores,
        ...(maquinaId ? { maquina_id: maquinaId } : ordem.length ? { maquinas: ordem } : {}),
        ...(confirmarLocal ? { local: true } : {}) }, token);
      const repetidos = r.jobs.filter((j) => j.existente).length;
      toast({ title: `${nome}: na fila`, kind: "success",
        description: repetidos ? `${repetidos} pedido(s) igual(is) já estava(m) na fila e não foi(ram) repetido(s).` : undefined });
      fechar();
      pedido?.();
    } catch (err) {
      if (err instanceof ErroComCampos) {
        setErros(err.campos);
        setGeral(err.message);
      } else {
        setGeral(err instanceof Error ? err.message : "Não foi possível pedir.");
      }
    } finally {
      setEnviando(false);
    }
  }

  const faltaItem = temItens && (todos ? ativos === 0 : escolhidos.size === 0);
  return (
    <Modal open={aberto} onClose={fechar} title={`${confirmarLocal ? "Rodar" : "Executar"} ${nome}`} className="max-w-3xl"
      description={temItens && !todos ? `Escolha ${nomeItem.toLowerCase()}s e confira as informações do pedido.` : "Confira as informações do pedido."}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void acionar()} disabled={enviando || faltaItem || !form.data}>
          <Play className="h-4 w-4" /> {enviando ? (confirmarLocal ? "Confirme na janela…" : "Pedindo…") : temItens && !cadastroInteiro ? `${confirmarLocal ? "Rodar" : "Executar"} ${quantos} ${nomeItem.toLowerCase()}(s)` : confirmarLocal ? "Rodar" : "Executar"}
        </Button>
      </>}>
      {!form.data ? (
        <div className="skeleton h-48 rounded-xl" />
      ) : (
        <div className="space-y-6" data-testid="executar">
          {cadastroInteiro && (
            <p className="text-sm text-muted-foreground" data-testid="cadastro-completo">
              {!lista.data && !lista.error ? "Conferindo o cadastro…" : ativos === 0
                ? `Nenhum ${nomeItem.toLowerCase()} ativo. Cadastre ou importe na aba Itens.`
                : `Executa todos os ${nomeItem.toLowerCase()}s ativos do cadastro (${ativos}).`}
            </p>
          )}
          {todos && !cadastroInteiro && (
            <section className="space-y-3" data-testid="lista-inteira">
              <h3 className="titulo-condensado text-xl">1. {nomeItem}s</h3>
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border px-4 py-3">
                {!lista.data && !lista.error ? (
                  <span className="flex items-center gap-2 text-muted-foreground"><Spinner className="h-4 w-4" /> Carregando {nomeItem.toLowerCase()}s…</span>
                ) : ativos === 0 ? (
                  <span className="text-muted-foreground">Nenhum {nomeItem.toLowerCase()} ativo. Cadastre ou importe na aba Itens.</span>
                ) : (
                  <span>Executa a lista inteira da aba Itens: <strong className="tabular">{ativos}</strong> {nomeItem.toLowerCase()}(s).</span>
                )}
                <Button variant="ghost" onClick={() => setEscolher(true)}>Escolher {nomeItem.toLowerCase()}s (opcional)</Button>
              </div>
            </section>
          )}
          {temItens && !todos && (
            <section className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h3 className="titulo-condensado text-xl">1. {nomeItem}s</h3>
                <span className="text-sm text-muted-foreground">
                  {escolhidos.size} escolhido(s){comAsFiliais ? ` + ${comAsFiliais} filial(is)` : ""}
                  {juntos && (
                    <button type="button" className="ml-3 text-primary hover:underline"
                      onClick={() => { setEscolher(false); setEscolhidos(new Set()); }}>Voltar à lista inteira</button>
                  )}
                </span>
              </div>
              <div className="flex flex-wrap gap-2">
                <label className="relative min-w-[14rem] flex-1">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
                  <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar por código ou nome"
                    className="h-10 w-full rounded-md border border-input bg-background pl-9 pr-3" aria-label={`Buscar ${nomeItem.toLowerCase()}`} />
                </label>
                <Button variant="outline" onClick={() => setEscolhidos(new Set([...escolhidos, ...visiveis.filter((i) => !i.grupo || !filiais).map((i) => i.chave)]))}>
                  Marcar {busca ? "os achados" : "todos"}
                </Button>
                {escolhidos.size > 0 && <Button variant="ghost" onClick={() => setEscolhidos(new Set())}>Limpar</Button>}
              </div>
              {temGrupo && (
                <label className="flex items-center gap-2 text-sm">
                  <input type="checkbox" className="h-4 w-4 accent-[hsl(var(--primary))]" checked={comFiliais} onChange={(e) => setComFiliais(e.target.checked)} />
                  Incluir as filiais de cada matriz escolhida
                </label>
              )}
              {!lista.data && !lista.error ? (
                <p className="flex items-center justify-center gap-2 rounded-lg border border-dashed border-border px-4 py-6 text-muted-foreground"
                  data-testid="carregando-itens">
                  <Spinner className="h-4 w-4" /> Carregando {nomeItem.toLowerCase()}s…
                </p>
              ) : lista.data && itens.length === 0 ? (
                <p className="rounded-lg border border-dashed border-border px-4 py-6 text-center text-muted-foreground">
                  Nenhum {nomeItem.toLowerCase()} ativo. Cadastre ou importe na aba Itens.
                </p>
              ) : (
                <ul className="max-h-72 divide-y divide-border overflow-y-auto rounded-lg border border-border">
                  {visiveis.map((i) => {
                    const vaiJunto = filiais && !!i.grupo && escolhidos.has(i.grupo);  // filial da matriz escolhida
                    return (
                    <li key={i.chave}>
                      <label className={cn("flex cursor-pointer items-center gap-3 px-3 py-2 hover:bg-muted", i.grupo && "pl-8")}
                        title={vaiJunto ? "Vai junto com a matriz" : undefined}>
                        <input type="checkbox" className="h-4 w-4 shrink-0 accent-[hsl(var(--primary))]" checked={escolhidos.has(i.chave) || vaiJunto}
                          disabled={vaiJunto} onChange={() => alternar(i.chave)} aria-label={`Escolher ${i.rotulo}`} />
                        {i.grupo && <CornerDownRight className="h-4 w-4 shrink-0 text-muted-foreground" />}
                        {codigoAoLado(i) && <span className="tabular shrink-0 whitespace-nowrap text-muted-foreground" style={larguraDoCodigo}>{i.chave}</span>}
                        <span className="min-w-0 truncate" title={i.rotulo || i.chave}>{i.rotulo}</span>
                        {!i.grupo && filiaisDe(i.chave) > 0 && <span className="ml-auto text-xs text-muted-foreground">{filiaisDe(i.chave)} filial(is)</span>}
                        {vaiJunto && <span className="ml-auto text-xs text-muted-foreground">vai com a matriz</span>}
                      </label>
                    </li>
                    );
                  })}
                </ul>
              )}
            </section>
          )}
          {form.data.entrada.some((c) => !c.fora_de_uso) && (
            <section className="space-y-3">
              <h3 className="titulo-condensado text-xl">{temItens && !cadastroInteiro ? "2. " : ""}Informações do pedido</h3>
              <div className="grid gap-4 sm:grid-cols-2">
                {form.data.entrada.filter((c) => !c.fora_de_uso).map((c) => (
                  <CampoDeEntrada key={c.chave} campo={c} valor={valores[c.chave]} erro={erros[c.chave]}
                    mudar={(v) => {
                      setValores((atual) => ({ ...atual, [c.chave]: v }));
                      setErros((atuais) => { const resto = { ...atuais }; delete resto[c.chave]; return resto; });
                    }} />
                ))}
              </div>
            </section>
          )}
          {escolheMaquina && (
            // Opcional e fechada: normalmente o pedido segue a ordem de máquinas da automação (Técnico › Como roda).
            <details className="group rounded-lg border border-border px-4 py-3" data-testid="maquina-opcional">
              <summary className="flex cursor-pointer list-none flex-wrap items-center justify-between gap-2 text-sm">
                <span>
                  <span className="font-medium">Máquinas</span> <span className="text-muted-foreground">(opcional):</span>{" "}
                  {ordem.length ? ordem.map(nomeDaMaquina).join(" › ") : "a configurada para esta automação"}
                </span>
                <span className="text-primary group-open:hidden">Escolher outras</span>
              </summary>
              <div className="mt-3 space-y-2 text-sm">
                <p className="text-muted-foreground">
                  Marque na ordem de prioridade: o pedido vai à primeira livre e a nenhuma fora da lista. Sem marcar nada,
                  vale a ordem da automação.
                </p>
                {destinos.loading && !destinos.data && <div className="skeleton h-16 rounded-md" />}
                <ul className="divide-y divide-border rounded-md border border-border" data-testid="maquinas-do-pedido">
                  {(destinos.data ?? []).map((m) => {
                    const posicao = ordem.indexOf(m.id);
                    return (
                      <li key={m.id} className="flex items-center gap-3 px-3 py-2" data-maquina={m.nome}>
                        <input type="checkbox" checked={posicao >= 0} onChange={() => alternarMaquina(m.id)} disabled={enviando}
                          aria-label={`Usar ${m.nome}`} className="h-4 w-4 accent-primary" />
                        <span className="w-6 text-right tabular-nums text-primary">{posicao >= 0 ? `${posicao + 1}º` : ""}</span>
                        <span className="min-w-0 flex-1">
                          {m.nome}
                          {m.tem_a_automacao === false && <span className="text-xs text-muted-foreground"> · ainda sem a automação</span>}
                        </span>
                        {posicao >= 0 && ordem.length > 1 && (
                          <span className="flex">
                            <Button size="icon" variant="ghost" disabled={posicao === 0} onClick={() => moverMaquina(posicao, posicao - 1)}
                              aria-label={`Subir ${m.nome}`}><ArrowUp className="h-4 w-4" /></Button>
                            <Button size="icon" variant="ghost" disabled={posicao === ordem.length - 1}
                              onClick={() => moverMaquina(posicao, posicao + 1)} aria-label={`Descer ${m.nome}`}><ArrowDown className="h-4 w-4" /></Button>
                          </span>
                        )}
                      </li>
                    );
                  })}
                </ul>
              </div>
              {destinos.error && <p role="status" className="mt-2 text-sm text-muted-foreground">Não foi possível carregar as máquinas.</p>}
            </details>
          )}
          {geral && <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">{geral}</p>}
        </div>
      )}
    </Modal>
  );
}
