"use client";

import { useState } from "react";
import { AlertTriangle, FileUp, KeyRound, PackageCheck, RotateCcw, Trash2, Ban } from "lucide-react";

import { OQueFazer } from "@/components/distribuicao/implantacao-da-maquina";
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
import { podeGerenciar } from "@/lib/permissions";
import {
  assinarPython,
  CAMINHO_DO_PYTHON,
  descartarPreparo,
  descontinuarPython,
  prepararPython,
  reativarPython,
  rotuloDoUso,
  ROTULO_DA_SITUACAO,
  tamanhoLegivel,
  type PythonDasMaquinas,
  type VersaoDoPython,
} from "@/lib/python-das-maquinas";
import { formatDateTime } from "@/lib/utils";

const TOM_DA_SITUACAO = { pronto: "success", aguardando_assinatura: "warning", descontinuado: "neutral", recusado: "destructive" } as const;

/** Aba "Python das máquinas" (Agent 0.5.0, ADR-068): preparar, assinar, quem usa, problemas e descontinuar. */
export function PythonDasMaquinasManager() {
  const { user } = useAuth();
  const gerencia = podeGerenciar(user, "runtimes");
  const lista = useApi<PythonDasMaquinas>(CAMINHO_DO_PYTHON);
  const [preparando, setPreparando] = useState(false);
  const [assinando, setAssinando] = useState<VersaoDoPython | null>(null);
  const [descontinuando, setDescontinuando] = useState<VersaoDoPython | null>(null);

  if (lista.error && !lista.data) return <ErrorState message={lista.error} onRetry={() => void lista.refetch()} />;
  const dados = lista.data;

  return (
    <div className="space-y-5" data-testid="python-das-maquinas">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-start">
        <p className="max-w-3xl text-muted-foreground">
          O Python que o Portal Biason instala nas máquinas. Cada automação pede a versão exata no pacote; a máquina só recebe versão
          assinada e pronta. Uma versão está validada quando a implantação de uma automação com ela terminou bem numa máquina.
        </p>
        {gerencia && (
          <Button className="sm:ml-auto" onClick={() => setPreparando(true)} data-testid="preparar-python">
            <FileUp className="h-4 w-4" /> Preparar versão
          </Button>
        )}
      </div>

      {dados && dados.problemas.length > 0 && (
        <section className="space-y-3" aria-label="Problemas" data-testid="problemas-do-python">
          {dados.problemas.map((p, i) => (
            <div key={`${p.python}-${i}`} className="space-y-2 rounded-xl border border-warning/40 bg-warning/5 p-4" data-codigo={p.codigo}>
              <p className="flex items-start gap-2 text-base font-medium text-titulo">
                <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden /> {p.mensagem}
              </p>
              {p.automacoes.length > 0 && (
                <p className="text-sm text-muted-foreground">
                  Automações: {p.automacoes.map((a) => `${a.nome} v${a.versao}`).join(", ")}
                  {p.maquinas.length > 0 && ` · Máquinas: ${p.maquinas.join(", ")}`}
                </p>
              )}
              {p.erro_explicado && <OQueFazer erro={p.erro_explicado} />}
            </div>
          ))}
        </section>
      )}

      {lista.loading && !dados ? (
        <Skeleton className="h-48 rounded-xl" />
      ) : !dados || dados.versoes.length === 0 ? (
        <EmptyState icon={PackageCheck} title="Nenhuma versão do Python"
          description="Prepare a versão a partir do arquivo oficial do python-build-standalone e assine aqui." />
      ) : (
        <ul className="space-y-4">
          {dados.versoes.map((v) => (
            <CartaoDaVersao key={`${v.chave}-${v.versao}`} v={v} gerencia={gerencia} assinarNoPortal={dados.assinar_no_portal}
              onAssinar={() => setAssinando(v)} onDescontinuar={() => setDescontinuando(v)} onMudou={() => void lista.refetch()} />
          ))}
        </ul>
      )}

      <PrepararVersao aberto={preparando} onFechar={() => setPreparando(false)} onPronto={() => void lista.refetch()} />
      <AssinarVersaoDoPython versao={assinando} onFechar={() => setAssinando(null)} onPronto={() => void lista.refetch()} />
      <DescontinuarVersao versao={descontinuando} onFechar={() => setDescontinuando(null)} onPronto={() => void lista.refetch()} />
    </div>
  );
}

