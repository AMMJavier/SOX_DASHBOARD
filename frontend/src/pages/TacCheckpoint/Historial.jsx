import { Fragment, useEffect, useState } from "react";
import { ChevronDown, ChevronUp, History, Search } from "lucide-react";

import Pagination from "../../components/common/Pagination";
import ScrollX from "../../components/common/ScrollX";
import { CAMPOS, ENTIDADES } from "../../components/TacCheckpoint/campos";
import { ErrorBox, EstadoBadge } from "../../components/TacCheckpoint/ui";
import { getHistorial, getHistorialPorRequerimiento } from "../../services/tacCheckpoint/tacCheckpointApi";
import { formatDateTime } from "../../utils/dateTime";

const PAGE_SIZE = 25;
const DETALLE_PAGE_SIZE = 50;
const OPERACIONES = {
  CREACION: { label: "Creación", css: "bg-blue-100 text-blue-700" },
  EDICION: { label: "Edición", css: "bg-amber-100 text-amber-800" },
  ELIMINACION: { label: "Eliminación", css: "bg-red-100 text-red-700" },
  EVIDENCIA_CARGA: { label: "Evidencia adjuntada", css: "bg-emerald-100 text-emerald-700" },
  EVIDENCIA_ELIMINACION: { label: "Evidencia eliminada", css: "bg-slate-200 text-slate-700" },
};

