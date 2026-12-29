import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AppWindow, ArrowLeft, CheckCircle2, Globe, Plus, RefreshCw, Server, Shapes, Undo2, Upload, X } from "lucide-react";

import ActivosTable from "../../components/ActivosExpuestos/ActivosTable";
import EquipoDrawer from "../../components/ActivosExpuestos/EquipoDrawer";
import EquiposTable from "../../components/ActivosExpuestos/EquiposTable";
import FilaDrawer from "../../components/ActivosExpuestos/FilaDrawer";
import { Badge, ErrorBox, Select } from "../../components/ActivosExpuestos/ui";
import Pagination from "../../components/common/Pagination";
import { getInventario, getInventarioEquipos } from "../../services/activosExpuestos/activosExpuestosApi";
import { textoCorrelacion } from "../../components/ActivosExpuestos/correlacionTexto";

// Subtabla de un equipo: solo los datos de cada aplicación (los de red están en el encabezado).
const APP_COLUMNS = ["aplicacion", "version", "fabricante", "tipo", "ruta", "comentario"];

// Vista principal (un equipo por fila) y vista de aplicaciones (?equipo=...).
const EQUIPO_KEYS = ["q", "waf", "dominio", "tipo", "comentario"];
const APP_KEYS = ["q", "equipo", "aplicacion", "version", "tipo", "comentario"];
// Filtros que ponen las etiquetas de las tarjetas (un clic los aplica, otro los quita).
const PICK_KEYS = ["waf", "dominio", "comentario", "tipo"];
const PAGE_SIZE = 25;
const EQUIPOS_PAGE_SIZE = 50;
const NETWORK_FIELDS = ["equipo", "dominio", "ip_waf", "ip_publica", "ip_principal"];

const fmt = (value) => (value == null ? "—" : Number(value).toLocaleString("es-EC"));

// Igual que es_waf del backend: vacío, N/A, NA, guiones, NO o SIN WAF = sin WAF.
const NO_WAF = new Set(["", "N/A", "NA", "-", "--", "---", "NO", "SIN WAF"]);

// IP WAF del encabezado: cada publicación con su IP o la etiqueta Sin WAF.
function IpWaf({ value }) {
  const partes = (value || "").split("|").map((p) => p.trim());
  return (
    <span className="flex flex-wrap items-center gap-1.5">
      {partes.map((p, i) => (
        <span key={i} className="inline-flex items-center gap-1.5">
          {i > 0 && <span className="text-slate-300">|</span>}
          {NO_WAF.has(p.toUpperCase()) ? <Badge color="red">Sin WAF</Badge> : p}
        </span>
      ))}
    </span>
  );
}

// Tarjetas informativas (mismo estilo que Inventario de Assets).
function buildCards(r) {
  return [
    {
      key: "equipos", label: "Equipos expuestos", value: r?.equipos?.total, icon: Server, color: "bg-rose-600",
      params: {},
      detail: [
        { label: "Con WAF", dot: "bg-cyan-500", value: r?.equipos?.con_waf, params: { waf: "con" } },
        { label: "Sin WAF", dot: "bg-red-500", value: r?.equipos?.sin_waf, params: { waf: "sin" } },
        { label: "Con dominio", dot: "bg-blue-500", value: r?.equipos?.con_dominio, params: { dominio: "con" } },
        { label: "Sin dominio", dot: "bg-slate-300", value: r?.equipos?.sin_dominio, params: { dominio: "sin" } },
      ],
    },
    {
      key: "aplicaciones", label: "Aplicaciones registradas", value: r?.aplicaciones?.total, icon: AppWindow, color: "bg-emerald-600",
      params: {},
      detail: [
        { label: "Con WAF", dot: "bg-cyan-500", value: r?.aplicaciones?.con_waf, params: { waf: "con" } },
        { label: "Sin WAF", dot: "bg-red-500", value: r?.aplicaciones?.sin_waf, params: { waf: "sin" } },
        { label: "Dados de baja", dot: "bg-amber-400", value: r?.equipos?.dados_de_baja, params: { comentario: "baja" } },
        { label: "Sin comentario", dot: "bg-slate-300", value: r?.aplicaciones?.sin_comentario, params: { comentario: "sin" } },
      ],
    },
    {
      key: "dominios", label: "Dominios", value: r?.dominios?.total, icon: Globe, color: "bg-blue-600",
      params: { dominio: "con" },
      detail: [
        { label: "Con WAF", dot: "bg-cyan-500", value: r?.dominios?.con_waf, params: { dominio: "con", waf: "con" } },
        { label: "Sin WAF", dot: "bg-red-500", value: r?.dominios?.sin_waf, params: { dominio: "con", waf: "sin" } },
      ],
    },
    {
      key: "tipos", label: "Tipos de aplicación", value: r?.tipos?.total, icon: Shapes, color: "bg-violet-600",
      params: {},
      detail: (r?.tipos?.top ?? []).map((t, i) => ({
        label: t.tipo, dot: ["bg-violet-500", "bg-fuchsia-400", "bg-indigo-400", "bg-purple-300"][i], value: t.total, params: { tipo: t.tipo },
      })),
    },
  ];
}

