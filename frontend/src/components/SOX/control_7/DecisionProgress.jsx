/**
 * Gráficos de avance del Control 7 (VPN externas e internas) segmentados por decisión.
 * Confirmadas = Mantener + Eliminar + Cesante; pendientes = Reportadas (Otro / No pertenece a mi área)
 * + Sin respuesta. Cada fuente debe traer: total, confirmed, mantener, eliminadas, cesantes, reportadas.
 */
export const SEGMENTS = [
  { key: "mantener", label: "Mantener", short: "mantener", color: "bg-green-600", hex: "#16a34a" },
  { key: "eliminadas", label: "Eliminar", short: "eliminar", color: "bg-red-600", hex: "#dc2626" },
  { key: "cesantes", label: "Cesante", short: "cesante", color: "bg-violet-600", hex: "#7c3aed" },
  { key: "reportadas", label: "Reportadas (Otro / No pertenece a mi área)", short: "reportadas", color: "bg-blue-500", hex: "#3b82f6" },
  { key: "sin_respuesta", label: "Sin respuesta", short: "sin respuesta", color: "bg-amber-500", hex: "#f59e0b" },
];

/** Valores de cada segmento; "sin respuesta" es lo pendiente que no está reportado. */
export function breakdown(source) {
  const value = (key) => Number(source?.[key] || 0);
  const pending = value("total") - value("confirmed");
  return SEGMENTS.map((s) => ({
    ...s,
    value: s.key === "sin_respuesta" ? Math.max(0, pending - value("reportadas")) : value(s.key),
  }));
}

function donut(slices) {
  const sum = slices.reduce((acc, s) => acc + s.value, 0);
  if (!sum) return "#e2e8f0";
  let start = 0;
  return `conic-gradient(${slices.map((s) => {
    const end = start + (s.value / sum) * 100;
    const stop = `${s.hex} ${start}% ${end}%`;
    start = end;
    return stop;
  }).join(", ")})`;
}

function LegendGroup({ label, value, items }) {
  return (
    <div className="mb-4 last:mb-0">
      <div className="flex justify-between border-b border-slate-200 pb-1.5 font-bold"><span>{label}</span><span>{value}</span></div>
      {items.map((s) => (
        <div key={s.key} className="flex items-center justify-between py-1 pl-2">
          <span className="flex items-center gap-2"><span className={`h-3 w-3 shrink-0 rounded-sm ${s.color}`}/>{s.label}</span>
          <span className="font-semibold">{s.value}</span>
        </div>
      ))}
    </div>
  );
}

/** Tarjeta "Avance General de Validación": dona por decisión, leyenda agrupada y avisos. */
export function OverallProgressCard({ kpis, total, percent }) {
  const slices = breakdown({ ...kpis, total: (kpis.confirmed || 0) + (kpis.pending || 0) });
  return (
    <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
      <h3 className="text-lg font-bold">Avance General de Validación</h3>
      <div className="mt-6 flex flex-wrap items-center gap-8">
        <div className="flex h-56 w-56 shrink-0 items-center justify-center rounded-full" style={{ background: donut(slices) }}>
          <div className="flex h-36 w-36 flex-col items-center justify-center rounded-full bg-white">
            <span className="text-4xl font-bold">{percent}%</span>
            <span className="text-sm text-slate-500">{kpis.confirmed || 0} de {total}</span>
          </div>
        </div>
        <div className="min-w-[16rem] flex-1 text-sm">
          <LegendGroup label="Confirmadas" value={kpis.confirmed || 0} items={slices.slice(0, 3)}/>
          <LegendGroup label="Pendientes" value={kpis.pending || 0} items={slices.slice(3)}/>
        </div>
      </div>
      <div className="mt-5 flex flex-wrap gap-2 text-xs font-semibold">
        <span className={`rounded-lg px-3 py-1 ${kpis.expired ? "bg-red-100 text-red-800" : "bg-slate-100 text-slate-600"}`}>Vencidos {kpis.expired || 0}</span>
        <span className={`rounded-lg px-3 py-1 ${kpis.no_owner ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-600"}`}>Sin responsable {kpis.no_owner || 0}</span>
      </div>
    </div>
  );
}

/** Fila de "Avance por Responsable": barra apilada por decisión (lo gris falta responder) y detalle. */
export function ResponsibleProgress({ item }) {
  const total = Number(item.total || 0);
  const confirmed = Number(item.confirmed || 0);
  const percent = total ? Math.round((confirmed / total) * 100) : 0;
  const parts = breakdown(item);
  return (
    <div>
      <div className="mb-2 flex justify-between gap-3 text-sm">
        <span>{item.manager}</span>
        <b className="whitespace-nowrap">{percent}% ({confirmed} / {total})</b>
      </div>
      <div className="flex h-2 overflow-hidden rounded-full bg-slate-200">
        {total > 0 && parts.filter((p) => p.key !== "sin_respuesta" && p.value > 0).map((p) =>
          <div key={p.key} className={p.color} style={{ width: `${(p.value / total) * 100}%` }} title={`${p.label}: ${p.value}`}/>)}
      </div>
      <p className="mt-1 text-xs text-slate-500">{parts.filter((p) => p.value > 0).map((p) => `${p.value} ${p.short}`).join(" · ") || "Sin respuestas"}</p>
    </div>
  );
}

/** Leyenda de colores al pie de "Avance por Responsable". */
export function SegmentLegend() {
  return (
    <div className="flex flex-wrap gap-x-4 gap-y-1 border-t border-slate-100 pt-3 text-xs text-slate-500">
      {SEGMENTS.map((s) => <span key={s.key} className="flex items-center gap-1.5">
        <span className={`h-2.5 w-2.5 rounded-sm ${s.key === "sin_respuesta" ? "bg-slate-200" : s.color}`}/>{s.label}</span>)}
    </div>
  );
}