function CartaoDaVersao({ v, gerencia, assinarNoPortal, onAssinar, onDescontinuar, onMudou }: {
  v: VersaoDoPython; gerencia: boolean; assinarNoPortal: boolean; onAssinar: () => void; onDescontinuar: () => void; onMudou: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [ocupado, setOcupado] = useState(false);

  async function agir(acao: () => Promise<unknown>, ok: string) {
    setOcupado(true);
    try {
      await acao();
      toast({ title: ok, kind: "success" });
      onMudou();
    } catch (e) {
      toast({ title: "Não deu certo", description: e instanceof Error ? e.message : String(e), kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  const validadas = v.maquinas.filter((m) => m.situacao === "disponivel").length;
  return (
    <li className="space-y-3 rounded-xl border border-border bg-card p-5 shadow-sm" data-python={v.versao} data-situacao={v.situacao}>
      <div className="flex flex-wrap items-center gap-3">
        <h3 className="text-xl font-semibold text-titulo">{v.chave === "python" ? "Python" : v.chave} {v.versao}</h3>
        <Badge tone={TOM_DA_SITUACAO[v.situacao]} data-testid="situacao-do-python">{ROTULO_DA_SITUACAO[v.situacao]}</Badge>
        {validadas > 0 && <Badge tone="success">Validado em {validadas} {validadas === 1 ? "máquina" : "máquinas"}</Badge>}
      </div>
      <p className="text-muted-foreground">
        {tamanhoLegivel(v.tamanho)}
        {v.arquivos ? ` · ${v.arquivos.toLocaleString("pt-BR")} arquivos` : ""}
        {v.assinado_em ? ` · assinado em ${formatDateTime(v.assinado_em)}` : ""}
        {v.situacao === "aguardando_assinatura" && v.preparo?.preparado_em
          ? ` · preparado em ${formatDateTime(v.preparo.preparado_em)}${v.preparo.origem?.arquivo ? ` de ${v.preparo.origem.arquivo}` : ""}` : ""}
      </p>
      {v.situacao === "aguardando_assinatura" && v.preparo?.origem?.sha256 && (
        <p className="break-all font-mono text-xs text-muted-foreground" data-testid="sha-do-arquivo">
          SHA-256 do arquivo recebido: {v.preparo.origem.sha256} (confira com o SHA256SUMS do lançamento oficial)
        </p>
      )}
      {v.descontinuado && (
        <p className="text-muted-foreground">
          Descontinuado em {formatDateTime(v.descontinuado.em)}{v.descontinuado.motivo ? `: ${v.descontinuado.motivo}` : ""}. As máquinas
          que já têm continuam com ela; nenhuma máquina nova recebe.
        </p>
      )}
      {v.situacao === "recusado" && (
        <div className="space-y-2" data-testid="recusa-do-python">
          <p className="text-destructive">{v.detalhe} ({v.recusa})</p>
          {v.erro_explicado && <OQueFazer erro={v.erro_explicado} />}
        </div>
      )}

      {(v.automacoes.length > 0 || v.maquinas.length > 0) && (
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Automações que usam</p>
            <ul className="mt-1 space-y-0.5" data-testid="automacoes-do-python">
              {v.automacoes.map((a) => <li key={`${a.automation_id}-${a.versao}`}>{a.nome} <span className="text-muted-foreground">v{a.versao}</span></li>)}
            </ul>
          </div>
          <div>
            <p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Máquinas</p>
            <ul className="mt-1 space-y-1" data-testid="maquinas-do-python">
              {v.maquinas.map((m, i) => {
                const uso = rotuloDoUso(m.situacao);
                return (
                  <li key={`${m.machine_id}-${i}`} className="flex flex-wrap items-center gap-2">
                    <span className="font-medium">{m.nome}</span>
                    <Badge tone={uso.tom}>{uso.texto}</Badge>
                    <span className="text-sm text-muted-foreground">{m.automacao} v{m.versao}{m.codigo ? ` · ${m.codigo}` : ""}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        </div>
      )}

      {gerencia && (
        <div className="flex flex-wrap gap-2 pt-1">
          {v.situacao === "aguardando_assinatura" && (
            <>
              <Button onClick={onAssinar} disabled={!assinarNoPortal || ocupado} data-testid="assinar-python"
                title={assinarNoPortal ? undefined : "O Portal ainda não tem a chave de conteúdo (PUBLICACAO_PASTA_DA_CHAVE)."}>
                <KeyRound className="h-4 w-4" /> Assinar
              </Button>
              <Button variant="ghost" disabled={ocupado} data-testid="descartar-python"
                onClick={() => void agir(() => descartarPreparo(token, v.versao), `Preparo do Python ${v.versao} descartado`)}>
                <Trash2 className="h-4 w-4" /> Descartar preparo
              </Button>
              {!assinarNoPortal && (
                <p className="w-full text-sm text-muted-foreground">
                  Para assinar aqui, instale a chave de conteúdo no servidor (tools/publicacao/README.md, “Assinar no Portal”).
                </p>
              )}
            </>
          )}
          {v.situacao === "pronto" && (
            <Button variant="outline" onClick={onDescontinuar} disabled={ocupado} data-testid="descontinuar-python">
              <Ban className="h-4 w-4" /> Descontinuar
            </Button>
          )}
          {v.situacao === "descontinuado" && (
            <Button variant="outline" disabled={ocupado} data-testid="reativar-python"
              onClick={() => void agir(() => reativarPython(token, v.versao), `Python ${v.versao} reativado`)}>
              <RotateCcw className="h-4 w-4" /> Reativar
            </Button>
          )}
        </div>
      )}
    </li>
  );
}

function PrepararVersao({ aberto, onFechar, onPronto }: { aberto: boolean; onFechar: () => void; onPronto: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [versao, setVersao] = useState("");
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const versaoValida = /^\d{1,4}\.\d{1,4}\.\d{1,4}$/.test(versao.trim());

  function fechar() {
    setVersao("");
    setArquivo(null);
    setErro(null);
    onFechar();
  }

  async function enviar() {
    if (!arquivo || !versaoValida) return;
    setEnviando(true);
    setErro(null);
    try {
      await prepararPython(token, versao.trim(), arquivo);
      toast({ title: `Python ${versao.trim()} preparado`, description: "Falta assinar.", kind: "success" });
      onPronto();
      fechar();
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e));
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open={aberto} onClose={fechar} title="Preparar uma versão do Python"
      description="Envie o arquivo oficial; o Portal confere a versão sem executar nada, tira o que a máquina não usa e deixa pronto para assinar."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void enviar()} disabled={enviando || !arquivo || !versaoValida} data-testid="enviar-preparo">
          {enviando ? "Preparando…" : "Preparar"}
        </Button>
      </>}>
      <div className="space-y-4">
        <label className="block space-y-1">
          <span className="font-medium">Versão exata</span>
          <Input value={versao} onChange={(e) => setVersao(e.target.value)} placeholder="3.12.10" data-testid="versao-do-python" />
        </label>
        <label className="block space-y-1">
          <span className="font-medium">Arquivo</span>
          <input type="file" accept=".tar.gz,.tgz,application/gzip" data-testid="arquivo-do-python"
            onChange={(e) => setArquivo(e.target.files?.[0] ?? null)} className="block w-full text-sm" />
          <span className="block text-sm text-muted-foreground">
            O <span className="font-mono">cpython-&lt;versão&gt;+&lt;data&gt;-x86_64-pc-windows-msvc-install_only.tar.gz</span> do
            python-build-standalone. Depois confira o SHA-256 que a tela mostra com o do lançamento.
          </span>
        </label>
        {erro && <p className="text-destructive" role="alert" data-testid="erro-do-preparo">{erro}</p>}
      </div>
    </Modal>
  );
}

function AssinarVersaoDoPython({ versao, onFechar, onPronto }: { versao: VersaoDoPython | null; onFechar: () => void; onPronto: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [senha, setSenha] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  function fechar() {
    setSenha("");
    setErro(null);
    onFechar();
  }

  async function assinar() {
    if (!versao || !senha) return;
    setEnviando(true);
    setErro(null);
    try {
      await assinarPython(token, versao.versao, senha);
      toast({ title: `Python ${versao.versao} assinado`, description: "Pronto para as máquinas.", kind: "success" });
      onPronto();
      fechar();
    } catch (e) {
      setErro(e instanceof Error ? e.message : String(e));
    } finally {
      setSenha("");
      setEnviando(false);
    }
  }

  return (
    <Modal open={versao !== null} onClose={fechar} title={versao ? `Assinar o Python ${versao.versao}` : undefined}
      description="A senha abre a chave de conteúdo do Portal só para esta assinatura e não fica guardada."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void assinar()} disabled={enviando || !senha} data-testid="confirmar-assinatura-python">
          {enviando ? "Assinando…" : "Assinar"}
        </Button>
      </>}>
      <div className="space-y-3">
        {versao?.sha256 && <p className="break-all font-mono text-xs text-muted-foreground">SHA-256 do runtime.zip: {versao.sha256}</p>}
        <label className="block space-y-1">
          <span className="font-medium">Senha da chave de conteúdo</span>
          <Input type="password" autoComplete="off" value={senha} onChange={(e) => setSenha(e.target.value)}
            data-testid="senha-do-python" onKeyDown={(e) => { if (e.key === "Enter") void assinar(); }} />
        </label>
        {erro && <p className="text-destructive" role="alert" data-testid="erro-da-assinatura-python">{erro}</p>}
      </div>
    </Modal>
  );
}

function DescontinuarVersao({ versao, onFechar, onPronto }: { versao: VersaoDoPython | null; onFechar: () => void; onPronto: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);

  function fechar() {
    setMotivo("");
    onFechar();
  }

  async function confirmar() {
    if (!versao) return;
    setEnviando(true);
    try {
      await descontinuarPython(token, versao.versao, motivo);
      toast({ title: `Python ${versao.versao} descontinuado`, kind: "success" });
      onPronto();
      fechar();
    } catch (e) {
      toast({ title: "Não deu certo", description: e instanceof Error ? e.message : String(e), kind: "error" });
    } finally {
      setEnviando(false);
    }
  }

  const usam = versao?.automacoes.length ?? 0;
  return (
    <Modal open={versao !== null} onClose={fechar} title={versao ? `Descontinuar o Python ${versao.versao}` : undefined}
      description="Nenhuma máquina nova recebe esta versão; as que já têm continuam com ela. Dá para reativar depois."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant="destructive" onClick={() => void confirmar()} disabled={enviando} data-testid="confirmar-descontinuar">
          {enviando ? "Descontinuando…" : "Descontinuar"}
        </Button>
      </>}>
      <div className="space-y-3">
        {usam > 0 && (
          <p className="text-warning" data-testid="aviso-em-uso">
            {usam === 1 ? "1 versão de automação usa" : `${usam} versões de automação usam`} este Python: distribuir de novo para outra
            máquina vai parar na prévia até a automação pedir outra versão.
          </p>
        )}
        <label className="block space-y-1">
          <span className="font-medium">Motivo (opcional)</span>
          <Input value={motivo} onChange={(e) => setMotivo(e.target.value)} maxLength={300} placeholder="Ex.: trocado pelo 3.12.11" />
        </label>
      </div>
    </Modal>
  );
}
