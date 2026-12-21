import type { CSSProperties } from "react";

const MINIMO = 7;
const MAXIMO = 20;

/** CNPJ (com letras, no formato novo) ou CPF. */
const DOCUMENTO = /^(\d{11}|[0-9A-Z]{12}\d{2})$/;

/**
 * O código que vai ao lado do nome numa lista de itens. CNPJ e CPF não vão: basta o nome, e o código fica no `title`.
 * Código curto, como o da Domínio, vai. Item sem nome mostra sempre o código.
 */
export function codigoAoLado(item: { chave: string; rotulo?: string | null }): string | null {
  return item.rotulo && DOCUMENTO.test(item.chave) ? null : item.chave;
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
