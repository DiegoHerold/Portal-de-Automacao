/*
 * Campo mês/ano (MM/AAAA), como a competência: atalhos para preencher rápido.
 * O Portal confere de novo ao gravar (catalog/domain/formulario.py).
 */

const NOMES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho", "Agosto", "Setembro", "Outubro",
  "Novembro", "Dezembro"];

const doMes = (mes: number, ano: number) => `${String(mes).padStart(2, "0")}/${ano}`;

/** O mês anterior ao de hoje: a competência mais comum. */
export function mesAnterior(hoje = new Date()): string {
  const d = new Date(hoje.getFullYear(), hoje.getMonth() - 1, 1);
  return doMes(d.getMonth() + 1, d.getFullYear());
}

/** Do mês de hoje para trás. */
export function mesesRecentes(hoje = new Date(), quantos = 24): { valor: string; nome: string }[] {
  return Array.from({ length: quantos }, (_, i) => {
    const d = new Date(hoje.getFullYear(), hoje.getMonth() - i, 1);
    return { valor: doMes(d.getMonth() + 1, d.getFullYear()), nome: `${NOMES[d.getMonth()]} de ${d.getFullYear()}` };
  });
}

/** Enquanto digita: só números, a barra entra sozinha ("112026" → "11/2026"; "3" → "03/"). */
export function mascarar(texto: string): string {
  const umDigito = texto.match(/^(\d)\/(\d*)$/);
  if (umDigito) return `0${umDigito[1]}/${umDigito[2].slice(0, 4)}`;
  const digitos = texto.replace(/\D/g, "").slice(0, 6);
  if (!digitos) return "";
  if (digitos.length === 1) return Number(digitos) > 1 ? `0${digitos}/` : digitos;
  if (digitos.length === 2) return texto.trim().endsWith("/") ? `${digitos}/` : digitos;
  return `${digitos.slice(0, 2)}/${digitos.slice(2)}`;
}

/** Ao sair do campo: "11" → "11/2026" (o ano do mês mais recente); "12026" → "01/2026"; "11/26" → "11/2026". */
export function completar(texto: string, hoje = new Date()): string {
  const limpo = texto.trim();
  const digitos = limpo.replace(/\D/g, "");
  const so = limpo.match(/^(\d{1,2})\/?$/);
  if (so) {
    const mes = Number(so[1]);
    if (mes < 1 || mes > 12) return limpo;
    const ano = mes > hoje.getMonth() + 1 ? hoje.getFullYear() - 1 : hoje.getFullYear();
    return doMes(mes, ano);
  }
  const curto = limpo.match(/^(\d{1,2})\/(\d{2})$/);
  if (curto) return doMes(Number(curto[1]), 2000 + Number(curto[2]));
  if (/^\d{5}$/.test(digitos) && !limpo.includes("/")) return doMes(Number(digitos[0]), Number(digitos.slice(1)));
  if (/^\d{2}\/\d{3}$/.test(limpo) && Number(digitos[0]) >= 1) {
    // Digitou "12026" e a máscara mostrou "12/026": era 01/2026.
    return doMes(Number(digitos[0]), Number(digitos.slice(1)));
  }
  return limpo;
}
