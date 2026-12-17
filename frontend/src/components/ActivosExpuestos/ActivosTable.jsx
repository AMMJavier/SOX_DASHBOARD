import { MultiLine, WafBadge } from "./ui";
import ScrollX from "../common/ScrollX";

const text = (field) => (row) => <MultiLine value={row[field]} />;

// Columnas de public.aplicaciones_expuestas_activos (mismo orden que el Excel).
// "comentario" va siempre al final.
export const COLUMNS = {
  equipo: { label: "Equipo", render: (r) => <span className="font-bold text-slate-800">{r.equipo}</span> },
  dominio: { label: "Dominio", render: text("dominio") },
  ip_waf: { label: "IP WAF", render: text("ip_waf") },
  ip_publica: { label: "IP pública", render: text("ip_publica") },
  ip_principal: { label: "IP principal", render: text("ip_principal") },
  aplicacion: { label: "Aplicación", render: text("aplicacion") },
  version: { label: "Versión", render: text("version") },
  fabricante: { label: "Fabricante", render: text("fabricante") },
  tipo: { label: "Tipo", render: text("tipo") },
  ruta: { label: "Ruta", render: (r) => <span className="break-all">{r.ruta || <span className="text-slate-300">—</span>}</span> },
  aplicaciones: { label: "Aplicaciones", render: (r) => r.aplicaciones },
  waf: { label: "WAF", render: (r) => <WafBadge conWaf={r.con_waf} /> },
  comentario: { label: "Comentario", render: text("comentario") },
};

// onRowClick: la fila completa se vuelve clicable (abre el panel lateral de edición).
export default function ActivosTable({ items, columns, loading, onRowClick, rowKey = "id", emptyMessage = "No hay registros para mostrar." }) {
  const colSpan = columns.length;
  return (
    // La barra horizontal queda pegada al borde inferior de la pantalla.
    <ScrollX className="overflow-clip rounded-2xl border border-slate-200 bg-white">
      <table className="min-w-full text-sm">
        <thead className="sticky top-0 z-10 bg-slate-50 text-left text-xs uppercase text-slate-500 shadow-[0_1px_0_#e2e8f0]">
          <tr>
            {columns.map((key) => (
              <th key={key} className="whitespace-nowrap px-4 py-3 font-bold">{COLUMNS[key].label}</th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-100">
          {loading && (
            <tr><td colSpan={colSpan} className="px-4 py-10 text-center text-slate-400">Cargando…</td></tr>
          )}
          {!loading && items.length === 0 && (
            <tr><td colSpan={colSpan} className="px-4 py-10 text-center text-slate-400">{emptyMessage}</td></tr>
          )}
          {!loading &&
            items.map((row) => (
              <tr
                key={row[rowKey]}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                title={onRowClick ? `Ver y editar ${row.equipo ?? "registro"}` : undefined}
                className={`align-top hover:bg-rose-50/60 ${onRowClick ? "cursor-pointer" : ""}`}
              >
                {columns.map((key) => (
                  <td key={key} className={`px-4 py-3 text-slate-700 ${key === "comentario" ? "min-w-64" : ""}`}>
                    {COLUMNS[key].render(row)}
                  </td>
                ))}
              </tr>
            ))}
        </tbody>
      </table>
    </ScrollX>
  );
}
