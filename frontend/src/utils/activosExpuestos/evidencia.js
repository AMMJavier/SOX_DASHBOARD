// Qué etiqueta sugiere el comentario de una evidencia. Solo reconoce lo que descarta la vulnerabilidad;
// ante la duda («falta validar», «no hay información»…) el equipo sigue por confirmar.
const DUDA = /\?|\b(por|falta|pendiente|pendientes|hay que|se debe|debe) (de )?(confirmar|validar|revisar|verificar)|\b(aun|todavia) no\b|\bno (esta|se ha|ha sido) (confirmad|validad|verificad)|\bno (se sabe|sabemos|es seguro)|\bno (tenemos|hay|existe|existen|tiene|se tiene|se encontro) (\w+ )?(datos?|informacion|confirmacion|certeza|evidencias?)\b|\bsi (esta|es|son|estan) (o no )?(afectad|vulnerable)/;
const DESCARTA = [
  /\bno (se encuentra |se encuentran |esta |estan |es |son |resulta |se ve |se ven )?(afectad|vulnerable|comprometid)/,
  /\bno (tiene|tienen|presenta|presentan|posee|contiene|registra|existe|existen|hay|se detecta|se detectan|se evidencia|se evidencian|se encuentra|se encuentran)( \w+){0,3} (vulnerabilidad|vulnerabilidades|cve|afectacion)\b/,
  /\b(cve|vulnerabilidad) no (le |les |lo |los |la |las )?(afecta|aplica)/,
  /\bno (le |les |lo |los |la |las )?(afecta|aplica)\b/,
  /\bsin (vulnerabilidad|vulnerabilidades|afectacion)\b/,
  /^no (tiene|presenta)\.?$/,
];

export function resultadoSugerido(comentario) {
  const t = String(comentario ?? "").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/\s+/g, " ").trim();
  return !DUDA.test(t) && DESCARTA.some((r) => r.test(t)) ? "NO_AFECTADO" : "POR_CONFIRMAR";
}
