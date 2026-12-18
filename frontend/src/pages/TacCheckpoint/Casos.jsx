import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCircle2, Clock, Columns3, FolderOpen, Inbox, ListChecks, Paperclip, Plus, Rows3, Search } from "lucide-react";

import Pagination from "../../components/common/Pagination";
import CasoDrawer from "../../components/TacCheckpoint/CasoDrawer";
import ExportButtons from "../../components/TacCheckpoint/ExportButtons";
import { ESTADOS, ErrorBox, EstadoBadge, Kpi, SlaBadge, fecha } from "../../components/TacCheckpoint/ui";
import {
  COLUMNAS_SEGUIMIENTO, CUMPLIMIENTO_CSS, ENTIDADES, ORDEN_ENTIDADES, ORDEN_SEVERIDADES, SEVERIDADES, fechaHora,
} from "../../components/TacCheckpoint/campos";
import { getCasos, getDashboard } from "../../services/tacCheckpoint/tacCheckpointApi";

const PAGE_SIZE = 25;
const FILTROS = ["entidad", "q", "estado", "severidad", "solicitante", "desde", "hasta", "evidencia", "orden", "vista"];
const NO_SON_FILTRO = ["orden", "vista"];
const ESTADO_OPCIONES = [
  { value: "ABIERTOS", label: "Abiertos (sin atender + en atención)" },
  ...Object.entries(ESTADOS).map(([value, e]) => ({ value, label: e.label })),
];
const ORDENES = [
  { value: "ingreso_desc", label: "Ingreso: más reciente primero" },
  { value: "ingreso_asc", label: "Ingreso: más antiguo primero" },
  { value: "sla_desc", label: "SLA: más días primero" },
  { value: "sla_asc", label: "SLA: menos días primero" },
  { value: "requerimiento", label: "Número de requerimiento" },
  { value: "severidad", label: "Severidad: crítica primero" },
  { value: "actualizacion_asc", label: "Más días sin actualización" },
  { value: "seguimiento_asc", label: "Próximo seguimiento más cercano" },
];
const TARJETAS = [
  { key: "total", title: "Total", icon: ListChecks, color: "bg-slate-700", estado: "" },
  { key: "abiertos", title: "Abiertos", icon: FolderOpen, color: "bg-blue-600", estado: "ABIERTOS" },
  { key: "sin_atender", title: "Sin atender", icon: Inbox, color: "bg-red-600", estado: "SIN_ATENDER" },
  { key: "en_atencion", title: "En atención", icon: Clock, color: "bg-amber-500", estado: "EN_ATENCION" },
  { key: "cerrados", title: "Cerrados", icon: CheckCircle2, color: "bg-emerald-600", estado: "CERRADO" },
];
const INPUT = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal text-slate-800";

const VACIO = <span className="text-slate-300">—</span>;

function Texto({ value, lines = 2 }) {
  if (!value) return VACIO;
  return <span className={`block whitespace-pre-line ${lines === 2 ? "line-clamp-2" : "line-clamp-3"}`} title={value}>{value}</span>;
}

function SeveridadBadge({ value }) {
  const s = SEVERIDADES[value];
  if (!s) return VACIO;
  return <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${s.badge}`}>{s.label}</span>;
}

function EntidadBadge({ value }) {
  const e = ENTIDADES[value];
  if (!e) return VACIO;
  return <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-bold ${e.badge}`}>{e.label}</span>;
}

