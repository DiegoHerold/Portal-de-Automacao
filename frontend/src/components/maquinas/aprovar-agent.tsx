"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle } from "lucide-react";

import { CamposDaMaquinaForm } from "@/components/maquinas/campos-da-maquina";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi } from "@/lib/api";
import {
  aprovarCadastro,
  CAMPOS_PADRAO,
  camposDe,
  codigoCompleto,
  formatarCodigo,
  problemaNosCampos,
  semAgent,
  type CamposDaMaquina,
  type Maquina,
  type PedidoDeCadastro,
  type ResultadoDaAprovacao,
} from "@/lib/maquinas-api";
import { identidadeMeta } from "@/lib/status";
import { cn } from "@/lib/utils";

type Destino = "nova" | "existente";

/**
 * Aprovar o Agent de um pedido de cadastro. O administrador digita o código de conferência que lê
 * na tela da máquina (o Portal confere com o que calculou da chave), escolhe a máquina (uma sem
 * Agent ou uma nova) e diz como ela é usada.
 */
export function AprovarAgent({ pedido, maquinas, fechar, aprovado, conflito }: {
  pedido: PedidoDeCadastro;
  maquinas: Maquina[];
  fechar: () => void;
  aprovado: (resultado: ResultadoDaAprovacao) => void;
  /** 409: o pedido ou a máquina mudou (decidido, vencido, nome em uso); quem chama relê a lista. */
  conflito?: () => void;
}) {
  const { token } = useAuth();
  const livres = useMemo(() => maquinas.filter(semAgent), [maquinas]);
  // Cadastro de novo: a máquina em que esta instalação estava vem escolhida; senão, a de mesmo nome.
  const anterior = livres.find((m) => m.id === pedido.maquina_anterior?.id);
  const mesmoNome = anterior ?? livres.find((m) => m.nome.trim().toLowerCase() === pedido.nome_maquina.trim().toLowerCase());

  const [codigo, setCodigo] = useState("");
  const [destino, setDestino] = useState<Destino>(mesmoNome ? "existente" : "nova");
  const [nome, setNome] = useState(pedido.nome_maquina);
  const [maquinaId, setMaquinaId] = useState(mesmoNome?.id ?? "");
  const [campos, setCampos] = useState<CamposDaMaquina>(mesmoNome ? camposDe(mesmoNome) : CAMPOS_PADRAO);
  const [erro, setErro] = useState<{ titulo: string; texto: string } | null>(null);
  const [enviando, setEnviando] = useState(false);
  // O erro aparece no topo da janela; ela rola até ele (o botão Aprovar fica no rodapé fixo).
  const caixaDoErro = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (erro) caixaDoErro.current?.scrollIntoView({ block: "nearest" });
  }, [erro]);

  const fraca = pedido.identidade === "fraca";
  const selo = identidadeMeta(pedido.identidade);
  const nomeLimpo = nome.trim();
  const nomeEmUso = destino === "nova" && maquinas.some((m) => m.nome.trim().toLowerCase() === nomeLimpo.toLowerCase());
  const codigoDigitado = formatarCodigo(codigo);
  const codigoComSimboloInvalido = codigoDigitado.replace("-", "").length === 10 && !codigoCompleto(codigoDigitado);
  const problema = problemaNosCampos(campos);
  const destinoOk = destino === "nova" ? nomeLimpo.length >= 2 && nomeLimpo.length <= 120 && !nomeEmUso : !!maquinaId;
  const pronto = codigoCompleto(codigoDigitado) && destinoOk && !problema && !enviando;

  function escolherMaquina(id: string) {
    setMaquinaId(id);
    const escolhida = livres.find((m) => m.id === id);
    if (escolhida) setCampos(camposDe(escolhida));
  }

  async function aprovar() {
    setEnviando(true);
    setErro(null);
    try {
      const resultado = await aprovarCadastro(token, pedido.id, codigoDigitado,
        destino === "nova" ? { nova_maquina: { nome: nomeLimpo } } : { maquina_id: maquinaId }, campos);
      aprovado(resultado);
    } catch (err) {
      const status = err instanceof ErroDaApi ? err.status : 0;
      const texto = err instanceof Error ? err.message : "Erro na comunicação com o Portal.";
      setErro({
        titulo: status === 422 ? "Não foi aprovado: confira o que foi digitado" : status === 409 ? "Não foi aprovado: algo mudou" : "Não foi aprovado",
        texto,
      });
      if (status === 409) conflito?.();
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} className="max-w-2xl" title={`Aprovar o Agent de ${pedido.nome_maquina}`}
      description="Confira o código na tela da máquina e diga onde e como ela vai trabalhar."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void aprovar()} disabled={!pronto}>{enviando ? "Aprovando…" : "Aprovar"}</Button>
      </>}>
      <div className="space-y-6" data-testid="aprovar-agent">
        <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
          <Badge tone={selo.tone} title={selo.description}><selo.icon className="h-3.5 w-3.5" /> {selo.label}</Badge>
          {pedido.hostname && <span className="tabular">{pedido.hostname}</span>}
          {pedido.versao && <span>· Agent {pedido.versao}</span>}
        </div>

        {erro && (
          <div ref={caixaDoErro} role="alert" className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm" data-testid="erro-ao-aprovar">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" />
            <span><strong className="block">{erro.titulo}</strong>{erro.texto}</span>
          </div>
        )}
        {anterior && (
          <p role="note" className="rounded-md border border-primary/30 bg-primary/5 p-3 text-sm" data-testid="cadastro-de-novo">
            <strong>Cadastro de novo.</strong> Esta máquina já esteve no Portal como {anterior.nome} (o Agent anterior foi
            revogado). Ela já vem escolhida abaixo.
          </p>
        )}
        {fraca && (
          <p role="note" className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm" data-testid="aviso-identidade-fraca">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <span><strong>Identidade fraca.</strong> Esta máquina não declarou TPM: a chave dela fica no disco e pode ser copiada para
              outra máquina. Aprove só se você conhece a máquina e ela fica num lugar controlado.</span>
          </p>
        )}

        <section className="space-y-2">
          <h3 className="text-sm font-semibold text-titulo">1. Código de conferência</h3>
          <p className="text-sm text-muted-foreground">Leia na tela da máquina (no fim da instalação ou no status do Agent) e digite aqui.</p>
          {/* Campo próprio (não o Input): o tamanho grande do código não pode brigar com o text-sm/h-10 do Input. */}
          <input value={codigoDigitado} onChange={(e) => { setCodigo(e.target.value); setErro(null); }} placeholder="XXXXX-XXXXX"
            autoComplete="off" spellCheck={false} aria-label="Código de conferência"
            className="tabular block h-14 w-full max-w-xs rounded-md border border-input bg-background px-3 text-center text-2xl font-semibold
              tracking-[0.2em] text-titulo shadow-sm placeholder:text-muted-foreground/60 focus-visible:outline-none focus-visible:ring-2
              focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-background" />
          {codigoComSimboloInvalido && (
            <p className="text-sm text-warning">O código só tem letras de A a Z e números de 2 a 7. Confira na máquina.</p>
          )}
        </section>

        <section className="space-y-3">
          <h3 className="text-sm font-semibold text-titulo">2. Em qual máquina</h3>
          <label className={cn("flex cursor-pointer gap-3 rounded-lg border p-3", destino === "nova" ? "border-primary ring-1 ring-primary/30" : "border-border")}>
            <input type="radio" name="destino" className="mt-1 h-4 w-4" checked={destino === "nova"} onChange={() => { setDestino("nova"); setCampos(CAMPOS_PADRAO); }}
              aria-label="Criar máquina nova" />
            <span className="flex-1 space-y-2">
              <span className="block font-semibold text-titulo">Criar máquina nova</span>
              {destino === "nova" && (
                <>
                  <Input value={nome} onChange={(e) => setNome(e.target.value)} aria-label="Nome da máquina nova" placeholder="Nome, como MAQ194" />
                  {nomeEmUso && <span className="block text-sm text-warning">Já existe uma máquina com esse nome. Escolha outro nome ou use a máquina já cadastrada.</span>}
                </>
              )}
            </span>
          </label>
          <label className={cn("flex gap-3 rounded-lg border p-3", livres.length === 0 ? "cursor-not-allowed opacity-60" : "cursor-pointer",
            destino === "existente" ? "border-primary ring-1 ring-primary/30" : "border-border")}>
            <input type="radio" name="destino" className="mt-1 h-4 w-4" checked={destino === "existente"} disabled={livres.length === 0}
              onChange={() => { setDestino("existente"); if (maquinaId) escolherMaquina(maquinaId); }} aria-label="Usar uma máquina já cadastrada" />
            <span className="flex-1 space-y-2">
              <span className="block font-semibold text-titulo">Usar uma máquina já cadastrada</span>
              <span className="block text-sm text-muted-foreground">
                {livres.length === 0 ? "Nenhuma máquina cadastrada está sem Agent." : "Só aparecem as máquinas sem Agent."}
              </span>
              {destino === "existente" && (
                <Select value={maquinaId} onChange={(e) => escolherMaquina(e.target.value)} aria-label="Máquina já cadastrada">
                  <option value="">Escolha a máquina…</option>
                  {livres.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
                </Select>
              )}
            </span>
          </label>
        </section>

        <section className="space-y-3">
          <h3 className="text-sm font-semibold text-titulo">3. Como a máquina é usada</h3>
          <CamposDaMaquinaForm valor={campos} onChange={setCampos} />
          {problema && <p className="text-sm text-warning">{problema}</p>}
        </section>

      </div>
    </Modal>
  );
}
