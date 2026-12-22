import type { CSSProperties } from "react";

const MINIMO = 7;
const MAXIMO = 20;

/**
 * Listas mostram apenas o rótulo do item. A chave permanece interna para seleção e execução.
 * Sem rótulo, a chave é o único valor exibido.
 */
export function codigoAoLado(item: { chave: string; rotulo?: string | null }): string | null {
  return item.rotulo?.trim() ? null : item.chave;
}

/**
 * A largura da coluna do código numa lista de itens: a do código mais longo da lista, para os nomes ficarem alinhados
 * sem o código passar por cima deles (na Domínio são 4 ou 5 dígitos; CNPJ e CPF não contam, porque não aparecem).
 * É largura mínima: um código além do limite empurra só o nome da linha dele. Os 2px cobrem o arredondamento do `ch`.
 */
export function colunaDoCodigo(itens: ReadonlyArray<{ chave: string; rotulo?: string | null }>): CSSProperties {
  const maior = itens.reduce((n, i) => Math.max(n, codigoAoLado(i)?.length ?? 0), 0);
  return { minWidth: `calc(${Math.min(MAXIMO, Math.max(MINIMO, maior))}ch + 2px)` };
}
