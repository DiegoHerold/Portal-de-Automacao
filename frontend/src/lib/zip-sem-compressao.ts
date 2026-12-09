/*
 * ZIP sem compressão (STORE) montado no navegador (Publicar automação, 09/12/2026).
 *
 * A pasta local vai ao Portal como um ZIP com exatamente os arquivos que o relatório aprovou. O ZIP é determinístico:
 * os caminhos em ordem, a data fixa 01/01/1980 00:00, nomes em UTF-8 (bit 11) e nenhum campo extra. Escolher a mesma
 * pasta de novo dá o mesmo ZIP e o mesmo SHA-256, e o envio continua de onde parou.
 *
 * Nada é lido inteiro na memória para montar: o ZIP é um Blob feito de cabeçalhos e dos próprios arquivos. Só o
 * CRC-32 (de cada arquivo) e o SHA-256 (do ZIP inteiro) leem os bytes.
 */

export type EntradaDoZip = { caminho: string; arquivo: Blob };
export type ZipMontado = { blob: Blob; tamanho: number; arquivos: number };

const ASSINATURA_LOCAL = 0x04034b50;
const ASSINATURA_CENTRAL = 0x02014b50;
const ASSINATURA_FIM = 0x06054b50;
const VERSAO = 20;
const NOMES_EM_UTF8 = 0x0800;
const HORA_DOS = 0; // 00:00:00
const DATA_DOS = (0 << 9) | (1 << 5) | 1; // 1980-01-01
const LIMITE_32 = 0xffffffff;
const LIMITE_DE_ENTRADAS = 0xffff;
const PEDACO = 4 * 1024 * 1024;

const TABELA_CRC = (() => {
  const tabela = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    tabela[n] = c >>> 0;
  }
  return tabela;
})();

/** CRC-32 (o do ZIP). ``anterior`` continua uma conta já começada: crc32(b, crc32(a)) === crc32(a + b). */
export function crc32(dados: Uint8Array, anterior = 0): number {
  let c = (anterior ^ LIMITE_32) >>> 0;
  for (let i = 0; i < dados.length; i += 1) c = TABELA_CRC[(c ^ dados[i]) & 0xff] ^ (c >>> 8);
  return (c ^ LIMITE_32) >>> 0;
}