function Pastilla({ value }) {
  if (!value) return VACIO;
  return (
    <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${CUMPLIMIENTO_CSS[value] || "bg-slate-100 text-slate-600"}`}>
      {value}
    </span>
  );
}

// Celda de la vista completa según el tipo de columna.
function Celda({ col, caso }) {
  const v = caso[col.key];
  if (col.key === "sla_dias") return <SlaBadge dias={v} abierto={caso.estado !== "CERRADO"} />;
  if (col.key.startsWith("cumplimiento_")) return <Pastilla value={v} />;
  if (v === null || v === undefined || v === "") return VACIO;
  switch (col.tipo) {
    case "fechaHora": return <span className="whitespace-nowrap">{fechaHora(v)}</span>;
    case "fecha": return <span className="whitespace-nowrap">{fecha(v)}</span>;
    case "severidad": return <SeveridadBadge value={v} />;
    case "largo": return <span className="block min-w-[16rem]"><Texto value={v} lines={3} /></span>;
    case "numero": return Number(v).toLocaleString("es");
    case "calculado":
      return <span className="whitespace-nowrap">{Number(v).toLocaleString("es")} {col.key === "tiempo_primera_respuesta_h" ? "h" : "d"}</span>;
    default: return <span className="block min-w-[8rem]">{v}</span>;
  }
}

function BotonEvidencia({ caso, onClick }) {
  return (
    <button type="button" onClick={(e) => { e.stopPropagation(); onClick(); }}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-lg border px-2.5 py-1 text-xs font-bold ${
        caso.evidencias ? "border-emerald-200 bg-emerald-50 text-emerald-700" : "border-slate-200 text-slate-500 hover:bg-slate-50"}`}
      title={caso.evidencias_nombres || "Adjuntar evidencia"}>
      <Paperclip size={13} /> {caso.evidencias ? `${caso.evidencias} archivo${caso.evidencias === 1 ? "" : "s"}` : "Adjuntar"}
    </button>
  );
}