// Mantiene en el desplegable el valor elegido aunque todavía no lleguen las opciones.
const conElegido = (opciones, elegido) =>
  !elegido || (opciones || []).some((o) => o.toLowerCase() === elegido.toLowerCase()) ? opciones || [] : [elegido, ...(opciones || [])];

export default function Inventario() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const equipo = searchParams.get("equipo") || "";
  const desdeCve = searchParams.get("desde_cve") || "";
  const vistaApps = Boolean(equipo);
  const keys = vistaApps ? APP_KEYS : EQUIPO_KEYS;
  const filters = Object.fromEntries([...new Set([...APP_KEYS, ...EQUIPO_KEYS])].map((k) => [k, searchParams.get(k) || ""]));
  const page = Number(searchParams.get("page") || 1);
  const [search, setSearch] = useState(filters.q);
  const [rawData, setData] = useState(null);
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState(null);
  const [editEquipo, setEditEquipo] = useState(null);
  const [creating, setCreating] = useState(false);
  const [notice, setNotice] = useState("");

  // Datos de la otra vista (justo después de cambiar de vista) no se muestran.
  const data = rawData?.vista === (vistaApps ? "apps" : "equipos") ? rawData : null;
  const cargando = loading || !data;

  // Solo los parámetros de la vista actual disparan la consulta.
  const queryKey = new URLSearchParams(keys.concat("page").flatMap((k) => (searchParams.get(k) ? [[k, searchParams.get(k)]] : []))).toString();

  // Cada respuesta se guarda con la vista a la que pertenece; si llega tarde una respuesta de una
  // consulta anterior, se descarta (así la tabla de equipos nunca recibe filas de aplicaciones).
  const ultimaConsulta = useRef(0);
  const load = useCallback(() => {
    const id = ++ultimaConsulta.current;
    setLoading(true);
    const params = Object.fromEntries(new URLSearchParams(queryKey));
    const vista = params.equipo ? "apps" : "equipos";
    const request = params.equipo
      ? getInventario({ ...params, page_size: PAGE_SIZE })
      : getInventarioEquipos({ ...params, page_size: EQUIPOS_PAGE_SIZE });
    request
      .then((r) => { if (id === ultimaConsulta.current) { setData({ ...r, vista }); setError(""); } })
      .catch((err) => { if (id === ultimaConsulta.current) setError(err.message); })
      .finally(() => { if (id === ultimaConsulta.current) setLoading(false); });
  }, [queryKey]);

  useEffect(() => {
    load();
  }, [load]);

  // Encabezado de la subtabla: datos de red del equipo (sin la búsqueda, para que no se vacíe).
  const loadInfo = useCallback(() => {
    if (!equipo) { setInfo(null); return; }
    getInventario({ equipo, page_size: 1 })
      .then((r) => setInfo({ fila: r.items[0] ?? null, total: r.total }))
      .catch(() => setInfo(null));
  }, [equipo]);

  useEffect(() => {
    loadInfo();
  }, [loadInfo]);

  const updateParams = useCallback((changes) => {
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)));
      if (!("page" in changes)) next.delete("page");
      return next;
    });
  }, [setSearchParams]);

  // Búsqueda con pequeña espera para no consultar en cada tecla.
  useEffect(() => {
    if (search === filters.q) return undefined;
    const timer = setTimeout(() => updateParams({ q: search }), 350);
    return () => clearTimeout(timer);
  }, [search, filters.q, updateParams]);

  const abrirEquipo = (e) => { setNotice(""); updateParams({ equipo: e.equipo, waf: "", dominio: "" }); };
  const volverAEquipos = () => { setNotice(""); updateParams({ equipo: "", desde_cve: "", aplicacion: "", version: "" }); };

  const isPicked = (params) =>
    Object.keys(params).length > 0 && PICK_KEYS.every((k) => (params[k] || "") === filters[k]);
  const togglePick = (params) => {
    const off = isPicked(params) || !Object.keys(params).length;
    updateParams(Object.fromEntries(PICK_KEYS.map((k) => [k, off ? "" : params[k] || ""])));
  };

  // Alta rápida: dentro de un equipo, el formulario trae sus datos de red.
  const plantilla = vistaApps && info?.fila
    ? Object.fromEntries(NETWORK_FIELDS.map((k) => [k, info.fila[k] ?? ""]))
    : undefined;

  const totalPages = data ? Math.ceil(data.total / (vistaApps ? PAGE_SIZE : EQUIPOS_PAGE_SIZE)) : 0;
  const hasFilters = keys.some((k) => k !== "equipo" && filters[k]);
  const cards = buildCards(data?.resumen);
  const fila = info?.fila;

  return (
    <div className="space-y-6 pb-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-rose-600">Activos expuestos</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">{vistaApps ? equipo : "Inventario"}</h1>
          <p className="mt-2 text-sm text-slate-500">
            {vistaApps
              ? "Aplicaciones instaladas en este equipo. Haz clic en una fila para editarla o eliminarla."
              : "Un equipo por fila con sus dominios. «Ver aplicaciones» abre lo instalado en el equipo; el lápiz edita dominio, WAF, IPs y comentario."}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {desdeCve && (
            <button type="button" onClick={() => navigate(`/activos-expuestos/cves?detalle=${encodeURIComponent(desdeCve)}`)}
              className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-semibold text-white hover:bg-slate-800">
              <Undo2 size={17} /> Regresar al CVE
            </button>
          )}
          {vistaApps && (
            <button type="button" onClick={volverAEquipos}
              className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
              <ArrowLeft size={17} /> Todos los equipos
            </button>
          )}
          <Link to="/activos-expuestos/upload"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
            <Upload size={17} /> Cargar archivo
          </Link>
          <button type="button" onClick={() => { setNotice(""); setCreating(true); }}
            className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white hover:bg-emerald-700">
            <Plus size={17} /> {vistaApps ? "Nueva aplicación" : "Nuevo registro"}
          </button>
          <button type="button" onClick={() => { load(); loadInfo(); }} disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-3 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50">
            <RefreshCw size={17} className={loading ? "animate-spin" : ""} /> Actualizar
          </button>
        </div>
      </div>

      {!vistaApps && (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {cards.map(({ key, label, value, icon: Icon, color, params, detail }) => (
            <div key={key} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
              <button type="button" onClick={() => togglePick(params)}
                title={Object.keys(params).length ? `Ver ${label.toLowerCase()} en la tabla` : "Quitar el filtro de las etiquetas"}
                className={`-m-2 block w-[calc(100%+1rem)] rounded-xl p-2 text-left transition hover:bg-slate-50 ${isPicked(params) ? "bg-rose-50 ring-2 ring-rose-400" : ""}`}>
                <div className={`mb-3 flex h-12 w-12 items-center justify-center rounded-full ${color} text-white`}>
                  <Icon size={24} />
                </div>
                <p className="text-sm font-medium text-slate-600">{label}</p>
                <p className="mt-1 text-3xl font-bold text-slate-900">{fmt(value)}</p>
              </button>
              <div className="mt-4 grid grid-cols-2 gap-2 border-t border-slate-100 pt-3 text-xs">
                {detail.map((d) => (
                  <button type="button" key={d.label} onClick={() => togglePick(d.params)}
                    title={`Ver ${d.label.toLowerCase()} en la tabla`}
                    className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left transition ${
                      isPicked(d.params) ? "bg-rose-50 ring-2 ring-rose-400" : "bg-slate-50 hover:bg-slate-100"}`}>
                    <span className="flex min-w-0 items-center gap-1.5 text-slate-500">
                      <span className={`h-2 w-2 shrink-0 rounded-full ${d.dot}`} />
                      <span className="truncate">{d.label}</span>
                    </span>
                    <span className="font-bold text-slate-900">{fmt(d.value)}</span>
                  </button>
                ))}
                {detail.length === 0 && <p className="col-span-2 px-1 text-slate-400">Sin datos.</p>}
              </div>
            </div>
          ))}
        </div>
      )}

      {vistaApps && fila && (
        <div className="flex flex-wrap items-start gap-x-8 gap-y-3 rounded-2xl border border-slate-200 bg-white p-5 text-sm">
          {[["Dominio", fila.dominio], ["IP WAF", <IpWaf key="w" value={fila.ip_waf} />], ["IP pública", fila.ip_publica], ["IP principal", fila.ip_principal]].map(([l, v]) => (
            <div key={l} className="min-w-32 max-w-md">
              <p className="text-xs font-bold uppercase text-slate-400">{l}</p>
              <div className="mt-0.5 whitespace-pre-line break-words text-slate-800">{v || "—"}</div>
            </div>
          ))}
          <div>
            <p className="text-xs font-bold uppercase text-slate-400">Aplicaciones</p>
            <p className="mt-0.5 font-bold text-slate-900">{fmt(info.total)}</p>
          </div>
        </div>
      )}

      <div className="flex flex-wrap items-end gap-4 rounded-2xl border border-slate-200 bg-white p-4">
        <label className="flex min-w-64 flex-[2] flex-col gap-1 text-xs font-bold text-slate-500">
          Buscar
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={vistaApps ? "Aplicación, versión, fabricante, ruta, comentario…" : "Equipo, dominio, IP o una aplicación (ej.: php)…"}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-normal text-slate-800"
          />
        </label>
        {vistaApps ? (
          <>
            {/* Al cambiar la aplicación se limpia la versión: las versiones dependen de la aplicación. */}
            <Select label="Aplicación" value={filters.aplicacion} onChange={(v) => updateParams({ aplicacion: v, version: "" })}
              options={conElegido(data?.opciones?.aplicacion, filters.aplicacion)} allLabel="Todas" />
            <Select label="Versión" value={filters.version} onChange={(v) => updateParams({ version: v })}
              options={conElegido(data?.opciones?.version, filters.version)} allLabel="Todas" />
            <Select label="Tipo" value={filters.tipo} onChange={(v) => updateParams({ tipo: v })} options={data?.opciones?.tipo || []} />
          </>
        ) : (
          <>
            <Select label="WAF" value={filters.waf} onChange={(v) => updateParams({ waf: v })} options={[]}
              extra={[{ value: "con", label: "Con WAF" }, { value: "sin", label: "Sin WAF" }]} />
            <Select label="Dominio" value={filters.dominio} onChange={(v) => updateParams({ dominio: v })} options={[]}
              extra={[{ value: "con", label: "Con dominio" }, { value: "sin", label: "Sin dominio" }]} />
          </>
        )}
        {hasFilters && (
          <button
            type="button"
            onClick={() => { setSearch(""); updateParams(Object.fromEntries(keys.filter((k) => k !== "equipo").map((k) => [k, ""]))); }}
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm"
          >
            Limpiar filtros
          </button>
        )}
      </div>

      {notice && (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700">
          <CheckCircle2 size={19} />
          <span className="flex-1">{notice}</span>
          <button type="button" onClick={() => setNotice("")} aria-label="Cerrar aviso" className="rounded p-1 hover:bg-emerald-100">
            <X size={16} />
          </button>
        </div>
      )}
      <ErrorBox message={error} />
      <p className="text-sm text-slate-500">
        {data ? `${data.total.toLocaleString("es-EC")} ${vistaApps ? "aplicaciones" : "equipos"}${filters.q ? ` que coinciden con «${filters.q}»` : ""}` : ""}
      </p>

      {vistaApps ? (
        <ActivosTable
          items={data?.items || []}
          columns={APP_COLUMNS}
          loading={cargando && !error}
          onRowClick={(row) => { setNotice(""); setSelected(row); }}
          emptyMessage={hasFilters ? "Ninguna aplicación de este equipo coincide con los filtros." : "Este equipo no tiene aplicaciones registradas."}
        />
      ) : (
        <EquiposTable
          items={data?.items || []}
          loading={cargando && !error}
          busqueda={filters.q}
          onOpen={abrirEquipo}
          onEdit={(e) => { setNotice(""); setEditEquipo(e); }}
          emptyMessage={hasFilters ? "Ningún equipo coincide con los filtros." : "La tabla aplicaciones_expuestas_activos está vacía."}
        />
      )}
      <Pagination currentPage={page} totalPages={totalPages} onPageChange={(p) => updateParams({ page: String(p) })} />

      {selected && (
        <FilaDrawer
          key={selected.id}
          fila={selected}
          onClose={() => setSelected(null)}
          onSaved={(item) => {
            setSelected(item);
            load();
            loadInfo();
          }}
          onDeleted={(f, corr) => {
            setSelected(null);
            setNotice(`Registro de ${f.equipo} (${f.aplicacion || "sin aplicación"}) eliminado. Queda en el historial de cambios. ${
              corr && (corr.retirados || corr.error) ? textoCorrelacion(corr) : ""}`.trim());
            load();
            loadInfo();
          }}
        />
      )}
      {creating && (
        <FilaDrawer
          creating
          plantilla={plantilla}
          onClose={() => setCreating(false)}
          onSaved={(item, message) => {
            setCreating(false);
            setNotice(`${message} Equipo: ${item?.equipo ?? ""}.`);
            load();
            loadInfo();
          }}
        />
      )}
      {editEquipo && (
        <EquipoDrawer
          equipo={editEquipo}
          onClose={() => setEditEquipo(null)}
          onSaved={(r) => {
            setEditEquipo(null);
            setNotice(r.actualizado
              ? `Equipo ${r.equipo} actualizado en ${fmt(r.registros)} filas (${r.campos.join(", ")}). Queda en el historial de cambios. ${
                r.correlacion ? textoCorrelacion(r.correlacion) : ""}`.trim()
              : "No se detectaron cambios.");
            load();
          }}
        />
      )}
    </div>
  );
}
