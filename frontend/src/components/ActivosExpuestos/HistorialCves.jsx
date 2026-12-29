import { Fragment, useEffect, useState } from "react";
import {
  AlertTriangle, ChevronDown, ChevronLeft, ChevronRight, ChevronUp, Filter, RefreshCw, Search, ShieldAlert,
} from "lucide-react";

import { getHistorialCve, getHistorialCves } from "../../services/activosExpuestos/activosExpuestosApi";
import { formatDateTime } from "../../utils/dateTime";
import ScrollX from "../common/ScrollX";
import { JsonCambios, eventoLabel } from "./CveDrawer";

const PAGE_SIZE = 20;
const INITIAL_FILTERS = { q: "", evento: "", usuario: "", fecha_inicio: "", fecha_fin: "" };

// Solo cambios sobre CVEs ya registrados (los mismos que muestra el backend) y su color.
// El alta manual, la importación y la correlación automática no son cambios y no aparecen aquí.
const EVENTOS = {
  EDICION: "bg-amber-100 text-amber-700",
  ESTADO_MANUAL: "bg-violet-100 text-violet-700",
  CORRELACION: "bg-sky-100 text-sky-700",
  SINCRONIZACION: "bg-slate-100 text-slate-700",
  EVIDENCIA: "bg-teal-100 text-teal-700",
  ELIMINACION: "bg-red-100 text-red-700",
};

function Evento({ value }) {
  return (
    <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${EVENTOS[value] ?? "bg-slate-100 text-slate-600"}`}>
      {eventoLabel(value)}
    </span>
  );
}

/** Historial de cambios › CVEs: un renglón por CVE con cambios (vigente o eliminado); se despliega para verlos. */
export default function HistorialCves() {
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
    getHistorialCves({ ...applied, page, page_size: PAGE_SIZE })
      .then((r) => { if (active) setData(r); })
      .catch((err) => { if (active) { setData(null); setError(err.message || "No fue posible consultar el historial de CVEs."); } })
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

  const toggle = async (cveId) => {
    if (expanded === cveId) {
      setExpanded(null);
      return;
    }
    setExpanded(cveId);
    if (details[cveId]) return;
    setDetails((d) => ({ ...d, [cveId]: { loading: true } }));
    try {
      const r = await getHistorialCve(cveId, applied);
      setDetails((d) => ({ ...d, [cveId]: { items: r.items ?? [] } }));
    } catch (err) {
      setDetails((d) => ({ ...d, [cveId]: { error: err.message || "No se pudo consultar el detalle." } }));
    }
  };

  const items = data?.items ?? [];
  const totalPages = data?.total_pages ?? 1;
  const update = (key, value) => setFilters((f) => ({ ...f, [key]: value }));
  const num = (v) => Number(v ?? 0).toLocaleString("es-EC");

  return (
    <div className="space-y-6">
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="rounded-xl bg-rose-100 p-3 text-rose-700"><ShieldAlert size={24} /></div>
            <div>
              <p className="text-sm text-slate-500">CVEs con cambios</p>
              <p className="text-3xl font-bold text-slate-900">{num(data?.total)}</p>
              <p className="text-xs text-slate-400">
                {num(data?.eventos)} cambios registrados con los filtros actuales
                {data?.eliminados ? ` · ${num(data.eliminados)} CVE(s) eliminado(s)` : ""}.
              </p>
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
            <span className="text-xs font-medium text-slate-600">CVE</span>
            <div className="relative">
              <Search size={16} className="absolute left-3 top-3 text-slate-400" />
              <input value={filters.q} onChange={(e) => update("q", e.target.value)} placeholder="Código CVE, ID (CVE-001) o nombre de la alerta"
                className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-rose-400" />
            </div>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Operación</span>
            <select value={filters.evento} onChange={(e) => update("evento", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todas</option>
              {Object.keys(EVENTOS).map((k) => <option key={k} value={k}>{eventoLabel(k)}</option>)}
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
                <th className="px-4 py-4">CVE</th>
                <th className="px-4 py-4">Último cambio</th>
                <th className="px-4 py-4">Operación</th>
                <th className="px-4 py-4">Cambios</th>
                <th className="px-4 py-4">Usuario / detalle</th>
                <th className="px-4 py-4 text-right">Detalle</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr><td colSpan={6} className="py-12 text-center text-slate-500">Cargando historial…</td></tr>
              ) : items.length === 0 ? (
                <tr><td colSpan={6} className="py-12 text-center text-slate-500">Ningún CVE tiene cambios con estos filtros.</td></tr>
              ) : items.map((item) => {
                const isOpen = expanded === item.cve_id;
                const info = details[item.cve_id];
                return (
                  <Fragment key={item.cve_id}>
                    <tr className="border-t border-slate-100 hover:bg-rose-50/40">
                      <td className="px-4 py-4">
                        <p className="font-semibold text-slate-900">
                          {item.id_origen ?? "—"}{item.cve_codigo ? ` · ${item.cve_codigo}` : ""}
                          {item.eliminado && (
                            <span className="ml-2 rounded-full bg-red-100 px-2 py-0.5 text-[11px] font-bold text-red-700">Eliminado</span>
                          )}
                        </p>
                        <p className="max-w-[320px] truncate text-xs text-slate-400" title={item.nombre_alerta || ""}>{item.nombre_alerta || ""}</p>
                      </td>
                      <td className="whitespace-nowrap px-4 py-4 text-slate-700">{formatDateTime(item.fecha)}</td>
                      <td className="px-4 py-4"><Evento value={item.evento} /></td>
                      <td className="px-4 py-4">
                        <span className="rounded-full bg-rose-100 px-3 py-1 text-xs font-semibold text-rose-700">{item.total}</span>
                      </td>
                      <td className="px-4 py-4 text-slate-700">
                        {item.usuario || "—"}
                        <p className="max-w-[260px] truncate text-xs text-slate-400" title={item.comentario || ""}>{item.comentario || "—"}</p>
                      </td>
                      <td className="px-4 py-4 text-right">
                        <button type="button" onClick={() => toggle(item.cve_id)} aria-expanded={isOpen}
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
                                      <th className="px-3 py-3">Antes</th>
                                      <th className="px-3 py-3">Después</th>
                                      <th className="px-3 py-3">Usuario / motivo</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {info.items.map((e) => (
                                      <tr key={e.id} className="border-t border-slate-100 align-top">
                                        <td className="whitespace-nowrap px-3 py-3 text-slate-600">{formatDateTime(e.fecha)}</td>
                                        <td className="px-3 py-3"><Evento value={e.evento} /></td>
                                        <td className="max-w-[300px] px-3 py-3">
                                          <div className="rounded-md bg-red-50 px-2 py-1"><JsonCambios value={e.anterior} ocultarVacios /></div>
                                        </td>
                                        <td className="max-w-[300px] px-3 py-3">
                                          <div className="rounded-md bg-emerald-50 px-2 py-1"><JsonCambios value={e.nuevo} ocultarVacios /></div>
                                        </td>
                                        <td className="max-w-[260px] px-3 py-3 text-slate-600">
                                          {e.usuario || "—"}
                                          {e.comentario && <p className="whitespace-pre-line break-words text-xs text-slate-400">{e.comentario}</p>}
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
          <p className="text-sm text-slate-500">{num(data?.total)} CVEs con cambios</p>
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
