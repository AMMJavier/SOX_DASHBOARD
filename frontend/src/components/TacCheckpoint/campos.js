// Campos de la matriz "Seguimiento de casos Check Point": nombres, tipos y formato.
// Mismo orden y encabezados que el Excel de seguimiento (así el Excel exportado se puede volver a cargar).

export const SEVERIDADES = {
  CRITICA: { label: "Crítica", badge: "bg-red-100 text-red-700" },
  ALTA: { label: "Alta", badge: "bg-orange-100 text-orange-800" },
  MEDIA: { label: "Media", badge: "bg-amber-100 text-amber-800" },
  BAJA: { label: "Baja", badge: "bg-slate-100 text-slate-700" },
};
export const ORDEN_SEVERIDADES = ["CRITICA", "ALTA", "MEDIA", "BAJA"];

// Entidad que atiende el caso. El número de requerimiento no se repite dentro de una entidad.
export const ENTIDADES = {
  CHECK_POINT: { label: "Check Point", badge: "bg-pink-50 text-pink-700 ring-1 ring-pink-200" },
  EBTEL: { label: "Ebtel", badge: "bg-sky-50 text-sky-700 ring-1 ring-sky-200" },
};
export const ORDEN_ENTIDADES = ["CHECK_POINT", "EBTEL"];

// tipo: texto | largo | fecha | fechaHora | numero | severidad | calculado
export const COLUMNAS_SEGUIMIENTO = [
  { key: "numero_requerimiento", label: "N.º caso", tipo: "texto", ancho: 18 },
  { key: "asunto", label: "Subject", tipo: "largo", ancho: 35 },
  { key: "descripcion", label: "Descripción del incidente", tipo: "largo", ancho: 40 },
  { key: "fecha_apertura", label: "Fecha apertura", tipo: "fechaHora", ancho: 17 },
  { key: "sla_dias", label: "Días abierto", tipo: "calculado", ancho: 12 },
  { key: "severidad", label: "Severidad", tipo: "severidad", ancho: 11 },
  { key: "estado_detalle", label: "Estado", tipo: "texto", ancho: 22 },
  { key: "motivo_abierto", label: "Motivo sigue abierto", tipo: "largo", ancho: 35 },
  { key: "fecha_primera_respuesta", label: "Fecha primera respuesta", tipo: "fechaHora", ancho: 17 },
  { key: "tiempo_primera_respuesta_h", label: "Tiempo primera respuesta (h)", tipo: "calculado", ancho: 14 },
  { key: "compromiso_respuesta_horas", label: "Compromiso respuesta (h)", tipo: "numero", ancho: 14 },
  { key: "cumplimiento_respuesta", label: "Cumplimiento respuesta", tipo: "calculado", ancho: 15 },
  { key: "fecha_ultima_actualizacion", label: "Fecha última actualización", tipo: "fechaHora", ancho: 17 },
  { key: "dias_sin_actualizacion", label: "Días sin actualización", tipo: "calculado", ancho: 13 },
  { key: "acciones_realizadas", label: "Acciones realizadas", tipo: "largo", ancho: 40 },
  { key: "acciones_pendientes", label: "Acciones pendientes", tipo: "largo", ancho: 40 },
  { key: "responsable_siguiente", label: "Responsable siguiente acción", tipo: "texto", ancho: 25 },
  { key: "proximo_seguimiento", label: "Próximo seguimiento", tipo: "fecha", ancho: 14 },
  { key: "fecha_estimada_solucion", label: "Fecha estimada solución", tipo: "fecha", ancho: 14 },
  { key: "fecha_finalizacion", label: "Fecha resolución real", tipo: "fecha", ancho: 14 },
  { key: "tiempo_resolucion_dias", label: "Tiempo resolución (días)", tipo: "calculado", ancho: 13 },
  { key: "compromiso_resolucion_dias", label: "Compromiso resolución (días)", tipo: "numero", ancho: 14 },
  { key: "cumplimiento_resolucion", label: "Cumplimiento resolución", tipo: "calculado", ancho: 15 },
  { key: "impacto_operativo", label: "Impacto operativo", tipo: "largo", ancho: 40 },
  { key: "mitigacion_temporal", label: "Mitigación temporal", tipo: "largo", ancho: 40 },
  { key: "escalamiento", label: "Escalamiento", tipo: "largo", ancho: 35 },
  { key: "comentario", label: "Observaciones / fuente /Compromiso proveedor", tipo: "largo", ancho: 45 },
];

// Nombre legible de cada campo (historial, vista previa de cargas).
export const CAMPOS = {
  ...Object.fromEntries(COLUMNAS_SEGUIMIENTO.map((c) => [c.key, c.label])),
  numero_requerimiento: "N.º caso",
  entidad: "Entidad",
  estado_detalle: "Estado en la entidad",
  fecha_ingreso: "Fecha de ingreso",
  fecha_finalizacion: "Fecha resolución real",
  estado: "Estado del caso",
  solicitante: "Solicitante",
  comentario: "Observaciones",
  evidencia: "Evidencia",
};

// "2026-03-19T13:32:00" -> "19/03/2026 13:32"
export function fechaHora(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(String(value || ""));
  if (!m) return "";
  return m[4] ? `${m[3]}/${m[2]}/${m[1]} ${m[4]}:${m[5]}` : `${m[3]}/${m[2]}/${m[1]}`;
}

export const CUMPLIMIENTO_CSS = {
  Cumple: "bg-emerald-100 text-emerald-700",
  "Fuera de plazo": "bg-red-100 text-red-700",
  "En curso": "bg-blue-100 text-blue-700",
};
