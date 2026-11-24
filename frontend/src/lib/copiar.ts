/**
 * Copia texto para a área de transferência. O `navigator.clipboard` só existe em página segura
 * (HTTPS ou localhost); pelo IP da rede (http://192.168...) o navegador não oferece, e o botão
 * Copiar não fazia nada. Aí vale o caminho antigo: um textarea escondido e `execCommand("copy")`.
 * Devolve se copiou.
 */
export async function copiarTexto(texto: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(texto);
      return true;
    }
  } catch {
    // segue para o caminho antigo
  }
  try {
    const area = document.createElement("textarea");
    area.value = texto;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    area.setSelectionRange(0, texto.length);
    const ok = document.execCommand("copy");
    document.body.removeChild(area);
    return ok;
  } catch {
    return false;
  }
}
