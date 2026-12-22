/** Texto corto del resultado de la correlación automática CVE ↔ inventario que devuelve el backend. */
export function textoCorrelacion(c) {
  if (!c) return "";
  if (c.error) return c.error;
  const nuevos = c.nuevos ?? 0;
  const actualizados = c.actualizados ?? 0;
  const retirados = c.retirados ?? 0;
  if (!nuevos && !actualizados && !retirados) return "No coincide con ningún CVE registrado.";
  const partes = [];
  if (nuevos) partes.push(`${nuevos} vínculo(s) nuevo(s) equipo-CVE (${c.en_rango ?? 0} afectado(s), ${c.por_validar ?? 0} por confirmar, ${c.no_afectados ?? 0} no afectado(s))`);
  if (actualizados) partes.push(`${actualizados} actualizado(s)`);
  if (retirados) partes.push(`${retirados} retirado(s) porque el equipo ya no tiene el producto`);
  return `Correlación con CVEs en ${c.cves ?? 0} CVE(s): ${partes.join("; ")}.`;
}