function Operacion({ value }) {
  const op = OPERACIONES[value] || { label: value || "—", css: "bg-slate-100 text-slate-600" };
  return <span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${op.css}`}>{op.label}</span>;
}

function Valor({ value, tono }) {
  if (!value) return <span className="text-slate-300">—</span>;
  const css = tono === "antes" ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700";
  return (
    <span className={`inline-block max-w-full whitespace-pre-line break-words rounded-md px-2 py-1 ${css}`} title={value}>
      <span className="line-clamp-4">{value}</span>
    </span>
  );
}

const fechaHora = (v) => formatDateTime(v, { seconds: false });

export default function Historial() {
  const [q, setQ] = useState("");
  const [busqueda, setBusqueda] = useState("");
  const [operacion, setOperacion] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [abierto, setAbierto] = useState(null);
  const [detalles, setDetalles] = useState({});

  useEffect(() => {
    const t = setTimeout(() => { setBusqueda(q); setPage(1); }, 400);
    return () => clearTimeout(t);
  }, [q]);

  useEffect(() => {
    let vigente = true;
    getHistorialPorRequerimiento({ q: busqueda, operacion, page, page_size: PAGE_SIZE })
      .then((r) => { if (vigente) { setData(r); setError(""); } })
      .catch((err) => { if (vigente) setError(err.message); });
    return () => { vigente = false; };
  }, [busqueda, operacion, page]);

  async function cargarDetalle(grupo, pagina = 1) {
    setDetalles((d) => ({ ...d, [grupo]: { ...d[grupo], loading: true, error: "" } }));
    try {
      const r = await getHistorial({ grupo, page: pagina, page_size: DETALLE_PAGE_SIZE });
      setDetalles((d) => ({
        ...d,
        [grupo]: {
          items: pagina === 1 ? r.items : [...(d[grupo]?.items || []), ...r.items],
          total: r.total, page: pagina, loading: false, error: "",
        },
      }));
    } catch (err) {
      setDetalles((d) => ({ ...d, [grupo]: { ...d[grupo], loading: false, error: err.message || "No se pudo consultar el detalle." } }));
    }
  }

  function alternar(grupo) {
    if (abierto === grupo) { setAbierto(null); return; }
    setAbierto(grupo);
    // Se vuelve a consultar al abrir para que el detalle esté al día.
    void cargarDetalle(grupo);
  }

  const items = data?.items || [];

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Historial de cambios</h1>
        <p className="text-sm text-slate-500">Altas, ediciones, eliminaciones y evidencias de los casos TAC (quién y cuándo).</p>
      </div>

      <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <label className="flex min-w-64 flex-[2] flex-col gap-1 text-xs font-bold text-slate-500">
          Buscar
          <span className="relative">
            <Search size={16} className="absolute left-3 top-2.5 text-slate-400" />
            <input className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm font-normal" value={q}
              onChange={(e) => setQ(e.target.value)} placeholder="Requerimiento, usuario o valor" />
          </span>
        </label>
        <label className="flex min-w-52 flex-1 flex-col gap-1 text-xs font-bold text-slate-500">
          Operación
          <select className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal" value={operacion}
            onChange={(e) => { setOperacion(e.target.value); setPage(1); }}>
            <option value="">Todas</option>
            {Object.entries(OPERACIONES).map(([k, o]) => <option key={k} value={k}>{o.label}</option>)}
          </select>
        </label>
      </div>

      <ErrorBox message={error} />

      <section className="overflow-clip rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-start gap-3 border-b border-slate-200 p-5">
          <div className="rounded-xl bg-emerald-100 p-2.5 text-emerald-700"><History size={20} /></div>
          <div>
            <h2 className="font-semibold text-slate-900">Requerimientos con historial</h2>
            <p className="mt-1 text-xs text-slate-500">
              Selecciona «Ver cambios» para consultar fecha, operación, campo, valor anterior y valor nuevo.
              {data ? ` ${data.total} requerimiento${data.total === 1 ? "" : "s"}.` : ""}
            </p>
          </div>
        </div>
        <ScrollX>
          <table className="w-full min-w-[900px] text-left text-sm">
            <thead className="bg-slate-100 text-xs text-slate-600">
              <tr>
                <th className="px-4 py-4">Requerimiento</th>
                <th className="px-4 py-4">Última modificación</th>
                <th className="px-4 py-4">Cambios</th>
                <th className="px-4 py-4">Último usuario / operación</th>
                <th className="px-4 py-4 text-right">Detalle</th>
              </tr>
            </thead>
            <tbody>
              {!data && !error && <tr><td colSpan={5} className="py-12 text-center text-slate-500">Cargando historial...</td></tr>}
              {data && items.length === 0 && (
                <tr><td colSpan={5} className="py-12 text-center text-slate-500">No se encontraron movimientos.</td></tr>
              )}
              {items.map((item) => {
                const isOpen = abierto === item.grupo;
                const info = detalles[item.grupo];
                return (
                  <Fragment key={item.grupo}>
                    <tr className="border-t border-slate-100 hover:bg-emerald-50/40">
                      <td className="px-4 py-4">
                        <p className="font-semibold text-slate-900">{item.numero_requerimiento || "—"}</p>
                        <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                          {item.caso_id ? <span>Caso #{item.caso_id}</span> : null}
                          {ENTIDADES[item.entidad] && (
                            <span className={`rounded-full px-2 py-0.5 font-bold ${ENTIDADES[item.entidad].badge}`}>{ENTIDADES[item.entidad].label}</span>
                          )}
                          {item.estado_actual
                            ? <EstadoBadge estado={item.estado_actual} />
                            : item.eliminado
                              ? <span className="rounded-full bg-red-100 px-2.5 py-0.5 font-bold text-red-700">Eliminado</span>
                              : null}
                        </div>
                      </td>
                      <td className="whitespace-nowrap px-4 py-4 text-slate-700">
                        {fechaHora(item.ultima_fecha)}
                        <p className="text-xs text-slate-400">Desde {fechaHora(item.primera_fecha)}</p>
                      </td>
                      <td className="px-4 py-4">
                        <span className="rounded-full bg-emerald-100 px-3 py-1 text-xs font-semibold text-emerald-700">{item.total_cambios}</span>
                      </td>
                      <td className="px-4 py-4 text-slate-700">
                        {item.ultimo_usuario || "—"}
                        <p className="mt-1"><Operacion value={item.ultima_operacion} /></p>
                      </td>
                      <td className="px-4 py-4 text-right">
                        <button type="button" onClick={() => alternar(item.grupo)} aria-expanded={isOpen}
                          aria-label={`Ver cambios del requerimiento ${item.numero_requerimiento || item.grupo}`}
                          className="inline-flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-semibold text-emerald-700 hover:bg-emerald-100">
                          {isOpen ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
                          {isOpen ? "Ocultar" : "Ver cambios"}
                        </button>
                      </td>
                    </tr>
                    {isOpen && (
                      <tr className="bg-slate-50">
                        <td colSpan={5} className="p-4 md:p-6">
                          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
                            <div className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-700">
                              Historial de cambios del requerimiento {item.numero_requerimiento || `#${item.grupo}`}
                            </div>
                            {info?.error && <p className="p-4 text-sm text-red-600">{info.error}</p>}
                            {!info?.items && !info?.error && <p className="p-4 text-sm text-slate-500">Consultando cambios...</p>}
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
                                      <th className="px-3 py-3">Usuario</th>
                                    </tr>
                                  </thead>
                                  <tbody>
                                    {info.items.map((h) => (
                                      <tr key={h.id} className="border-t border-slate-100 align-top">
                                        <td className="whitespace-nowrap px-3 py-3 text-slate-600">{fechaHora(h.fecha)}</td>
                                        <td className="px-3 py-3"><Operacion value={h.operacion} /></td>
                                        <td className="px-3 py-3 font-medium text-emerald-700">{CAMPOS[h.campo] || h.campo || "—"}</td>
                                        <td className="max-w-[260px] px-3 py-3"><Valor value={h.valor_anterior} tono="antes" /></td>
                                        <td className="max-w-[260px] px-3 py-3"><Valor value={h.valor_nuevo} tono="despues" /></td>
                                        <td className="px-3 py-3 text-slate-600">{h.usuario || "—"}</td>
                                      </tr>
                                    ))}
                                  </tbody>
                                </table>
                              </div>
                            )}
                            {info?.loading && info?.items && <p className="p-3 text-center text-xs text-slate-500">Cargando cambios...</p>}
                            {info?.items && info.items.length < info.total && (
                              <div className="border-t border-slate-100 p-3 text-center">
                                <button type="button" disabled={info.loading} onClick={() => cargarDetalle(item.grupo, info.page + 1)}
                                  className="rounded-lg border border-emerald-200 px-4 py-2 text-sm font-semibold text-emerald-700 hover:bg-emerald-50 disabled:opacity-50">
                                  Cargar más cambios ({info.items.length} de {info.total})
                                </button>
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
      </section>
      <Pagination currentPage={page} totalPages={data ? Math.ceil(data.total / PAGE_SIZE) : 0} onPageChange={setPage} />
    </div>
  );
}
