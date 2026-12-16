/**
 * Memória da sessão (16/12/2026): a última resposta de cada endereço da API, só na memória desta aba.
 *
 * Voltar a uma tela mostra na hora o que ela tinha, enquanto a resposta nova chega por trás (o `useApi` atualiza
 * sozinho). Dois componentes pedindo o mesmo endereço ao mesmo tempo esperam o mesmo pedido. Nada vai para
 * `localStorage`, `sessionStorage` ou disco, e sair do Portal (ou a sessão vencer) apaga tudo: `esquecerTudo()`.
 */

type Guardado = { valor: unknown; em: number };

const MAXIMO = 300;
const guardados = new Map<string, Guardado>();
const emAndamento = new Map<string, Promise<unknown>>();
// Cada `esquecerTudo` começa uma geração nova: resposta de um pedido da sessão anterior não volta para a memória.
let geracao = 0;

export function daMemoria<T>(chave: string | null | undefined): T | undefined {
  if (!chave) return undefined;
  return guardados.get(chave)?.valor as T | undefined;
}

export function guardar(chave: string, valor: unknown): void {
  guardados.delete(chave);
  guardados.set(chave, { valor, em: Date.now() });
  while (guardados.size > MAXIMO) {
    const maisVelha = guardados.keys().next().value;
    if (maisVelha === undefined) break;
    guardados.delete(maisVelha);
  }
}

/** Faz o pedido uma vez só por chave, mesmo pedido por vários ao mesmo tempo, e guarda a resposta. */
export function buscarUmaVez<T>(chave: string, buscar: () => Promise<T>): Promise<T> {
  const andando = emAndamento.get(chave);
  if (andando) return andando as Promise<T>;
  const minha = geracao;
  const pedido = buscar()
    .then((valor) => {
      if (minha === geracao) guardar(chave, valor);
      return valor;
    })
    .finally(() => {
      if (emAndamento.get(chave) === pedido) emAndamento.delete(chave);
    });
  emAndamento.set(chave, pedido);
  return pedido;
}

/** Apaga o que começa por `prefixo` (ex.: depois de publicar, a lista de automações). */
export function esquecer(prefixo: string): void {
  for (const chave of [...guardados.keys()]) if (chave.startsWith(prefixo)) guardados.delete(chave);
}

export function esquecerTudo(): void {
  geracao += 1;
  guardados.clear();
  emAndamento.clear();
}
