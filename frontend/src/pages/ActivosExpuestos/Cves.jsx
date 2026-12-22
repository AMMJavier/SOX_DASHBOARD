import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Bot, Eye, FileSpreadsheet, GitCompareArrows, Plus, RefreshCw } from "lucide-react";

import CorrelacionarCves from "../../components/ActivosExpuestos/CorrelacionarCves";
import CveDrawer from "../../components/ActivosExpuestos/CveDrawer";
import ImportarCves from "../../components/ActivosExpuestos/ImportarCves";
import NuevoCve from "../../components/ActivosExpuestos/NuevoCve";
import RpaGcve from "../../components/ActivosExpuestos/RpaGcve";
import { APLICABILIDADES, CriticidadBadge, ESTADOS_CVE, EstadoCveBadge, ORDEN_ESTADOS } from "../../components/ActivosExpuestos/cveEstados";
import { ErrorBox, Select } from "../../components/ActivosExpuestos/ui";
import { partes } from "../../components/ActivosExpuestos/VersionesCve";
import Pagination from "../../components/common/Pagination";
import { getCves } from "../../services/activosExpuestos/activosExpuestosApi";
import { formatDateTime } from "../../utils/dateTime";
import ScrollX from "../../components/common/ScrollX";

// Ocultos por ahora (la lógica sigue en el backend): la búsqueda automática en db.gcve.eu y el botón
// de correlación masiva. Un CVE nuevo (manual o por Excel) se correlaciona solo con el inventario.
const MOSTRAR_BUSQUEDA_AUTOMATICA = false;
const MOSTRAR_CORRELACION_MASIVA = false;

const FILTER_KEYS = ["q", "estado", "criticidad", "aplicabilidad", "producto"];
const PAGE_SIZE = 25;
const COLUMNS = [
  "ID", "CVE", "Servicio afectado", "Impacto", "Versiones afectadas", "Versión corregida",
  "Acción preventiva", "Remediación definitiva", "Estado", "Observación",
];

// Texto largo en vista corta (3 líneas); el texto completo está en «Ver detalle» y en el tooltip.
function Corto({ value, lines = "line-clamp-3", width = "min-w-48 max-w-72" }) {
  if (!value) return <span className="text-slate-300">—</span>;
  return <p title={value} className={`${lines} ${width} whitespace-pre-line break-words`}>{value}</p>;
}

