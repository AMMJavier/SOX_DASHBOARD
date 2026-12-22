import { Fragment, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Filter, History, RefreshCw, Search,
} from "lucide-react";

import { getHistorial, getHistorialEquipo } from "../../services/activosExpuestos/activosExpuestosApi";
import { formatDateTime } from "../../utils/dateTime";
import ScrollX from "../../components/common/ScrollX";
import HistorialCves from "../../components/ActivosExpuestos/HistorialCves";

const PAGE_SIZE = 20;
const INITIAL_FILTERS = { q: "", operacion: "", usuario: "", fecha_inicio: "", fecha_fin: "" };

const OPERACIONES = {
  CARGA: { label: "Carga de archivo", tone: "bg-blue-100 text-blue-700" },
  CREACION: { label: "Alta", tone: "bg-emerald-100 text-emerald-700" },
  EDICION: { label: "Edición", tone: "bg-amber-100 text-amber-700" },
  ELIMINACION: { label: "Eliminación", tone: "bg-red-100 text-red-700" },
};
const CAMPOS = {
  equipo: "Equipo", dominio: "Dominio", ip_waf: "IP WAF", ip_publica: "IP pública", ip_principal: "IP principal",
  aplicacion: "Aplicación", version: "Versión", fabricante: "Fabricante", tipo: "Tipo", ruta: "Ruta",
  comentario: "Comentario", registro_completo: "Registro completo", carga_archivo: "Carga de archivo",
};

const fecha = (value) => formatDateTime(value);