function emOrdem(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

async function crcDoArquivo(entrada: EntradaDoZip): Promise<number> {
  let crc = 0;
  let lidos = 0;
  try {
    for (let inicio = 0; inicio < entrada.arquivo.size; inicio += PEDACO) {
      const pedaco = new Uint8Array(await entrada.arquivo.slice(inicio, inicio + PEDACO).arrayBuffer());
      crc = crc32(pedaco, crc);
      lidos += pedaco.length;
    }
  } catch {
    throw new Error(`Não deu para ler ${entrada.caminho}: o arquivo mudou ou saiu da pasta. Escolha a pasta de novo.`);
  }
  if (lidos !== entrada.arquivo.size) throw new Error(`${entrada.caminho} mudou de tamanho durante a leitura. Escolha a pasta de novo.`);
  return crc;
}

/**
 * Monta o ZIP (sem compressão) com as entradas em ordem de caminho. ``aoConferir`` conta os arquivos já lidos
 * para o CRC-32.
 */
export async function montarZip(entradas: EntradaDoZip[], aoConferir?: (feitos: number, total: number) => void): Promise<ZipMontado> {
  const ordenadas = [...entradas].sort((a, b) => emOrdem(a.caminho, b.caminho));
  if (ordenadas.length > LIMITE_DE_ENTRADAS) throw new Error("Arquivos demais para um pacote.");
  const codificador = new TextEncoder();
  const partes: BlobPart[] = [];
  const centrais: Uint8Array<ArrayBuffer>[] = [];
  let posicao = 0;
  for (let i = 0; i < ordenadas.length; i += 1) {
    const entrada = ordenadas[i];
    const nome = codificador.encode(entrada.caminho);
    const tamanho = entrada.arquivo.size;
    const crc = await crcDoArquivo(entrada);
    aoConferir?.(i + 1, ordenadas.length);
    if (tamanho > LIMITE_32 || posicao > LIMITE_32) throw new Error("O pacote passa de 4 GB.");

    const local = new Uint8Array(30 + nome.length);
    const l = new DataView(local.buffer);
    l.setUint32(0, ASSINATURA_LOCAL, true);
    l.setUint16(4, VERSAO, true);
    l.setUint16(6, NOMES_EM_UTF8, true);
    l.setUint16(8, 0, true); // STORE
    l.setUint16(10, HORA_DOS, true);
    l.setUint16(12, DATA_DOS, true);
    l.setUint32(14, crc, true);
    l.setUint32(18, tamanho, true);
    l.setUint32(22, tamanho, true);
    l.setUint16(26, nome.length, true);
    l.setUint16(28, 0, true);
    local.set(nome, 30);

    const central = new Uint8Array(46 + nome.length);
    const c = new DataView(central.buffer);
    c.setUint32(0, ASSINATURA_CENTRAL, true);
    c.setUint16(4, VERSAO, true); // feito por: MS-DOS (atributos externos zerados)
    c.setUint16(6, VERSAO, true);
    c.setUint16(8, NOMES_EM_UTF8, true);
    c.setUint16(10, 0, true);
    c.setUint16(12, HORA_DOS, true);
    c.setUint16(14, DATA_DOS, true);
    c.setUint32(16, crc, true);
    c.setUint32(20, tamanho, true);
    c.setUint32(24, tamanho, true);
    c.setUint16(28, nome.length, true);
    // 30: extra, 32: comentário, 34: disco, 36: atributos internos, 38: atributos externos (todos zero)
    c.setUint32(42, posicao, true);
    central.set(nome, 46);

    partes.push(local, entrada.arquivo);
    centrais.push(central);
    posicao += local.length + tamanho;
  }
  const inicioCentral = posicao;
  const tamanhoCentral = centrais.reduce((soma, c) => soma + c.length, 0);
  if (inicioCentral > LIMITE_32 || inicioCentral + tamanhoCentral > LIMITE_32) throw new Error("O pacote passa de 4 GB.");
  const fim = new Uint8Array(22);
  const f = new DataView(fim.buffer);
  f.setUint32(0, ASSINATURA_FIM, true);
  f.setUint16(8, ordenadas.length, true);
  f.setUint16(10, ordenadas.length, true);
  f.setUint32(12, tamanhoCentral, true);
  f.setUint32(16, inicioCentral, true);
  const blob = new Blob([...partes, ...centrais, fim], { type: "application/zip" });
  return { blob, tamanho: blob.size, arquivos: ordenadas.length };
}

// -- SHA-256 ----------------------------------------------------------------------------------------------------------

function hex(bytes: Uint8Array): string {
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/**
 * SHA-256 de um Blob. Usa o ``crypto.subtle`` do navegador; sem ele (Portal aberto por ``http://`` e IP, fora de um
 * contexto seguro), calcula aqui mesmo, em pedaços.
 */
export async function sha256DoBlob(blob: Blob, aoLer?: (lidos: number, total: number) => void): Promise<string> {
  const sutil = typeof globalThis.crypto !== "undefined" ? globalThis.crypto.subtle : undefined;
  if (sutil) {
    const resumo = await sutil.digest("SHA-256", await blob.arrayBuffer());
    aoLer?.(blob.size, blob.size);
    return hex(new Uint8Array(resumo));
  }
  const conta = new Sha256();
  for (let inicio = 0; inicio < blob.size; inicio += PEDACO) {
    conta.update(new Uint8Array(await blob.slice(inicio, inicio + PEDACO).arrayBuffer()));
    aoLer?.(Math.min(inicio + PEDACO, blob.size), blob.size);
  }
  return conta.hex();
}

const K = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotr(x: number, n: number): number {
  return (x >>> n) | (x << (32 - n));
}

/** SHA-256 incremental (FIPS 180-4), para quando o navegador não oferece o ``crypto.subtle``. */
export class Sha256 {
  private readonly h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
  private readonly bloco = new Uint8Array(64);
  private readonly w = new Uint32Array(64);
  private noBloco = 0;
  private total = 0;

  update(dados: Uint8Array): this {
    let i = 0;
    this.total += dados.length;
    if (this.noBloco > 0) {
      const n = Math.min(64 - this.noBloco, dados.length);
      this.bloco.set(dados.subarray(0, n), this.noBloco);
      this.noBloco += n;
      i = n;
      if (this.noBloco === 64) {
        this.processar(this.bloco, 0);
        this.noBloco = 0;
      }
    }
    for (; i + 64 <= dados.length; i += 64) this.processar(dados, i);
    if (i < dados.length) {
      this.bloco.set(dados.subarray(i), 0);
      this.noBloco = dados.length - i;
    }
    return this;
  }

  hex(): string {
    const bits = this.total * 8;
    const preencher = (this.noBloco < 56 ? 56 : 120) - this.noBloco;
    const fim = new Uint8Array(preencher + 8);
    fim[0] = 0x80;
    const v = new DataView(fim.buffer);
    v.setUint32(preencher, Math.floor(bits / 0x100000000));
    v.setUint32(preencher + 4, bits >>> 0);
    this.update(fim);
    const saida = new Uint8Array(32);
    const s = new DataView(saida.buffer);
    for (let i = 0; i < 8; i += 1) s.setUint32(i * 4, this.h[i]);
    return hex(saida);
  }

  private processar(d: Uint8Array, inicio: number): void {
    const w = this.w;
    for (let t = 0; t < 16; t += 1) {
      const p = inicio + t * 4;
      w[t] = ((d[p] << 24) | (d[p + 1] << 16) | (d[p + 2] << 8) | d[p + 3]) >>> 0;
    }
    for (let t = 16; t < 64; t += 1) {
      const x = w[t - 15];
      const y = w[t - 2];
      const s0 = rotr(x, 7) ^ rotr(x, 18) ^ (x >>> 3);
      const s1 = rotr(y, 17) ^ rotr(y, 19) ^ (y >>> 10);
      w[t] = (w[t - 16] + s0 + w[t - 7] + s1) >>> 0;
    }
    let [a, b, c, d0, e, f, g, h] = this.h;
    for (let t = 0; t < 64; t += 1) {
      const t1 = (h + (rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25)) + ((e & f) ^ (~e & g)) + K[t] + w[t]) >>> 0;
      const t2 = ((rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      h = g;
      g = f;
      f = e;
      e = (d0 + t1) >>> 0;
      d0 = c;
      c = b;
      b = a;
      a = (t1 + t2) >>> 0;
    }
    this.h[0] += a;
    this.h[1] += b;
    this.h[2] += c;
    this.h[3] += d0;
    this.h[4] += e;
    this.h[5] += f;
    this.h[6] += g;
    this.h[7] += h;
  }
}