export default function Cves() {
  const [searchParams, setSearchParams] = useSearchParams();
  const filters = Object.fromEntries(FILTER_KEYS.map((k) => [k, searchParams.get(k) || ""]));
  const page = Number(searchParams.get("page") || 1);
  const [search, setSearch] = useState(filters.q);
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [importing, setImporting] = useState(false);
  const [creating, setCreating] = useState(false);
  const [correlacionando, setCorrelacionando] = useState(false);
  const [rpa, setRpa] = useState(false);
  const [correlacion, setCorrelacion] = useState(null); // resumen de la última alta manual
  const [eliminado, setEliminado] = useState(null); // último CVE eliminado (aviso)
  // El detalle abierto va en la URL (?detalle=ID) para que «Regresar al CVE» desde el inventario vuelva aquí.
  const selected = Number(searchParams.get("detalle")) || null;
  const setSelected = (id) => setSearchParams((current) => {
    const next = new URLSearchParams(current);
    if (id) next.set("detalle", String(id)); else next.delete("detalle");
    return next;
  });

  const queryKey = new URLSearchParams(FILTER_KEYS.concat("page").flatMap((k) => (searchParams.get(k) ? [[k, searchParams.get(k)]] : []))).toString();

  const load = useCallback(() => {
    setLoading(true);
    getCves({ ...Object.fromEntries(new URLSearchParams(queryKey)), page_size: PAGE_SIZE })
      .then((r) => { setData(r); setError(""); })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [queryKey]);

  useEffect(() => { load(); }, [load]);

  const updateParams = useCallback((changes) => {
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
      if (!("page" in changes)) next.delete("page");
      return next;
    });
  }, [setSearchParams]);

  useEffect(() => {
    if (search === filters.q) return undefined;
    const timer = setTimeout(() => updateParams({ q: search }), 350);
    return () => clearTimeout(timer);
  }, [search, filters.q, updateParams]);

  // La fila editada en el panel se actualiza con la respuesta del backend, sin recargar la página.
  const onChanged = (item) => {
    setData((d) => d && { ...d, items: d.items.map((r) => (r.id === item.id ? { ...r, ...item } : r)) });
  };

  const stats = data?.estadisticas;
  const hasFilters = FILTER_KEYS.some((k) => filters[k]);
  const totalPages = data ? Math.ceil(data.total / PAGE_SIZE) : 0;

  return (
    <div className="space-y-6 pb-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-rose-600">Activos expuestos</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">CVEs</h1>
          <p className="mt-2 text-sm text-slate-500">
            Vulnerabilidades por servicio afectado. El estado conserva el del registro original; en el detalle se cambia con motivo y queda en el historial.
          </p>
          <p className="mt-1 text-xs text-slate-400">
            Última actualización: {data?.ultima_actualizacion ? formatDateTime(data.ultima_actualizacion) : "—"}
            {stats ? ` · ${stats.total} filas · ${stats.cves_distintos} CVEs distintos · ${stats.alertas_sin_cve} alerta(s) sin CVE` : ""}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" onClick={() => setCreating(true)}
            className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white hover:bg-emerald-700">
            <Plus size={17} /> Nuevo CVE
          </button>
          <button type="button" onClick={() => setImporting(true)}
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
            <FileSpreadsheet size={17} /> Importar Excel o CSV
          </button>
          {MOSTRAR_CORRELACION_MASIVA && (
          <button type="button" onClick={() => setCorrelacionando(true)}
            title="Cruza todos los CVEs con todo el inventario (primero muestra una vista previa)"
            className="inline-flex items-center gap-2 rounded-xl border border-violet-300 bg-white px-4 py-3 text-sm font-semibold text-violet-700 hover:bg-violet-50">
            <GitCompareArrows size={17} /> Correlacionar con el inventario
          </button>
          )}
          {MOSTRAR_BUSQUEDA_AUTOMATICA && (
          <button type="button" onClick={() => setRpa(true)}
            title="CVEs nuevos de db.gcve.eu que coinciden con el inventario"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
            <Bot size={17} /> Búsqueda automática (GCVE)
          </button>
          )}
          <button type="button" onClick={load} disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-3 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50">
            <RefreshCw size={17} className={loading ? "animate-spin" : ""} /> Actualizar
          </button>
        </div>
      </div>

      {/* Conteo por estado: clic filtra la tabla, otro clic lo quita. */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {ORDEN_ESTADOS.map((e) => {
          const x = ESTADOS_CVE[e];
          const active = filters.estado === e;
          return (
            <button key={e} type="button" title={x.why} onClick={() => updateParams({ estado: active ? "" : e })}
              className={`rounded-2xl border bg-white p-4 text-left shadow-sm transition hover:bg-slate-50 ${active ? "border-rose-400 ring-2 ring-rose-300" : "border-slate-200"}`}>
              <span className="flex items-center gap-2 text-sm font-semibold text-slate-600"><span className={`h-3 w-3 rounded-full ${x.dot}`} />{x.label}</span>
              <span className="mt-1 block text-2xl font-bold text-slate-900">{stats?.por_estado?.[e] ?? "—"}</span>
            </button>
          );
        })}
      </div>

      <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex min-w-64 flex-[2] flex-col gap-1 text-xs font-bold text-slate-500">
            Buscar
            <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="CVE, ID, servicio, producto, observación…"
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal text-slate-800" />
          </label>
          <Select label="Estado" value={filters.estado} onChange={(v) => updateParams({ estado: v })} options={[]}
            extra={ORDEN_ESTADOS.map((e) => ({ value: e, label: ESTADOS_CVE[e].label }))} />
          <Select label="Criticidad" value={filters.criticidad} onChange={(v) => updateParams({ criticidad: v })} options={data?.opciones?.criticidad || []} allLabel="Todas" />
          <Select label="Producto" value={filters.producto} onChange={(v) => updateParams({ producto: v })} options={data?.opciones?.producto || []} />
        </div>
        <div className="flex flex-wrap items-end gap-4">
          <Select label="Aplicabilidad" value={filters.aplicabilidad} onChange={(v) => updateParams({ aplicabilidad: v })} options={[]} allLabel="Todas"
            extra={Object.entries(APLICABILIDADES).map(([value, label]) => ({ value, label }))} />
          {hasFilters && (
            <button type="button" onClick={() => { setSearch(""); setSearchParams(new URLSearchParams()); }}
              className="rounded-lg border border-slate-300 px-3 py-2 text-sm">Limpiar filtros</button>
          )}
        </div>
      </div>

      <ErrorBox message={error} />
      <p className="text-sm text-slate-500">{data ? `${data.total} registro(s)` : ""}</p>

      {/* Alto limitado a la pantalla: la barra horizontal queda siempre a la vista, no al final de la página. */}
      {eliminado && (
        <div role="status" className="flex items-start justify-between gap-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800">
          <p>
            Se eliminó <b>{eliminado.id_origen}{eliminado.cve_codigo ? ` · ${eliminado.cve_codigo}` : ""}</b> con {eliminado.equipos} equipo(s)
            relacionado(s). Su historial queda en Historial de cambios › CVEs.
          </p>
          <button type="button" onClick={() => setEliminado(null)} className="shrink-0 text-xs font-semibold underline">Cerrar</button>
        </div>
      )}
      {correlacion && (
        <div role="status" className={`flex items-start justify-between gap-3 rounded-xl border p-3 text-sm ${
          correlacion.actualizado ? "border-emerald-200 bg-emerald-50 text-emerald-900" : correlacion.equipos ? "border-violet-200 bg-violet-50 text-violet-900" : "border-amber-200 bg-amber-50 text-amber-800"}`}>
          <p>
            {correlacion.equipos
              ? <>{correlacion.id_origen}: se correlacionó con <b>{correlacion.equipos} equipo(s)</b> del inventario que tienen {correlacion.producto}
                  {" "}({correlacion.en_rango} afectado(s), {correlacion.por_validar} por confirmar, {correlacion.no_afectados ?? 0} no afectado(s)).</>
              : <>{correlacion.id_origen}: {correlacion.aviso}</>}
          </p>
          <button type="button" onClick={() => setCorrelacion(null)} className="shrink-0 text-xs font-semibold underline">Cerrar</button>
        </div>
      )}
      <ScrollX className="overflow-clip rounded-2xl border border-slate-200 bg-white">
        <table className="min-w-full text-sm">
          <thead className="sticky top-0 z-10 bg-slate-50 text-left text-xs uppercase text-slate-500 shadow-[0_1px_0_#e2e8f0]">
            <tr>
              {COLUMNS.map((c) => <th key={c} className="whitespace-nowrap px-4 py-3 font-bold">{c}</th>)}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {loading && <tr><td colSpan={COLUMNS.length} className="px-4 py-10 text-center text-slate-400">Cargando…</td></tr>}
            {!loading && data?.items?.length === 0 && (
              <tr><td colSpan={COLUMNS.length} className="px-4 py-10 text-center text-slate-400">
                {hasFilters ? "Ningún CVE coincide con los filtros." : "Aún no hay CVEs. Usa «Importar Excel o CSV» para cargar el seguimiento."}
              </td></tr>
            )}
            {!loading && data?.items?.map((r) => (
              <tr key={r.id} className="align-top hover:bg-rose-50/40">
                <td className="whitespace-nowrap px-4 py-3 font-semibold text-slate-600">{r.id_origen}</td>
                <td className="px-4 py-3">
                  <p className="whitespace-nowrap font-bold text-slate-900">{r.cve_codigo ?? r.nombre_alerta}</p>
                  <button type="button" onClick={() => setSelected(r.id)}
                    className="mt-1 inline-flex items-center gap-1 whitespace-nowrap rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-100">
                    <Eye size={12} /> Ver detalle
                  </button>
                  <div className="mt-1"><CriticidadBadge value={r.criticidad} cvss={r.cvss} /></div>
                </td>
                <td className="px-4 py-3 text-slate-700"><Corto value={r.servicio_afectado} /></td>
                <td className="px-4 py-3 text-slate-700"><Corto value={r.impacto} /></td>
                <td className="px-4 py-3 text-slate-700">
                  <Corto value={partes(r.trama_version_afectada).join("\n")} />
                  {r.versiones_afectadas && <p title={r.versiones_afectadas} className="mt-1 line-clamp-2 min-w-48 max-w-72 text-[11px] text-slate-500">En nuestros equipos: {r.versiones_afectadas}</p>}
                </td>
                <td className="px-4 py-3 text-slate-700"><Corto value={r.version_corregida} /></td>
                <td className="px-4 py-3 text-slate-700"><Corto value={r.accion_preventiva} /></td>
                <td className="px-4 py-3 text-slate-700"><Corto value={r.remediacion_definitiva} /></td>
                <td className="px-4 py-3">
                  <EstadoCveBadge fila={r} />
                  {r.accion_preventiva && (
                    <p className="mt-1 flex items-center gap-1 whitespace-nowrap text-[11px] text-emerald-700" title="Indicador informativo: la acción está escrita, no implica verificación.">
                      <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Acción documentada
                    </p>
                  )}
                </td>
                <td className="px-4 py-3 text-slate-700">
                  <Corto value={r.observacion} lines="line-clamp-2" width="min-w-56 max-w-80" />
                  {r.activos > 0 && <p className="mt-1 text-[11px] text-slate-500">{r.activos} activo(s) relacionados</p>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </ScrollX>
      <Pagination currentPage={page} totalPages={totalPages} onPageChange={(p) => updateParams({ page: String(p) })} />

      {selected && (
        <CveDrawer cveId={selected} onClose={() => { setSelected(null); load(); }} onChanged={onChanged}
          onDeleted={(r) => { setSelected(null); setEliminado(r); load(); }} />
      )}
      {importing && <ImportarCves onClose={() => setImporting(false)} onImported={load} />}
      {correlacionando && <CorrelacionarCves onClose={() => setCorrelacionando(false)} onDone={load} />}
      {rpa && <RpaGcve onClose={() => { setRpa(false); load(); }} onCreated={load} />}
      {creating && (
        <NuevoCve
          onClose={() => setCreating(false)}
          onCreated={(item, corr, r) => {
            setCreating(false);
            setCorrelacion(r?.actualizado
              ? { actualizado: true, id_origen: item.id_origen, aviso: `${item.cve_codigo} ya estaba registrado; ${r.campos.length
                ? "se actualizaron sus datos" : "no había datos nuevos que guardar"}. No se creó otro.` }
              : corr ? { ...corr, id_origen: item.id_origen } : null); load(); setSelected(item.id); }}
        />
      )}
    </div>
  );
}
