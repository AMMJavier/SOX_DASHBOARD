// Piezas visuales compartidas del módulo Casos TAC Checkpoint.
import { CheckCircle2, Clock, Inbox } from "lucide-react";

// Estados del caso. hex = color de los gráficos (paleta validada para daltonismo);
// siempre van con texto e ícono, nunca solo color.
export const ESTADOS = {
  SIN_ATENDER: { label: "Sin atender", hex: "#ec4647", badge: "bg-red-100 text-red-700", icon: Inbox },
  EN_ATENCION: { label: "En atención", hex: "#f2a600", badge: "bg-amber-100 text-amber-800", icon: Clock },
  CERRADO: { label: "Cerrado", hex: "#00b894", badge: "bg-emerald-100 text-emerald-700", icon: CheckCircle2 },
};
export const ORDEN_ESTADOS = ["SIN_ATENDER", "EN_ATENCION", "CERRADO"];

export function EstadoBadge({ estado }) {
  const e = ESTADOS[estado];
  if (!e) return <span className="text-slate-300">—</span>;
  const Icon = e.icon;
  return (
    <span className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${e.badge}`}>
      <Icon size={12} />
      {e.label}
    </span>
  );
}

// Días de atención: en verde hasta 7, ámbar hasta 30 y rojo después (si sigue abierto).
export function SlaBadge({ dias, abierto }) {
  if (dias === null || dias === undefined) return <span className="text-slate-300">—</span>;
  const tono = !abierto ? "bg-slate-100 text-slate-700"
    : dias <= 7 ? "bg-emerald-100 text-emerald-700"
      : dias <= 30 ? "bg-amber-100 text-amber-800" : "bg-red-100 text-red-700";
  return (
    <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${tono}`}
      title={abierto ? "Días que lleva abierto" : "Días que tomó la atención"}>
      {dias} {dias === 1 ? "día" : "días"}{abierto ? " · abierto" : ""}
    </span>
  );
}

export function Kpi({ title, hint, value, icon: Icon, color, active, onClick }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      className={`flex w-full items-center gap-4 rounded-2xl border bg-white p-5 text-left shadow-sm transition ${
        active ? "border-emerald-500 ring-2 ring-emerald-200" : "border-slate-200"
      } ${onClick ? "hover:-translate-y-0.5 hover:shadow-md" : ""}`}
    >
      <div className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl text-white ${color}`}>
        <Icon size={24} />
      </div>
      <div>
        <p className="text-sm text-slate-500">{title}</p>
        <p className="text-2xl font-bold text-slate-900">{value ?? "—"}</p>
        {hint && <p className="text-xs text-slate-400">{hint}</p>}
      </div>
    </Tag>
  );
}

export function ErrorBox({ message }) {
  if (!message) return null;
  return <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{message}</div>;
}

// "2026-12-01" -> "01/12/2026"
export function fecha(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ""));
  return m ? `${m[3]}/${m[2]}/${m[1]}` : "";
}

export function tamanio(bytes) {
  const n = Number(bytes || 0);
  if (n >= 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(n / 1024))} KB`;
}

export const dias = (v) => (v === null || v === undefined ? "—" : `${Number(v).toLocaleString("es")} días`);
