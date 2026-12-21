import { Fragment, useCallback, useEffect, useState } from "react";
import { Bot, ChevronDown, ChevronRight, ExternalLink, Search, X } from "lucide-react";

import {
  configurarProductoRpa, ejecutarRpaCves, getEjecucionRpaCves, getRpaCves,
} from "../../services/activosExpuestos/activosExpuestosApi";
import { formatDateTime } from "../../utils/dateTime";
import { CriticidadBadge } from "./cveEstados";

const fmt = (n) => Number(n ?? 0).toLocaleString("es-MX");
const fecha = (v) => formatDateTime(v, { seconds: false, assumeUtc: false });
const ACCIONES = {
  CREADO: ["Creado", "bg-emerald-100 text-emerald-700"],
  POR_CREAR: ["Se crearía", "bg-violet-100 text-violet-700"],
  OMITIDO: ["Ya estaba", "bg-slate-100 text-slate-600"],
};

/** Lista de CVEs encontrados en una ejecución (o en la vista previa). */
function ListaCves({ lista }) {
  if (!lista?.length) return <p className="text-sm text-slate-500">No apareció ningún CVE de los productos vigilados que afecte a equipos del inventario.</p>;
  return (
    <div className="overflow-x-auto rounded-xl border border-slate-200">
      <table className="w-full text-left text-xs">
        <thead className="bg-slate-50 text-slate-500">
          <tr>{["Resultado", "CVE", "Producto", "Severidad", "Equipos", "Publicado"].map((h) => <th key={h} className="whitespace-nowrap px-3 py-2">{h}</th>)}</tr>
        </thead>
        <tbody>
          {lista.map((f) => {
            const [txt, cls] = ACCIONES[f.accion] ?? [f.accion, "bg-slate-100 text-slate-600"];
            return (
              <tr key={`${f.cve}-${f.producto}`} className="border-t border-slate-100 align-top">
                <td className="px-3 py-1.5">
                  <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${cls}`}>{txt}</span>
                  {f.id_origen && <span className="mt-0.5 block text-[11px] font-semibold text-slate-600">{f.id_origen}</span>}
                </td>
                <td className="px-3 py-1.5">
                  <a href={f.url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 font-semibold text-rose-600 hover:underline">
                    {f.cve} <ExternalLink size={11} />
                  </a>
                  <span className="block max-w-md text-[11px] text-slate-500">{f.titulo}</span>
                </td>
                <td className="px-3 py-1.5 text-slate-700">{f.producto}</td>
                <td className="px-3 py-1.5"><CriticidadBadge value={f.criticidad} cvss={f.cvss} /></td>
                <td className="whitespace-nowrap px-3 py-1.5 text-slate-700">
                  {fmt(f.equipos)} <span className="text-[11px] text-red-700">({fmt(f.en_rango)} en rango)</span>
                </td>
                <td className="whitespace-nowrap px-3 py-1.5 text-slate-500">{fecha(f.publicado)}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** RPA de CVEs desde GCVE: estado, «Buscar ahora» con vista previa, ejecuciones y productos vigilados. */
export default function RpaGcve({ onClose, onCreated }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [abierta, setAbierta] = useState(null); // {id, lista}
  const [aliasDraft, setAliasDraft] = useState({});

  const load = useCallback(async () => {
    try {
      setData(await getRpaCves());
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const buscar = async (guardar) => {
    setBusy(guardar ? "guardar" : "buscar");
    setError("");
    try {
      const r = await ejecutarRpaCves({ guardar });
      if (r.estado === "ERROR") setError(r.error);
      if (guardar) {
        setResult(r);
        setPreview(null);
        if (r.creados) onCreated?.();
      } else {
        setPreview(r);
        setResult(null);
      }
      load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const verEjecucion = async (id) => {
    if (abierta?.id === id) { setAbierta(null); return; }
    try {
      const r = await getEjecucionRpaCves(id);
      setAbierta({ id, lista: r.lista });
    } catch (err) {
      setError(err.message);
    }
  };

  const guardarProducto = async (producto, cambios) => {
    setBusy(`p:${producto}`);
    setError("");
    try {
      await configurarProductoRpa({ producto, ...cambios });
      setAliasDraft((d) => Object.fromEntries(Object.entries(d).filter(([k]) => k !== producto)));
      await load();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const r = result ?? preview;
  const porCrear = preview ? preview.lista.filter((f) => f.accion === "POR_CREAR").length : 0;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40" onClick={() => !busy && onClose()}>
      <aside role="dialog" aria-modal="true" aria-label="Búsqueda automática de CVEs" onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-5xl space-y-5 overflow-y-auto bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold text-rose-600">CVEs</p>
            <h2 className="mt-1 flex items-center gap-2 text-xl font-bold text-slate-900"><Bot size={22} /> Búsqueda automática de CVEs (GCVE)</h2>
            <p className="mt-1 max-w-3xl text-sm text-slate-500">
              Lee los CVEs nuevos publicados en <a href="https://db.gcve.eu/vuln/" target="_blank" rel="noreferrer noopener" className="text-rose-600 hover:underline">db.gcve.eu</a> y
              crea solo los de productos vigilados que tengan equipos en el inventario. Llena código, nombre, producto, severidad, CVSS,
              trama, versiones y equipos; responsable, dueño, acciones, remediación y observación quedan a mano. Los CVEs que ya están en la
              plataforma no se tocan.
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={!!busy} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar"><X size={22} /></button>
        </div>

        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        {!data && !error && <p className="text-sm text-slate-500">Cargando…</p>}

        {data && (
          <>
            <section className="grid gap-3 sm:grid-cols-3">
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-xs text-slate-500">Ejecución automática</p>
                <p className="text-lg font-bold text-slate-800">{data.programacion.activo ? `Todos los días, ${data.programacion.hora}` : "Apagada"}</p>
              </div>
              <div className="rounded-xl border border-slate-200 p-3">
                <p className="text-xs text-slate-500">La próxima búsqueda lee lo publicado desde</p>
                <p className="text-lg font-bold text-slate-800">{fecha(data.proximo_desde)}</p>
              </div>
              <div className="flex flex-col justify-center gap-2 rounded-xl border border-violet-200 bg-violet-50 p-3">
                <button type="button" onClick={() => buscar(false)} disabled={!!busy}
                  className="inline-flex items-center justify-center gap-2 rounded-lg bg-violet-600 px-3 py-2 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50">
                  <Search size={15} /> {busy === "buscar" ? "Buscando en GCVE…" : "Buscar ahora (vista previa)"}
                </button>
                <p className="text-[11px] text-violet-900">Primero muestra qué se crearía; no guarda nada hasta confirmar.</p>
              </div>
            </section>

            {r && (
              <section className="space-y-3 rounded-2xl border border-slate-200 p-4">
                <p className={`text-xs font-semibold ${result ? "text-emerald-700" : "text-rose-600"}`}>
                  {result ? "BÚSQUEDA GUARDADA" : "VISTA PREVIA · TODAVÍA NO SE GUARDA NADA"} · publicados del {fecha(r.desde)} al {fecha(r.hasta)}
                </p>
                <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                  {[["CVEs publicados leídos", r.revisados, "text-slate-800"], ["Coinciden con el inventario", r.coincidencias, "text-violet-700"],
                    [result ? "Creados" : "Se crearían", result ? r.creados : porCrear, "text-emerald-700"], ["Ya estaban en la plataforma", r.omitidos, "text-slate-600"]].map(([l, v, c]) => (
                    <div key={l} className="rounded-xl border border-slate-200 p-3">
                      <p className="text-xs text-slate-500">{l}</p>
                      <p className={`text-xl font-bold ${c}`}>{fmt(v)}</p>
                    </div>
                  ))}
                </div>
                <ListaCves lista={r.lista} />
                {preview && preview.estado === "OK" && (
                  <div className="flex justify-end">
                    <button type="button" onClick={() => buscar(true)} disabled={!!busy || !porCrear}
                      className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
                      {busy === "guardar" ? "Creando…" : porCrear ? `Crear ${porCrear} CVE(s)` : "No hay CVEs por crear"}
                    </button>
                  </div>
                )}
              </section>
            )}

            <section className="space-y-2">
              <h3 className="text-sm font-bold text-slate-800">Últimas ejecuciones</h3>
              {data.ultimas.length === 0 ? (
                <p className="text-sm text-slate-500">Todavía no hay ejecuciones. La primera lee los CVEs publicados desde hoy.</p>
              ) : (
                <div className="overflow-x-auto rounded-xl border border-slate-200">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-500">
                      <tr>{["", "Inicio", "Tipo", "Resultado", "Publicados desde – hasta", "Leídos", "Coinciden", "Creados", "Ya estaban"].map((h) => (
                        <th key={h} className="whitespace-nowrap px-3 py-2">{h}</th>))}</tr>
                    </thead>
                    <tbody>
                      {data.ultimas.map((e) => (
                        <Fragment key={e.id}>
                          <tr className="cursor-pointer border-t border-slate-100 hover:bg-slate-50" onClick={() => verEjecucion(e.id)}>
                            <td className="px-2 py-1.5 text-slate-400">{abierta?.id === e.id ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</td>
                            <td className="whitespace-nowrap px-3 py-1.5 text-slate-700">{fecha(e.inicio)}</td>
                            <td className="whitespace-nowrap px-3 py-1.5 text-slate-600">
                              {e.origen === "PROGRAMADA" ? "Automática" : `Manual · ${e.usuario ?? ""}`}{e.simulado ? " (vista previa)" : ""}
                            </td>
                            <td className="px-3 py-1.5">
                              <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${e.estado === "OK" ? "bg-emerald-100 text-emerald-700" : "bg-red-100 text-red-700"}`}>
                                {e.estado === "OK" ? "Correcta" : "Error"}
                              </span>
                              {e.error && <span className="block max-w-xs text-[11px] text-red-700">{e.error}</span>}
                            </td>
                            <td className="whitespace-nowrap px-3 py-1.5 text-slate-500">{fecha(e.desde)} – {fecha(e.hasta)}</td>
                            <td className="px-3 py-1.5">{fmt(e.revisados)}</td>
                            <td className="px-3 py-1.5 text-violet-700">{fmt(e.coincidencias)}</td>
                            <td className="px-3 py-1.5 font-semibold text-emerald-700">{fmt(e.creados)}</td>
                            <td className="px-3 py-1.5 text-slate-600">{fmt(e.omitidos)}</td>
                          </tr>
                          {abierta?.id === e.id && (
                            <tr><td colSpan={9} className="bg-slate-50 p-3"><ListaCves lista={abierta.lista} /></td></tr>
                          )}
                        </Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="space-y-2">
              <h3 className="text-sm font-bold text-slate-800">Productos vigilados</h3>
              <p className="text-xs text-slate-500">
                Un CVE entra solo si el producto afectado coincide exactamente con uno de estos nombres y hay equipos del inventario con el producto.
                Si un fabricante publica con otro nombre, agréguelo en «Otros nombres en GCVE» (separados por coma).
              </p>
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>{["Vigilar", "Producto", "Equipos en el inventario", "Nombres en GCVE", "Otros nombres en GCVE"].map((h) => (
                      <th key={h} className="whitespace-nowrap px-3 py-2">{h}</th>))}</tr>
                  </thead>
                  <tbody>
                    {data.productos.map((p) => {
                      const draft = aliasDraft[p.producto];
                      const cambiado = draft !== undefined && draft !== p.alias_extra;
                      return (
                        <tr key={p.producto} className={`border-t border-slate-100 ${p.equipos ? "" : "text-slate-400"}`}>
                          <td className="px-3 py-1.5">
                            <input type="checkbox" checked={p.activo} disabled={!!busy}
                              onChange={(e) => guardarProducto(p.producto, { activo: e.target.checked })}
                              aria-label={`Vigilar ${p.producto}`} className="h-4 w-4 accent-violet-600" />
                          </td>
                          <td className="whitespace-nowrap px-3 py-1.5 font-semibold">{p.producto}</td>
                          <td className="px-3 py-1.5">{p.equipos ? fmt(p.equipos) : "Ninguno (no entra nada)"}</td>
                          <td className="px-3 py-1.5 text-slate-500">{p.alias.join(", ")}</td>
                          <td className="px-3 py-1.5">
                            <div className="flex gap-1">
                              <input value={draft ?? p.alias_extra} disabled={!!busy} placeholder="—"
                                onChange={(e) => setAliasDraft((d) => ({ ...d, [p.producto]: e.target.value }))}
                                className="w-48 rounded border border-slate-300 px-2 py-1 text-xs" />
                              {cambiado && (
                                <button type="button" disabled={!!busy} onClick={() => guardarProducto(p.producto, { alias_extra: draft })}
                                  className="rounded bg-slate-900 px-2 py-1 text-[11px] font-semibold text-white disabled:opacity-50">Guardar</button>
                              )}
                            </div>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}
      </aside>
    </div>
  );
}
