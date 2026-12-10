import { AlertOctagon, HelpCircle, ShieldCheck, ShieldHalf } from "lucide-react";

import { formatDateTime } from "../../utils/dateTime";

// Semáforo de CVEs (4 estados). El estado viene del registro original y solo cambia desde
// el detalle con motivo; aquí solo se representa (texto + color + icono, nunca solo color).
export const ESTADOS_CVE = {
  PENDIENTE: { label: "Pendiente", className: "bg-red-100 text-red-800", dot: "bg-red-600", hex: "#dc2626", icon: AlertOctagon,
    why: "Requiere atención y no tiene mitigación aplicada." },
  EN_VALIDACION: { label: "En validación", className: "bg-orange-100 text-orange-800", dot: "bg-orange-500", hex: "#ea580c", icon: HelpCircle,
    why: "Todavía se está verificando la aplicabilidad o el tratamiento." },
  MITIGADO_TEMPORAL: { label: "Mitigado temporalmente", className: "bg-yellow-100 text-yellow-800", dot: "bg-yellow-500", hex: "#eab308", icon: ShieldHalf,
    why: "Tiene una mitigación temporal; falta la corrección definitiva." },
  MITIGADO: { label: "Mitigado", className: "bg-green-100 text-green-800", dot: "bg-green-600", hex: "#16a34a", icon: ShieldCheck,
    why: "Mitigado según el registro original o un cambio documentado." },
};

// Orden de tarjetas y gráficos: rojo, naranja, amarillo, verde.
export const ORDEN_ESTADOS = ["PENDIENTE", "EN_VALIDACION", "MITIGADO_TEMPORAL", "MITIGADO"];

export const CORRELACIONES = {
  CONFIRMADA: { label: "Confirmada", className: "bg-emerald-50 text-emerald-700 ring-emerald-200" },
  POSIBLE: { label: "Posible", className: "bg-sky-50 text-sky-700 ring-sky-200" },
  PENDIENTE: { label: "Pendiente", className: "bg-slate-50 text-slate-600 ring-slate-200" },
  SIN_DATOS: { label: "Sin datos", className: "bg-slate-50 text-slate-600 ring-slate-200" },
  INCONSISTENTE: { label: "Inconsistente", className: "bg-rose-50 text-rose-700 ring-rose-200" },
  NO_APLICA: { label: "No aplica", className: "bg-slate-50 text-slate-600 ring-slate-200" },
};

export const APLICABILIDADES = { PENDIENTE: "Pendiente", APLICABLE: "Aplicable", NO_APLICA: "No aplica" };

export function EstadoCveBadge({ fila }) {
  const x = ESTADOS_CVE[fila.estado] ?? ESTADOS_CVE.EN_VALIDACION;
  const Icon = x.icon;
  const tooltip = [
    x.why,
    fila.estado_reportado ? `Estado en el registro original: ${fila.estado_reportado}.` : "",
    fila.verificado_en ? `Último cambio manual: ${formatDateTime(fila.verificado_en)} por ${fila.verificado_por ?? "—"}.` : "",
  ].filter(Boolean).join(" ");
  return (
    <span title={tooltip} className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${x.className}`}>
      <span className={`h-2 w-2 rounded-full ${x.dot}`} aria-hidden="true" />
      <Icon size={13} aria-hidden="true" /> {x.label}
    </span>
  );
}

// Severidad del CVE: Crítica en rojo, Alta naranja, Media amarillo, Baja verde.
const CRITICIDADES = {
  critica: "bg-red-600 text-white",
  alta: "bg-orange-500 text-white",
  media: "bg-yellow-300 text-yellow-950",
  baja: "bg-green-600 text-white",
};
const sinTildes = (v) => String(v || "").normalize("NFD").replace(/[̀-ͯ]/g, "").trim().toLowerCase();

export function CriticidadBadge({ value, cvss }) {
  if (!value && cvss == null) return null;
  const cls = CRITICIDADES[sinTildes(value)] ?? "bg-slate-200 text-slate-700";
  return (
    <span title={cvss != null ? `CVSS ${cvss}` : undefined}
      className={`inline-flex whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-bold uppercase tracking-wide ${cls}`}>
      {value || "Sin severidad"}{cvss != null ? ` · ${cvss}` : ""}
    </span>
  );
}

export function CorrelacionBadge({ value }) {
  const x = CORRELACIONES[value] ?? CORRELACIONES.PENDIENTE;
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ring-1 ${x.className}`}>{x.label}</span>;
}
