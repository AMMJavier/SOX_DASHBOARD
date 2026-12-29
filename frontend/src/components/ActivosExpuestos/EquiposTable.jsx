import { AlertTriangle, ChevronRight, Pencil } from "lucide-react";

import { Badge } from "./ui";
import ScrollX from "../common/ScrollX";

const fmt = (n) => Number(n || 0).toLocaleString("es-EC");
const Vacio = () => <span className="text-slate-300">—</span>;

// Una publicación = un dominio (con sus alias) y la IP WAF e IP pública de la misma posición.
function Dominio({ p }) {
  if (!p.dominios.length) return <span className="text-slate-400">{p.texto && !/sin dominio/i.test(p.texto) ? p.texto : "(sin dominio)"}</span>;
  const [principal, ...alias] = p.dominios;
  return (
    <div>
      <p className="font-medium text-slate-800">{principal}</p>
      {alias.length > 0 && <p className="text-xs text-slate-400" title={alias.join("\n")}>+ {alias.join(", ")}</p>}
    </div>
  );
}

function Waf({ p }) {
  // Con WAF basta la IP; lo que no tiene WAF (vacío o N/A, con o sin dominio) lleva la etiqueta.
  return p.con_waf ? <span className="text-slate-700">{p.ip_waf}</span> : <Badge color="red">Sin WAF</Badge>;
}

// Comentario del equipo (el mismo en todas sus filas); la baja va como etiqueta.
function Comentario({ e }) {
  if (e.comentario) {
    return e.dado_de_baja
      ? <Badge color="slate">{e.comentario}</Badge>
      : <p className="min-w-40 max-w-xs whitespace-pre-line break-words text-slate-700">{e.comentario}</p>;
  }
  return e.comentadas > 0
    ? <span className="text-xs text-slate-500" title="Se ven en «Ver aplicaciones»">{fmt(e.comentadas)} aplicaciones con comentario</span>
    : <Vacio />;
}

/**
 * Inventario principal: un equipo por fila. Si el equipo publica varios dominios, cada uno va en
 * su propia línea con su IP WAF e IP pública; equipo, IP principal, aplicaciones y editar se comparten.
 */
export default function EquiposTable({ items, loading, busqueda, onOpen, onEdit, emptyMessage }) {
  const cols = 8;
  return (
    <ScrollX className="overflow-clip rounded-2xl border border-slate-200 bg-white">
      <table className="min-w-full text-sm">
        <thead className="sticky top-0 z-10 bg-slate-50 text-left text-xs uppercase text-slate-500 shadow-[0_1px_0_#e2e8f0]">
          <tr>
            {["Equipo", "Dominio", "IP WAF", "IP pública", "IP principal", "Comentario", "Aplicaciones", ""].map((h, i) => (
              <th key={i} className="whitespace-nowrap px-4 py-3 font-bold">{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {loading && <tr><td colSpan={cols} className="px-4 py-10 text-center text-slate-400">Cargando…</td></tr>}
          {!loading && items.length === 0 && <tr><td colSpan={cols} className="px-4 py-10 text-center text-slate-400">{emptyMessage}</td></tr>}
          {!loading && items.map((e) => {
            const pubs = e.publicaciones?.length ? e.publicaciones : [{ dominios: [], texto: null, ip_waf: null, ip_publica: null }];
            const span = pubs.length;
            return pubs.map((p, i) => (
              <tr key={`${e.clave}-${i}`} className={`align-top ${i === 0 ? "border-t border-slate-200" : "border-t border-dashed border-slate-100"}`}>
                {i === 0 && (
                  <td rowSpan={span} className="px-4 py-3">
                    <p className="font-bold text-slate-800">{e.equipo}</p>
                    {e.variantes > 1 && (
                      <p className="mt-1 flex items-center gap-1 text-[11px] text-amber-700" title="Las filas de este equipo tienen dominio o IPs distintas. Edítalo para unificarlas.">
                        <AlertTriangle size={12} /> Datos de red distintos
                      </p>
                    )}
                  </td>
                )}
                <td className="px-4 py-3"><Dominio p={p} /></td>
                <td className="whitespace-nowrap px-4 py-3"><Waf p={p} /></td>
                <td className="whitespace-nowrap px-4 py-3 text-slate-700">{p.ip_publica || <Vacio />}</td>
                {i === 0 && (
                  <>
                    <td rowSpan={span} className="whitespace-nowrap px-4 py-3 text-slate-700">{e.ip_principal || <Vacio />}</td>
                    <td rowSpan={span} className="px-4 py-3"><Comentario e={e} /></td>
                    <td rowSpan={span} className="px-4 py-3">
                      <button type="button" onClick={() => onOpen(e)}
                        title="Ver aplicaciones, versiones, fabricante, tipo, ruta y comentario de este equipo"
                        className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100">
                        Ver {fmt(e.aplicaciones)} aplicaciones <ChevronRight size={14} />
                      </button>
                      {busqueda && e.coincidencias < e.registros && (
                        <p className="mt-1 text-[11px] text-slate-500">{fmt(e.coincidencias)} coinciden con «{busqueda}»</p>
                      )}
                    </td>
                    <td rowSpan={span} className="px-2 py-3">
                      <button type="button" onClick={() => onEdit(e)} aria-label={`Editar ${e.equipo}`}
                        title="Editar equipo, dominio, IP WAF, IPs y comentario"
                        className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 hover:text-rose-600">
                        <Pencil size={16} />
                      </button>
                    </td>
                  </>
                )}
              </tr>
            ));
          })}
        </tbody>
      </table>
    </ScrollX>
  );
}