function Operacion({ value }) {
  const op = OPERACIONES[value] ?? { label: value, tone: "bg-slate-100 text-slate-600" };
  return <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${op.tone}`}>{op.label}</span>;
}

// Altas y eliminaciones guardan el registro completo en JSON: se muestra campo por campo.
function Valor({ value, tone }) {
  if (value === null || value === undefined || String(value).trim() === "") {
    return <span className="text-slate-400">Sin valor</span>;
  }
  let parsed = null;
  try {
    const candidate = JSON.parse(value);
    if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) parsed = candidate;
  } catch {
    // Texto normal.
  }
  if (!parsed) return <span className={`rounded-md px-2 py-1 ${tone}`}>{String(value)}</span>;
  return (
    <dl className={`grid grid-cols-[auto,1fr] gap-x-2 rounded-md px-2 py-1 ${tone}`}>
      {Object.entries(parsed).filter(([k]) => k !== "id").map(([k, v]) => (
        <Fragment key={k}>
          <dt className="font-semibold">{CAMPOS[k] ?? k}</dt>
          <dd className="break-words">{String(v)}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

function HistorialInventario() {
  const [filters, setFilters] = useState({ ...INITIAL_FILTERS });
  const [applied, setApplied] = useState({ ...INITIAL_FILTERS });
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [refreshKey, setRefreshKey] = useState(0);
  const [expanded, setExpanded] = useState(null);
  const [details, setDetails] = useState({});

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    getHistorial({ ...applied, page, page_size: PAGE_SIZE })
      .then((r) => { if (active) setData(r); })
      .catch((err) => { if (active) { setData(null); setError(err.message || "No fue posible consultar el historial."); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [applied, page, refreshKey]);

  const resetDetails = () => { setExpanded(null); setDetails({}); };

  const apply = (event) => {
    event.preventDefault();
    if (filters.fecha_inicio && filters.fecha_fin && filters.fecha_inicio > filters.fecha_fin) {
      setError("La fecha inicial no puede ser posterior a la fecha final.");
      return;
    }
    resetDetails();
    setPage(1);
    setApplied({ ...filters });
  };

  const clear = () => {
    setFilters({ ...INITIAL_FILTERS });
    setApplied({ ...INITIAL_FILTERS });
    resetDetails();
    setPage(1);
  };

  const toggle = async (clave, equipo) => {
    if (expanded === clave) {
      setExpanded(null);
      return;
    }
    setExpanded(clave);
    if (details[clave]) return;
    setDetails((d) => ({ ...d, [clave]: { loading: true } }));
    try {
      const r = await getHistorialEquipo(equipo, applied);
      setDetails((d) => ({ ...d, [clave]: { items: r.items ?? [] } }));
    } catch (err) {
      setDetails((d) => ({ ...d, [clave]: { error: err.message || "No se pudo consultar el detalle." } }));
    }
  };

  const items = data?.items ?? [];
  const totalPages = data?.total_pages ?? 1;
  const update = (key, value) => setFilters((f) => ({ ...f, [key]: value }));

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="rounded-xl bg-rose-100 p-3 text-rose-700"><History size={24} /></div>
            <div>
              <p className="text-sm text-slate-500">Equipos con movimientos</p>
              <p className="text-3xl font-bold text-slate-900">{Number(data?.total ?? 0).toLocaleString("es-EC")}</p>
              <p className="text-xs text-slate-400">{Number(data?.eventos ?? 0).toLocaleString("es-EC")} movimientos registrados con los filtros actuales.</p>
            </div>
          </div>
          <button type="button" onClick={() => { resetDetails(); setRefreshKey((v) => v + 1); }} disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-3 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50">
            <RefreshCw size={17} className={loading ? "animate-spin" : ""} /> Actualizar
          </button>
        </div>
      </div>

      <form onSubmit={apply} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <Filter size={18} className="text-rose-600" />
          <h2 className="font-semibold text-slate-900">Filtros</h2>
        </div>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-5">
          <label className="space-y-2 xl:col-span-2">
            <span className="text-xs font-medium text-slate-600">Equipo o archivo</span>
            <div className="relative">
              <Search size={16} className="absolute left-3 top-3 text-slate-400" />
              <input value={filters.q} onChange={(e) => update("q", e.target.value)} placeholder="Buscar un equipo o archivo cargado"
                className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-rose-400" />
            </div>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Operación</span>
            <select value={filters.operacion} onChange={(e) => update("operacion", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todas</option>
              {Object.entries(OPERACIONES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
            </select>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Desde</span>
            <input type="date" value={filters.fecha_inicio} onChange={(e) => update("fecha_inicio", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Hasta</span>
            <input type="date" value={filters.fecha_fin} onChange={(e) => update("fecha_fin", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
          </label>
          <label className="space-y-2 xl:col-span-2">
            <span className="text-xs font-medium text-slate-600">Usuario</span>
            <input value={filters.usuario} onChange={(e) => update("usuario", e.target.value)} placeholder="Usuario que hizo el cambio"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
          </label>
        </div>
        <div className="mt-4 flex justify-end gap-3">
          <button type="button" onClick={clear}
            className="rounded-lg border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Limpiar</button>
          <button type="submit" disabled={loading}
            className="rounded-lg bg-rose-600 px-5 py-2 text-sm font-medium text-white hover:bg-rose-700 disabled:opacity-50">Aplicar filtros</button>
        </div>
      </form>

      {error && (
        <div role="alert" className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertTriangle size={18} />{error}
        </div>
      )}

      <section className="overflow-clip rounded-2xl border border-slate-200 bg-white shadow-sm">
        <ScrollX>
          <table className="w-full min-w-[900px] text-left text-sm">
            <thead className="bg-slate-100 text-xs text-slate-600">
              <tr>
                <th className="px-4 py-4">Equipo</th>
                <th className="px-4 py-4">Último movimiento</th>
                <th className="px-4 py-4">Operación</th>
                <th className="px-4 py-4">Movimientos</th>
                <th className="px-4 py-4">Usuario / origen</th>
                <th className="px-4 py-4 text-right">Detalle</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={6} className="py-12 text-center text-slate-500">Cargando historial…</td></tr>
              ) : items.length === 0 ? (
                <tr><td colSpan={6} className="py-12 text-center text-slate-500">No hay movimientos registrados.</td></tr>
              ) : items.map((item) => {
                const isOpen = expanded === item.clave;
                const info = details[item.clave];
                return (
                  <Fragment key={item.clave}>
                    <tr className="border-t border-slate-100 hover:bg-rose-50/40">
                      <td className="px-4 py-4 font-semibold text-slate-900">{item.equipo}</td>
                      <td className="whitespace-nowrap px-4 py-4 text-slate-700">{fecha(item.fecha)}</td>
                      <td className="px-4 py-4"><Operacion value={item.operacion} /></td>
                      <td className="px-4 py-4">
                        <span className="rounded-full bg-rose-100 px-3 py-1 text-xs font-semibold text-rose-700">{item.total}</span>
                      </td>
                      <td className="px-4 py-4 text-slate-700">
                        {item.usuario || "—"}
                        <p className="max-w-[260px] truncate text-xs text-slate-400" title={item.origen || ""}>{item.origen || "—"}</p>
                      </td>
                      <td className="px-4 py-4 text-right">
                        <button type="button" onClick={() => toggle(item.clave, item.equipo)} aria-expanded={isOpen}
                          className="inline-flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-semibold text-rose-700 hover:bg-rose-100">
                          {isOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                          {isOpen ? "Ocultar" : "Ver cambios"}
                        </button>
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="bg-slate-50">
                        <td colSpan={6} className="p-4 md:p-6">
                          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                            {info?.loading && <p className="p-4 text-sm text-slate-500">Consultando cambios…</p>}
                            {info?.error && <p className="p-4 text-sm text-red-600">{info.error}</p>}
                            {info?.items && (
                              <div className="overflow-x-auto">
                                <table className="w-full min-w-[820px] text-left text-xs md:text-sm">
                                  <thead className="bg-slate-100 text-slate-600">
                                    <tr>
                                      <th className="px-3 py-3">Fecha y hora</th>
                                      <th className="px-3 py-3">Operación</th>
                                      <th className="px-3 py-3">Campo</th>
                                      <th className="px-3 py-3">Valor anterior</th>
                                      <th className="px-3 py-3">Valor nuevo</th>
                                      <th className="px-3 py-3">Usuario / origen</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {info.items.map((e) => (
                                      <tr key={e.id} className="border-t border-slate-100 align-top">
                                        <td className="whitespace-nowrap px-3 py-3 text-slate-600">{fecha(e.fecha)}</td>
                                        <td className="px-3 py-3"><Operacion value={e.operacion} /></td>
                                        <td className="px-3 py-3 font-medium text-rose-700">{CAMPOS[e.campo] ?? e.campo ?? "—"}</td>
                                        <td className="max-w-[260px] break-words px-3 py-3 text-red-700"><Valor value={e.valor_anterior} tone="bg-red-50" /></td>
                                        <td className="max-w-[260px] break-words px-3 py-3 text-emerald-700"><Valor value={e.valor_nuevo} tone="bg-emerald-50" /></td>
                                        <td className="px-3 py-3 text-slate-600">
                                          {e.usuario || "—"}
                                          <p className="text-xs text-slate-400">{e.origen || ""}</p>
                                        </td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            )}
                          </div>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </ScrollX>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 px-5 py-4">
          <p className="text-sm text-slate-500">{Number(data?.total ?? 0).toLocaleString("es-EC")} equipos con movimientos</p>
          <div className="flex items-center gap-3">
            <button type="button" disabled={loading || page <= 1} onClick={() => { resetDetails(); setPage((p) => p - 1); }}
              className="rounded-lg border border-slate-200 p-2 disabled:opacity-40" aria-label="Página anterior">
              <ChevronLeft size={18} />
            </button>
            <span className="text-sm text-slate-700">{page} de {totalPages}</span>
            <button type="button" disabled={loading || page >= totalPages} onClick={() => { resetDetails(); setPage((p) => p + 1); }}
              className="rounded-lg border border-slate-200 p-2 disabled:opacity-40" aria-label="Página siguiente">
              <ChevronRight size={18} />
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}

const VISTAS = {
  inventario: { label: "Inventario", texto: "Un renglón por equipo. Despliega un equipo para ver sus cargas, altas, ediciones y eliminaciones." },
  cves: { label: "CVEs", texto: "Un renglón por CVE modificado en la plataforma, incluidos los eliminados. Despliega un CVE para ver sus ediciones, cambios de estado, revisiones de correlación y eliminación. El alta de un CVE (manual o por Excel) no es un cambio y no aparece aquí." },
};

/** Historial de cambios separado en Inventario y CVEs (la pestaña queda en la URL: ?vista=cves). */
export default function Historial() {
  const [params, setParams] = useSearchParams();
  const vista = params.get("vista") === "cves" ? "cves" : "inventario";
  return (
    <div className="space-y-6 pb-10">
      <div>
        <p className="text-sm font-semibold text-rose-600">Activos expuestos</p>
        <h1 className="mt-1 text-3xl font-bold text-slate-900">Historial de cambios</h1>
        <p className="mt-2 text-sm text-slate-500">{VISTAS[vista].texto}</p>
      </div>
      <div role="tablist" aria-label="Historial" className="inline-flex rounded-xl border border-slate-200 bg-white p-1 shadow-sm">
        {Object.entries(VISTAS).map(([k, v]) => (
          <button key={k} type="button" role="tab" aria-selected={vista === k}
            onClick={() => setParams(k === "inventario" ? {} : { vista: k }, { replace: true })}
            className={`rounded-lg px-5 py-2 text-sm font-semibold transition ${
              vista === k ? "bg-rose-600 text-white shadow" : "text-slate-600 hover:bg-rose-50"}`}>
            {v.label}
          </button>
        ))}
      </div>
      {vista === "cves" ? <HistorialCves /> : <HistorialInventario />}
    </div>
  );
}