export default function Casos() {
  const [params, setParams] = useSearchParams();
  const [data, setData] = useState(null);
  const [kpis, setKpis] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busqueda, setBusqueda] = useState(params.get("q") || "");
  const [drawer, setDrawer] = useState(() => (params.get("caso") ? { id: Number(params.get("caso")) } : null));

  const filtros = useMemo(() => Object.fromEntries(FILTROS.map((k) => [k, params.get(k) || ""])), [params]);
  const page = Number(params.get("page") || 1);

  const update = useCallback((cambios) => {
    setParams((prev) => {
      const next = new URLSearchParams(prev);
      Object.entries(cambios).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
      if (!("page" in cambios)) next.delete("page");
      return next;
    });
  }, [setParams]);

  const cargar = useCallback(() => {
    setLoading(true);
    getCasos({ ...filtros, page, page_size: PAGE_SIZE })
      .then((r) => { setData(r); setError(""); })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
    getDashboard(filtros.entidad).then((d) => setKpis(d.kpis)).catch(() => {});
  }, [filtros, page]);

  useEffect(() => { cargar(); }, [cargar]);

  // Búsqueda con pausa para no consultar en cada tecla.
  useEffect(() => {
    const t = setTimeout(() => { if (busqueda !== (params.get("q") || "")) update({ q: busqueda }); }, 400);
    return () => clearTimeout(t);
  }, [busqueda, params, update]);

  const filtrosTexto = [
    filtros.entidad && `Entidad: ${ENTIDADES[filtros.entidad]?.label || filtros.entidad}`,
    filtros.q && `Búsqueda: ${filtros.q}`,
    filtros.estado && `Estado: ${ESTADO_OPCIONES.find((o) => o.value === filtros.estado)?.label}`,
    filtros.severidad && `Severidad: ${SEVERIDADES[filtros.severidad]?.label || "Sin severidad"}`,
    filtros.solicitante && `Solicitante: ${filtros.solicitante}`,
    filtros.desde && `Ingreso desde: ${fecha(filtros.desde)}`,
    filtros.hasta && `Ingreso hasta: ${fecha(filtros.hasta)}`,
    filtros.evidencia && (filtros.evidencia === "con" ? "Con evidencia" : "Sin evidencia"),
  ].filter(Boolean).join(" · ");

  const cerrarDrawer = () => {
    setDrawer(null);
    if (params.get("caso")) update({ caso: "" });
  };

  const totalPages = data ? Math.ceil(data.total / PAGE_SIZE) : 0;
  const hayFiltros = FILTROS.some((k) => !NO_SON_FILTRO.includes(k) && filtros[k]);
  const completa = filtros.vista === "completa";
  const items = data?.items || [];
  const abrir = (c, evidencias = false) => setDrawer({ id: c.id, evidencias });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Casos TAC Checkpoint</h1>
          <p className="text-sm text-slate-500">Bitácora de requerimientos escalados a Check Point y Ebtel. Clic en una fila para editarla o adjuntar evidencias.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <ExportButtons filtros={filtros} filtrosTexto={filtrosTexto} entidad={filtros.entidad} onError={setError} />
          <button type="button" onClick={() => setDrawer({ id: null })}
            className="flex h-10 items-center gap-2 rounded-lg bg-slate-900 px-4 text-sm font-bold text-white hover:bg-slate-800">
            <Plus size={17} /> Nuevo caso
          </button>
        </div>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-5">
        {TARJETAS.map((t) => (
          <Kpi key={t.key} {...t} value={kpis?.[t.key]} active={filtros.estado === t.estado && (t.estado || !hayFiltros)}
            onClick={() => update({ estado: t.estado })} />
        ))}
      </div>

      <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <label className="flex min-w-40 flex-col gap-1 text-xs font-bold text-slate-500">
          Entidad
          <select className={INPUT} value={filtros.entidad} onChange={(e) => update({ entidad: e.target.value })}>
            <option value="">Todas</option>
            {ORDEN_ENTIDADES.map((k) => <option key={k} value={k}>{ENTIDADES[k].label}</option>)}
          </select>
        </label>
        <label className="flex min-w-64 flex-[2] flex-col gap-1 text-xs font-bold text-slate-500">
          Buscar
          <span className="relative">
            <Search size={16} className="absolute left-3 top-2.5 text-slate-400" />
            <input className={`${INPUT} w-full pl-9`} value={busqueda} onChange={(e) => setBusqueda(e.target.value)}
              placeholder="N.º caso, subject, descripción, estado, responsable u observaciones" />
          </span>
        </label>
        <label className="flex min-w-44 flex-1 flex-col gap-1 text-xs font-bold text-slate-500">
          Estado
          <select className={INPUT} value={filtros.estado} onChange={(e) => update({ estado: e.target.value })}>
            <option value="">Todos</option>
            {ESTADO_OPCIONES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        <label className="flex min-w-36 flex-col gap-1 text-xs font-bold text-slate-500">
          Severidad
          <select className={INPUT} value={filtros.severidad} onChange={(e) => update({ severidad: e.target.value })}>
            <option value="">Todas</option>
            {ORDEN_SEVERIDADES.map((k) => <option key={k} value={k}>{SEVERIDADES[k].label}</option>)}
            <option value="SIN">Sin severidad</option>
          </select>
        </label>
        <label className="flex min-w-44 flex-1 flex-col gap-1 text-xs font-bold text-slate-500">
          Solicitante
          <select className={INPUT} value={filtros.solicitante} onChange={(e) => update({ solicitante: e.target.value })}>
            <option value="">Todos</option>
            {(data?.opciones?.solicitante || []).map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-xs font-bold text-slate-500">
          Ingreso desde
          <input type="date" className={INPUT} value={filtros.desde} onChange={(e) => update({ desde: e.target.value })} />
        </label>
        <label className="flex flex-col gap-1 text-xs font-bold text-slate-500">
          Ingreso hasta
          <input type="date" className={INPUT} value={filtros.hasta} onChange={(e) => update({ hasta: e.target.value })} />
        </label>
        <label className="flex min-w-36 flex-col gap-1 text-xs font-bold text-slate-500">
          Evidencia
          <select className={INPUT} value={filtros.evidencia} onChange={(e) => update({ evidencia: e.target.value })}>
            <option value="">Todas</option>
            <option value="con">Con evidencia</option>
            <option value="sin">Sin evidencia</option>
          </select>
        </label>
        <label className="flex min-w-52 flex-col gap-1 text-xs font-bold text-slate-500">
          Ordenar por
          <select className={INPUT} value={filtros.orden || "ingreso_desc"} onChange={(e) => update({ orden: e.target.value })}>
            {ORDENES.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
        {hayFiltros && (
          <button type="button" onClick={() => { setBusqueda(""); setParams(completa ? { vista: "completa" } : {}); }}
            className="h-10 rounded-lg border border-slate-300 px-3 text-sm text-slate-600 hover:bg-slate-50">
            Limpiar filtros
          </button>
        )}
      </div>

      <ErrorBox message={error} />

      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-slate-500">
          {completa
            ? "Todas las columnas de la matriz de seguimiento. Las de días, tiempos y cumplimiento las calcula el portal."
            : "Vista resumida. Cambie a «Seguimiento completo» para ver todas las columnas del Excel."}
        </p>
        <div className="inline-flex rounded-lg border border-slate-300 bg-white p-0.5 text-sm" role="group" aria-label="Columnas visibles">
          {[["", "Resumen", Rows3], ["completa", "Seguimiento completo", Columns3]].map(([v, label, Icon]) => (
            <button key={label} type="button" onClick={() => update({ vista: v, page: String(page) })} aria-pressed={filtros.vista === v}
              className={`flex items-center gap-1.5 rounded-md px-3 py-1.5 font-semibold ${
                filtros.vista === v ? "bg-emerald-600 text-white" : "text-slate-600 hover:bg-slate-50"}`}>
              <Icon size={15} /> {label}
            </button>
          ))}
        </div>
      </div>

      <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white shadow-sm">
        {completa ? (
          <table className="w-max min-w-full text-sm">
            <thead className="bg-slate-50">
              <tr className="text-left text-xs uppercase text-slate-500">
                {COLUMNAS_SEGUIMIENTO.map((col, i) => (
                  <th key={col.key} className={`px-4 py-3 align-bottom ${i === 0 ? "sticky left-0 z-10 bg-slate-50" : ""}`}
                    title={col.tipo === "calculado" ? "Calculado por el portal" : undefined}>
                    <span className="block max-w-[11rem]">{col.label}{col.tipo === "calculado" && <span className="text-emerald-600"> ·</span>}</span>
                  </th>
                ))}
                <th className="px-4 py-3 align-bottom">Estado del caso</th>
                <th className="px-4 py-3 align-bottom">Entidad</th>
                <th className="px-4 py-3 align-bottom">Solicitante</th>
                <th className="px-4 py-3 align-bottom">Evidencia</th>
              </tr>
            </thead>
            <tbody>
              {loading && !data && <tr><td colSpan={COLUMNAS_SEGUIMIENTO.length + 4} className="px-4 py-10 text-center text-slate-400">Cargando…</td></tr>}
              {data && items.length === 0 && (
                <tr><td colSpan={COLUMNAS_SEGUIMIENTO.length + 4} className="px-4 py-10 text-center text-slate-400">
                  {hayFiltros ? "Ningún caso cumple los filtros." : "Todavía no hay casos. Registre uno o cargue el Excel de seguimiento."}
                </td></tr>
              )}
              {items.map((c) => (
                <tr key={c.id} onClick={() => abrir(c)}
                  className={`group cursor-pointer border-t border-slate-100 align-top hover:bg-emerald-50/40 ${loading ? "opacity-60" : ""}`}>
                  {COLUMNAS_SEGUIMIENTO.map((col, i) => (
                    <td key={col.key} className={`px-4 py-3 text-slate-700 ${
                      i === 0 ? "sticky left-0 z-10 whitespace-nowrap bg-white font-semibold text-slate-900 group-hover:bg-emerald-50" : ""}`}>
                      <Celda col={col} caso={c} />
                    </td>
                  ))}
                  <td className="px-4 py-3"><EstadoBadge estado={c.estado} /></td>
                  <td className="px-4 py-3"><EntidadBadge value={c.entidad} /></td>
                  <td className="whitespace-nowrap px-4 py-3">{c.solicitante || VACIO}</td>
                  <td className="px-4 py-3"><BotonEvidencia caso={c} onClick={() => abrir(c, true)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table className="w-full min-w-[1300px] text-sm">
            <thead className="bg-slate-50">
              <tr className="text-left text-xs uppercase text-slate-500">
                <th className="px-4 py-3">N° requerimiento</th>
                <th className="px-4 py-3">Descripción</th>
                <th className="px-4 py-3">Severidad</th>
                <th className="px-4 py-3">Fecha de ingreso</th>
                <th className="px-4 py-3">SLA de atención</th>
                <th className="px-4 py-3">Fecha de finalización</th>
                <th className="px-4 py-3">Estado</th>
                <th className="px-4 py-3">Última actualización</th>
                <th className="px-4 py-3">Solicitante</th>
                <th className="px-4 py-3">Comentario</th>
                <th className="px-4 py-3">Evidencia</th>
              </tr>
            </thead>
            <tbody>
              {loading && !data && <tr><td colSpan={11} className="px-4 py-10 text-center text-slate-400">Cargando…</td></tr>}
              {data && items.length === 0 && (
                <tr><td colSpan={11} className="px-4 py-10 text-center text-slate-400">
                  {hayFiltros ? "Ningún caso cumple los filtros." : "Todavía no hay casos. Registre uno o cargue el Excel de seguimiento."}
                </td></tr>
              )}
              {items.map((c) => (
                <tr key={c.id} onClick={() => abrir(c)}
                  className={`cursor-pointer border-t border-slate-100 align-top hover:bg-emerald-50/40 ${loading ? "opacity-60" : ""}`}>
                  <td className="px-4 py-3 font-semibold text-slate-900">
                    <span className="flex items-center gap-2 whitespace-nowrap">{c.numero_requerimiento} <EntidadBadge value={c.entidad} /></span>
                    {c.asunto && <span className="mt-0.5 block max-w-[14rem] truncate text-xs font-normal text-slate-500" title={c.asunto}>{c.asunto}</span>}
                  </td>
                  <td className="max-w-xs px-4 py-3 text-slate-700"><Texto value={c.descripcion} /></td>
                  <td className="px-4 py-3"><SeveridadBadge value={c.severidad} /></td>
                  <td className="whitespace-nowrap px-4 py-3">{fecha(c.fecha_ingreso)}</td>
                  <td className="px-4 py-3"><SlaBadge dias={c.sla_dias} abierto={c.estado !== "CERRADO"} /></td>
                  <td className="whitespace-nowrap px-4 py-3">{fecha(c.fecha_finalizacion) || VACIO}</td>
                  <td className="px-4 py-3">
                    <EstadoBadge estado={c.estado} />
                    {c.estado_detalle && <span className="mt-1 block max-w-[12rem] text-xs text-slate-500">{c.estado_detalle}</span>}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {c.fecha_ultima_actualizacion ? fechaHora(c.fecha_ultima_actualizacion).slice(0, 10) : VACIO}
                    {c.dias_sin_actualizacion !== null && c.dias_sin_actualizacion !== undefined && (
                      <span className="block text-xs text-slate-500">hace {c.dias_sin_actualizacion} d</span>
                    )}
                  </td>
                  <td className="px-4 py-3">{c.solicitante || VACIO}</td>
                  <td className="max-w-xs px-4 py-3 text-slate-600"><Texto value={c.comentario} lines={3} /></td>
                  <td className="px-4 py-3"><BotonEvidencia caso={c} onClick={() => abrir(c, true)} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {data && <p className="text-sm text-slate-500">{data.total} caso(s){hayFiltros ? " con los filtros aplicados" : ""}.</p>}
      <Pagination currentPage={page} totalPages={totalPages} onPageChange={(p) => update({ page: String(p) })} />

      {drawer && (
        <CasoDrawer key={drawer.id ?? "nuevo"} casoId={drawer.id} entidadInicial={filtros.entidad} focusEvidencias={drawer.evidencias}
          solicitantes={data?.opciones?.solicitante || []} onClose={cerrarDrawer} onChanged={cargar} />
      )}
    </div>
  );
}
