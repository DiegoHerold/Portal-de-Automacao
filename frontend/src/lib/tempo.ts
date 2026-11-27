/** "agora", "há 12 min", "há 3 h", "ontem", "há 5 dias" ou a data. */
export function haQuanto(iso: string | null | undefined, agora: Date = new Date()): string {
  if (!iso) return "—";
  const minutos = Math.round((agora.getTime() - new Date(iso).getTime()) / 60000);
  if (minutos < 1) return "agora";
  if (minutos < 60) return `há ${minutos} min`;
  const horas = Math.floor(minutos / 60);
  if (horas < 24) return `há ${horas} h`;
  const dias = Math.floor(horas / 24);
  if (dias === 1) return "ontem";
  if (dias < 60) return `há ${dias} dias`;
  return new Date(iso).toLocaleDateString("pt-BR");
}

/** O contrário de ``haQuanto``: "em 12 min", "em 3 h", "amanhã", "em 6 dias" ou "já passou". */
export function daquiA(iso: string | null | undefined, agora: Date = new Date()): string {
  if (!iso) return "—";
  const minutos = Math.round((new Date(iso).getTime() - agora.getTime()) / 60000);
  if (Number.isNaN(minutos)) return "—";
  if (minutos < 1) return "já passou";
  if (minutos < 60) return `em ${minutos} min`;
  const horas = Math.floor(minutos / 60);
  if (horas < 24) return `em ${horas} h`;
  const dias = Math.round(horas / 24);
  return dias === 1 ? "amanhã" : `em ${dias} dias`;
}
