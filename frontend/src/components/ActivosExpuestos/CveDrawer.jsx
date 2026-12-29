import { Fragment, useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ExternalLink, FileSpreadsheet, FileText, Paperclip, Pencil, RefreshCw, Save, Trash2, X } from "lucide-react";

import { cambiarEstadoCve, compararCve, deleteCve, getCve, updateCve } from "../../services/activosExpuestos/activosExpuestosApi";
import { readStoredUser } from "../../services/authSession";
import { formatDateTime } from "../../utils/dateTime";
import { exportarAfectadosExcel, exportarAfectadosPdf } from "../../utils/activosExpuestos/exportAfectados";
import { APLICABILIDADES, CriticidadBadge, ESTADOS_CVE, EstadoCveBadge, ORDEN_ESTADOS } from "./cveEstados";
import { textoCorrelacion } from "./correlacionTexto";
import EvidenciaActivo from "./EvidenciaActivo";
import VersionesCve, { ImpactoCve } from "./VersionesCve";

const FUENTE_AUTOMATICA = "Inventario (automático)";

// Producto buscado en el inventario: el nombre conocido que aparezca ("PHP 5.4.16 CLI" → "php",
// "Otras compilaciones de Python 3" → "python"); si no hay, la primera palabra sin versión.
const PRODUCTOS = ["php", "python", "brotli", "openssl", "openssh", "nginx", "httpd", "apache", "tomcat", "java", "node", "weblogic", "windows"];
const productoBase = (v) => {
  const t = String(v || "").toLowerCase();
  return PRODUCTOS.find((p) => new RegExp(`\\b${p}\\b`).test(t)) ?? t.replace(/[\s/(]*\d.*$/, "").trim().split(/\s+/)[0] ?? "";
};
const inventarioUrl = (a, cveId) => {
  const params = new URLSearchParams({ equipo: a.equipo_inventario || a.equipo, desde_cve: String(cveId) });
  const q = productoBase(a.producto_detectado);
  if (q) params.set("q", q);
  return `/activos-expuestos/inventario?${params}`;
};

const show = (v) => (v === null || v === undefined || String(v).trim() === "" ? "—" : String(v));
const isUrl = (v) => /^https?:\/\//i.test(String(v || ""));

const EDIT_FIELDS = [
  ["servicio_afectado", "Servicio afectado"],
  ["producto_validado", "Producto validado"],
  ["impacto", "Impacto (una consecuencia por línea)"],
  ["trama_version_afectada", "Versiones afectadas (una por línea)"],
  ["versiones_afectadas", "Versiones en nuestros equipos"],
  ["version_corregida", "Versión corregida (una por línea)"],
  ["accion_preventiva", "Acción preventiva"],
  ["remediacion_definitiva", "Remediación definitiva"],
  ["observacion", "Observación"],
  ["criticidad", "Criticidad"],
  ["exposicion", "Exposición"],
  ["responsable_tecnico", "Responsable técnico"],
  ["duenio_aplicacion", "Dueño del servicio / aplicación"],
  ["proximo_paso", "Próximo paso / bloqueo"],
];
const SHORT_FIELDS = new Set(["criticidad", "exposicion", "responsable_tecnico", "duenio_aplicacion", "producto_validado"]);

// Resultado de comparar cada equipo con las versiones afectadas del CVE.
const CONFIANZA = {
  EN_RANGO: ["Afectado", "bg-red-100 text-red-700"],
  POR_VALIDAR: ["Por confirmar", "bg-amber-100 text-amber-800"],
  NO_AFECTADO: ["No afectado", "bg-emerald-100 text-emerald-700"],
};

// Descarga los equipos «Afectado» de este CVE. Solo lee: también lo usan los perfiles de solo lectura.
function ExportarAfectados({ cve, activos, onError }) {
  const [generando, setGenerando] = useState("");
  const afectados = activos.filter((a) => a.confianza === "EN_RANGO");
  const exportar = async (tipo, fn) => {
    setGenerando(tipo);
    onError("");
    try {
      await fn(cve, afectados);
    } catch {
      onError(`No se pudo generar el archivo ${tipo}.`);
    } finally {
      setGenerando("");
    }
  };
  const boton = (tipo, Icono, fn, cls) => (
    <button type="button" disabled={!!generando || !afectados.length} onClick={() => exportar(tipo, fn)}
      title={afectados.length ? `Descargar en ${tipo} los ${afectados.length} equipo(s) con versión afectada` : "No hay equipos con versión afectada"}
      className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold disabled:opacity-50 ${cls}`}>
      <Icono size={14} /> {generando === tipo ? "Generando…" : tipo}
    </button>
  );
  return (
    <>
      {boton("Excel", FileSpreadsheet, exportarAfectadosExcel, "border-emerald-600 text-emerald-700 hover:bg-emerald-50")}
      {boton("PDF", FileText, exportarAfectadosPdf, "border-red-600 text-red-700 hover:bg-red-50")}
    </>
  );
}

// Marcar como mitigado (verde o amarillo) exige evidencia; el backend lo valida igual.
const CON_EVIDENCIA = new Set(["MITIGADO", "MITIGADO_TEMPORAL"]);

export const EVENTOS = {
  IMPORTACION: "Importación", CREACION: "Alta manual", CORRELACION_AUTOMATICA: "Correlación con el inventario", EDICION: "Edición", ESTADO_MANUAL: "Cambio de estado", CAMBIO_ESTADO: "Cambio de estado (anterior)",
  ELIMINACION: "Eliminación", CORRELACION: "Revisión de correlación", SINCRONIZACION: "Actualizado desde archivo", EVIDENCIA: "Evidencia de un equipo", MIGRACION_ESTADO: "Cambio al semáforo de 4 estados",
};
export const eventoLabel = (e) => EVENTOS[e] ?? (e?.startsWith("VERIFICACION:") ? `Verificación · ${e.split(":")[1].toLowerCase().replaceAll("_", " ")}` : e);

function Section({ title, children, right }) {
  return (
    <section className="rounded-2xl border border-slate-200 p-4">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-slate-800">{title}</h3>
        {right}
      </div>
      {children}
    </section>
  );
}

function Dato({ label, value, wide }) {
  return (
    <div className={`rounded-xl bg-slate-50 p-3 ${wide ? "sm:col-span-2" : ""}`}>
      <p className="text-xs font-medium text-slate-500">{label}</p>
      <p className="mt-1 whitespace-pre-line break-words text-sm text-slate-800">{show(value)}</p>
    </div>
  );
}

// Listas (equipos relacionados, fuentes de un CVE eliminado) en una línea legible.
const textoValor = (v) => {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "sí" : "no";
  if (Array.isArray(v)) {
    if (!v.length) return "ninguno";
    const nombres = v.map((x) => (x && typeof x === "object" ? x.equipo ?? x.url ?? JSON.stringify(x) : String(x)));
    return `${v.length}: ${nombres.slice(0, 30).join(", ")}${v.length > 30 ? "…" : ""}`;
  }
  if (typeof v === "object") return JSON.stringify(v);
  return ESTADOS_CVE[v]?.label ?? String(v);
};

/** Campos de un evento del historial. ocultarVacios: no muestra los campos sin valor. */
export function JsonCambios({ value, ocultarVacios = false }) {
  if (!value || typeof value !== "object") return <span className="text-slate-400">—</span>;
  const entradas = Object.entries(value).filter(([, v]) => !ocultarVacios || (v !== null && v !== ""));
  return (
    <dl className="grid grid-cols-[auto,1fr] gap-x-2 text-xs">
      {entradas.map(([k, v]) => (
        <Fragment key={k}>
          <dt className="font-semibold text-slate-600">{k.replaceAll("_", " ")}</dt>
          <dd className="break-words text-slate-700">{textoValor(v)}</dd>
        </Fragment>
      ))}
    </dl>
  );
}

/** Panel lateral «Ver detalle» de una fila de CVE. onChanged(item) actualiza la fila en la tabla. */
export default function CveDrawer({ cveId, onClose, onChanged, onDeleted }) {
  // assets_viewer solo consulta: no ve la opción de eliminar (el backend también lo rechaza).
  const soloLectura = readStoredUser()?.rol === "assets_viewer";
  const [borrar, setBorrar] = useState(null); // null | { motivo }
  const [confirmar, setConfirmar] = useState(false); // ventana «¿Eliminar…?»
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState({});
  const [evidencia, setEvidencia] = useState(null); // equipo con el apartado de evidencia abierto
  const [verif, setVerif] = useState({ estado: "", evidencia: "", comentario: "" });

  const load = useCallback(() => {
    getCve(cveId)
      .then((r) => {
        setData(r);
        setError("");
      })
      .catch((err) => setError(err.message));
  }, [cveId]);

  useEffect(() => { load(); }, [load]);

  useEffect(() => {
    // Escape cierra primero la ventana de confirmación; si no está abierta, el panel.
    const onKey = (e) => {
      if (e.key !== "Escape" || busy) return;
      if (confirmar) setConfirmar(false);
      else onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, confirmar, onClose]);

  const item = data?.item;

  const run = async (kind, fn, okMessage) => {
    setBusy(kind);
    setError("");
    setNotice("");
    try {
      const r = await fn();
      if (r?.item) onChanged?.(r.item);
      setNotice(okMessage(r));
      load();
      return true;
    } catch (err) {
      setError(err.message);
      if (String(err.message).includes("Otra persona")) load();
      return false;
    } finally {
      setBusy("");
    }
  };

  const saveEdit = async () => {
    const changes = {};
    EDIT_FIELDS.forEach(([k]) => {
      const next = String(draft[k] ?? "").trim();
      if (next !== String(item[k] ?? "").trim()) changes[k] = next;
    });
    if (!Object.keys(changes).length) {
      setEditing(false);
      setNotice("No se detectaron cambios.");
      return;
    }
    const ok = await run("editar", () => updateCve(item.id, changes, item.actualizado_en),
      (r) => `Cambios guardados. ${r?.correlacion ? textoCorrelacion(r.correlacion) : ""}`.trim());
    if (ok) setEditing(false);
  };

  const eliminar = async () => {
    const motivo = (borrar?.motivo ?? "").trim();
    if (motivo.length < 5) {
      setError("Escriba el motivo de la eliminación (mínimo 5 caracteres).");
      return;
    }
    setBusy("eliminar");
    setError("");
    setNotice("");
    try {
      const r = await deleteCve(item.id, motivo);
      setConfirmar(false);
      onDeleted?.(r);
    } catch (err) {
      setConfirmar(false);
      setError(err.message);
      setBusy("");
    }
  };

  const saveVerif = async (e) => {
    e.preventDefault();
    const ok = await run("verificar", () => cambiarEstadoCve(item.id, { ...verif, version: item.actualizado_en }),
      (r) => `Estado cambiado a «${ESTADOS_CVE[r.item.estado]?.label ?? r.item.estado}».`);
    if (ok) setVerif({ estado: "", evidencia: "", comentario: "" });
  };

  const inputCls = "w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500";

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40" onClick={() => !busy && onClose()}>
      <aside role="dialog" aria-modal="true" aria-label="Detalle del CVE" onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-3xl space-y-4 overflow-y-auto bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <p className="text-xs font-semibold text-rose-600">DETALLE DEL CVE · {show(item?.id_origen)}</p>
            <h2 className="mt-1 break-words text-xl font-bold text-slate-900">{item ? item.cve_codigo ?? item.nombre_alerta : "Cargando…"}</h2>
            {item && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <EstadoCveBadge fila={item} />
                <CriticidadBadge value={item.criticidad} cvss={item.cvss} />
                {item.accion_preventiva && (
                  <span title="Indicador informativo: la acción está escrita, no implica que se haya verificado."
                    className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
                    <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" /> Acción preventiva documentada
                  </span>
                )}
              </div>
            )}
          </div>
          <button type="button" onClick={onClose} disabled={!!busy} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar">
            <X size={22} />
          </button>
        </div>

        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        {notice && (
          <p role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
            <CheckCircle2 size={16} /> {notice}
          </p>
        )}

        {item && (
          <>
            {item.estado in ESTADOS_CVE && (
              <p className="rounded-xl bg-slate-50 p-3 text-xs text-slate-600">
                <b>Por qué este color:</b> {ESTADOS_CVE[item.estado].why}
                {item.estado_reportado && <> Estado en el registro original: <b>{item.estado_reportado}</b>.</>}
                {item.verificado_en && ` Último cambio manual ${formatDateTime(item.verificado_en)} por ${item.verificado_por}.`}
              </p>
            )}

            {(data.mismo_cve.length > 0 || !item.cve_codigo) && (
              <div className="flex gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                <AlertTriangle size={18} className="mt-0.5 shrink-0" />
                <div className="space-y-1">
                  {!item.cve_codigo && <p>Alerta sin CVE concreto: se necesita boletín o CVE del proveedor antes de correlacionar versiones.</p>}
                  {data.mismo_cve.length > 0 && (
                    <p>Este CVE también figura en: {data.mismo_cve.map((m) => `${m.id_origen} (${m.producto_validado ?? m.servicio_afectado})`).join(", ")}.</p>
                  )}
                </div>
              </div>
            )}

            <Section
              title="Versiones y acciones"
              right={!editing ? (
                <button type="button" onClick={() => { setDraft(Object.fromEntries(EDIT_FIELDS.map(([k]) => [k, item[k] ?? ""]))); setEditing(true); setNotice(""); }}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700">
                  <Pencil size={14} /> Editar
                </button>
              ) : (
                <div className="flex gap-2">
                  <button type="button" onClick={saveEdit} disabled={!!busy}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
                    <Save size={14} /> {busy === "editar" ? "Guardando…" : "Guardar"}
                  </button>
                  <button type="button" onClick={() => setEditing(false)} disabled={!!busy}
                    className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs text-slate-700 disabled:opacity-50">Cancelar</button>
                </div>
              )}
            >
              {editing ? (
                <div className="grid gap-3 sm:grid-cols-2">
                  <p className="text-xs text-slate-500 sm:col-span-2">El estado se cambia en la sección «Cambiar estado», con motivo.</p>
                  {EDIT_FIELDS.map(([k, label]) => (
                    <label key={k} className={`space-y-1 ${SHORT_FIELDS.has(k) ? "" : "sm:col-span-2"}`}>
                      <span className="text-xs font-medium text-slate-500">{label}</span>
                      {SHORT_FIELDS.has(k) ? (
                        <input value={draft[k]} disabled={!!busy} onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))} className={inputCls} />
                      ) : (
                        <textarea rows={k === "observacion" ? 6 : 3} value={draft[k]} disabled={!!busy}
                          onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))} className={inputCls} />
                      )}
                    </label>
                  ))}
                </div>
              ) : (
                <div className="grid gap-2 sm:grid-cols-2">
                  <Dato label="Servicio afectado" value={item.servicio_afectado} wide />
                  <ImpactoCve texto={item.impacto} />
                  <VersionesCve item={item} />
                  <Dato label="Acción preventiva" value={item.accion_preventiva} wide />
                  <Dato label="Remediación definitiva" value={item.remediacion_definitiva} wide />
                  <Dato label="Observación" value={item.observacion} wide />
                </div>
              )}
            </Section>

            <Section title="Datos de origen">
              <div className="grid gap-2 sm:grid-cols-2">
                <Dato label="CVE / alerta (original)" value={item.nombre_alerta} />
                <Dato label="Producto o componente (original)" value={item.producto_componente} />
                <Dato label="Producto validado" value={item.producto_validado} />
                <Dato label="Revisión" value={item.revision} />
                <Dato label="Aplicabilidad" value={APLICABILIDADES[item.aplicabilidad] ?? item.aplicabilidad} />
                <Dato label="Exposición" value={item.exposicion} />
                <Dato label="Responsable técnico" value={item.responsable_tecnico} />
                <Dato label="Dueño del servicio / aplicación" value={item.duenio_aplicacion} />
                <Dato label="Dependencia / coordinación" value={item.dependencia} />
                <Dato label="Fecha de detección" value={item.fecha_deteccion} />
                <Dato label="Próximo paso / bloqueo" value={item.proximo_paso} wide />
                <Dato label="Observación de correlación" value={item.observacion_correlacion} wide />
              </div>
            </Section>

            <Section title="Cambiar estado">
              <div className="mb-3 grid gap-2 text-xs sm:grid-cols-2">
                <Dato label="Evidencia vigente" value={item.evidencia_referencia} wide />
                <Dato label="Cambiado por" value={item.verificado_por} />
                <Dato label="Cambiado en" value={item.verificado_en ? formatDateTime(item.verificado_en) : null} />
              </div>
              <form onSubmit={saveVerif} className="grid gap-3 sm:grid-cols-2">
                <div className="space-y-1 sm:col-span-2">
                  <span className="text-xs font-medium text-slate-500">Nuevo estado</span>
                  <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                    {ORDEN_ESTADOS.map((e) => {
                      const x = ESTADOS_CVE[e];
                      const actual = item.estado === e;
                      const selected = verif.estado === e;
                      return (
                        <button key={e} type="button" disabled={!!busy || actual} title={x.why}
                          onClick={() => setVerif((v) => ({ ...v, estado: e }))}
                          className={`flex items-center gap-2 rounded-lg border px-2 py-2 text-left text-xs font-semibold disabled:cursor-not-allowed ${
                            selected ? "border-slate-900 ring-2 ring-slate-300" : "border-slate-200 hover:bg-slate-50"} ${actual ? "opacity-50" : ""}`}>
                          <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${x.dot}`} />
                          <span>{x.label}{actual ? " (actual)" : ""}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
                {CON_EVIDENCIA.has(verif.estado) && (
                  <label className="space-y-1 sm:col-span-2">
                    <span className="text-xs font-medium text-slate-500">Evidencia (ticket, enlace o documento) *</span>
                    <input value={verif.evidencia} disabled={!!busy} onChange={(e) => setVerif((v) => ({ ...v, evidencia: e.target.value }))}
                      placeholder="Ej.: RITM0012345, informe de escaneo del 09/12, captura en SharePoint…" className={inputCls} />
                  </label>
                )}
                <label className="space-y-1 sm:col-span-2">
                  <span className="text-xs font-medium text-slate-500">Motivo *</span>
                  <textarea rows={2} value={verif.comentario} disabled={!!busy} onChange={(e) => setVerif((v) => ({ ...v, comentario: e.target.value }))} className={inputCls} />
                </label>
                <div className="sm:col-span-2 flex justify-end">
                  <button type="submit" disabled={!!busy || !verif.estado}
                    className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
                    {busy === "verificar" ? "Guardando…" : "Cambiar estado"}
                  </button>
                </div>
              </form>
            </Section>

            <Section title={`Activos correlacionados (${data.activos.length})`}
              right={(
                <div className="flex flex-wrap justify-end gap-2">
                  <ExportarAfectados cve={item} activos={data.activos} onError={setError} />
                  {!soloLectura && (
                    <button type="button" disabled={!!busy} title="Lee otra vez el aviso del fabricante y compara los equipos del inventario"
                      onClick={() => run("comparar", () => compararCve(item.id), (r) => r.aviso ?? "Equipos comparados de nuevo con las versiones afectadas.")}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                      <RefreshCw size={14} className={busy === "comparar" ? "animate-spin" : ""} /> {busy === "comparar" ? "Comparando…" : "Volver a comparar"}
                    </button>
                  )}
                </div>
              )}>
              {data.activos.length === 0 ? (
                <p className="text-sm text-slate-500">Sin activos relacionados en el seguimiento.</p>
              ) : (
                <div className="overflow-x-auto">
                  {data.activos.some((a) => CONFIANZA[a.confianza]) && (
                    <p className="mb-2 text-xs text-slate-500">
                      Cada equipo se compara con las versiones afectadas del CVE. «Afectado»:
                      su versión está entre las afectadas. «No afectado»: ya tiene la corrección o el fabricante lo descarta.
                      «Por confirmar»: su versión es más antigua que las afectadas o la información publicada no alcanza para
                      decidir; con «Evidencia» puedes registrar lo que averigües y dejar la etiqueta que corresponda.
                    </p>
                  )}
                  {data.activos.some((a) => CONFIANZA[a.confianza]) && (
                    <p className="mb-2 flex flex-wrap gap-2 text-xs font-semibold">
                      {Object.entries(CONFIANZA).map(([k, [texto, cls]]) => (
                        <span key={k} className={`rounded-full px-2 py-0.5 ${cls}`}>
                          {texto}: {data.activos.filter((a) => a.confianza === k).length}
                        </span>
                      ))}
                    </p>
                  )}
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-slate-500">
                      <tr><th className="px-2 py-2">Equipo</th><th className="px-2 py-2">IP</th><th className="px-2 py-2">Producto detectado</th><th className="px-2 py-2">Versión</th><th className="px-2 py-2">Correlación</th></tr>
                    </thead>
                    <tbody>
                      {data.activos.map((a) => (
                        <Fragment key={a.id}>
                        <tr className="border-t border-slate-100" title={a.justificacion ?? ""}>
                          <td className="px-2 py-1.5">
                            {/* El nombre abre el equipo en el inventario, filtrado por el producto; «Regresar al CVE» vuelve aquí. */}
                            {a.en_inventario ? (
                              <Link to={inventarioUrl(a, item.id)} title="Ver las aplicaciones de este equipo en el inventario"
                                className="font-semibold text-rose-600 hover:underline">{a.equipo}</Link>
                            ) : (
                              <>
                                <span className="font-semibold text-slate-800">{a.equipo}</span>
                                <span className="block text-[11px] text-amber-700"
                                  title="El archivo de CVEs nombra este equipo, pero ni su nombre ni su IP están en el inventario cargado.">
                                  Aún no está en el inventario
                                </span>
                              </>
                            )}
                            {a.en_inventario && a.equipo_inventario && a.equipo_inventario.toLowerCase() !== a.equipo.trim().toLowerCase() && (
                              <span className="block text-[11px] text-slate-500">En el inventario: {a.equipo_inventario}</span>
                            )}
                          </td>
                          <td className="px-2 py-1.5 text-slate-600">{show(a.ip)}</td>
                          <td className="px-2 py-1.5 text-slate-600">{show(a.producto_detectado)}</td>
                          <td className="px-2 py-1.5 text-slate-600">{show(a.version_detectada)}</td>
                          <td className="px-2 py-1.5">
                            {CONFIANZA[a.confianza] ? (
                              <>
                                <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                                  CONFIANZA[a.confianza][1]}`}>
                                  {CONFIANZA[a.confianza][0]}
                                </span>
                                <span className="block text-[11px] text-slate-500">
                                  {a.fuente_deteccion === FUENTE_AUTOMATICA ? FUENTE_AUTOMATICA : "Seguimiento (Excel de CVEs)"}
                                </span>
                                {a.justificacion && <span className="block max-w-xs text-[11px] text-slate-500">{a.justificacion}</span>}
                                {a.seguimiento?.length > 0 && (
                                  <span className="block max-w-xs text-[11px] text-slate-500">También en el seguimiento: {a.seguimiento.join(", ")}</span>
                                )}
                              </>
                            ) : (
                              <span className="text-[11px] text-slate-500">{a.fuente_deteccion ? a.fuente_deteccion : "Seguimiento (Excel)"}</span>
                            )}
                            {((a.evidenciable && !soloLectura) || a.evidencias?.length > 0) && (
                              <button type="button" aria-expanded={evidencia === a.id} onClick={() => setEvidencia(evidencia === a.id ? null : a.id)}
                                className="mt-1 inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-50">
                                <Paperclip size={12} /> Evidencia{a.evidencias.length > 0 ? ` (${a.evidencias.length})` : ""}
                              </button>
                            )}
                          </td>
                        </tr>
                        {evidencia === a.id && (
                          <tr>
                            <td colSpan={5} className="px-2 pb-3">
                              <EvidenciaActivo cveId={item.id} activo={a} soloLectura={soloLectura}
                                iguales={a.version_detectada ? data.activos.filter((x) => x.evidenciable && x.id !== a.id && x.version_detectada === a.version_detectada).length : 0}
                                onChanged={(mensaje) => { setError(""); setNotice(mensaje); load(); }} />
                            </td>
                          </tr>
                        )}
                        </Fragment>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </Section>

            <Section title="Fuentes">
              {data.fuentes.length === 0 ? <p className="text-sm text-slate-500">Sin fuente pública registrada.</p> : (
                <ul className="space-y-1 text-sm">
                  {data.fuentes.map((f) => (
                    <li key={f.id} className="break-all">
                      {isUrl(f.url) ? (
                        <a href={f.url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-rose-600 hover:underline">
                          {f.url} <ExternalLink size={12} />
                        </a>
                      ) : f.url}
                      <span className="text-xs text-slate-500"> · {show(f.proveedor)} · consultado {show(f.fecha_consulta && String(f.fecha_consulta).slice(0, 10))}</span>
                    </li>
                  ))}
                </ul>
              )}
            </Section>

            {!soloLectura && (
              <Section title="Eliminar CVE">
                {borrar === null ? (
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <p className="text-xs text-slate-500">
                      Quita el CVE de la plataforma junto con su correlación con los equipos y sus fuentes. Los equipos del
                      inventario no se modifican. Su historial se conserva en Historial de cambios › CVEs.
                    </p>
                    <button type="button" onClick={() => { setBorrar({ motivo: "" }); setNotice(""); setError(""); }} disabled={!!busy}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-50 disabled:opacity-50">
                      <Trash2 size={14} /> Eliminar CVE
                    </button>
                  </div>
                ) : (
                  <div className="space-y-3 rounded-xl border border-red-200 bg-red-50 p-3">
                    <p className="text-sm text-red-800">
                      Se eliminará <b>{item.id_origen}{item.cve_codigo ? ` · ${item.cve_codigo}` : ""}</b> con sus{" "}
                      su correlación con <b>{data.activos.length} equipo(s)</b> y {data.fuentes.length} fuente(s) (el inventario no cambia). No se puede deshacer;
                      el historial queda guardado y el ID {item.id_origen} no se vuelve a asignar.
                    </p>
                    <label className="block space-y-1">
                      <span className="text-xs font-medium text-red-800">Motivo de la eliminación *</span>
                      <textarea rows={2} value={borrar.motivo} disabled={!!busy} autoFocus
                        onChange={(e) => setBorrar({ motivo: e.target.value })}
                        placeholder="Ej.: registrado por error, duplicado de CVE-012…" className={inputCls} />
                    </label>
                    <div className="flex justify-end gap-2">
                      <button type="button" onClick={() => setBorrar(null)} disabled={!!busy}
                        className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-700 disabled:opacity-50">Cancelar</button>
                      <button type="button" onClick={() => { setError(""); setConfirmar(true); }} disabled={!!busy || borrar.motivo.trim().length < 5}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50">
                        <Trash2 size={14} /> Eliminar definitivamente
                      </button>
                    </div>
                  </div>
                )}
              </Section>
            )}

            <Section title="Historial de cambios">
              {/* El alta no es un cambio: se informa en una línea, sin «antes / después». */}
              {data.registro && (
                <p className="mb-2 text-xs text-slate-500">
                  {data.registro.evento === "IMPORTACION" ? "Cargado desde Excel" : "Registrado en la plataforma"}
                  {" "}el {formatDateTime(data.registro.fecha)} por {data.registro.usuario ?? "—"}
                  {data.registro.archivo ? ` (${data.registro.archivo})` : ""}.
                </p>
              )}
              {data.auditoria.length === 0 ? <p className="text-sm text-slate-500">Sin cambios desde su registro.</p> : (
                <ol className="space-y-2">
                  {data.auditoria.map((a) => (
                    <li key={a.id} className="rounded-xl border border-slate-100 p-3">
                      <p className="text-xs text-slate-500">
                        <b className="text-slate-800">{eventoLabel(a.evento)}</b> · {formatDateTime(a.fecha)} · {a.usuario ?? "—"}
                      </p>
                      {a.comentario && <p className="mt-1 whitespace-pre-line text-xs text-slate-700">{a.comentario}</p>}
                      {(a.anterior || a.nuevo) && (
                        <div className="mt-2 grid gap-2 sm:grid-cols-2">
                          <div className="rounded-lg bg-red-50 p-2"><p className="mb-1 text-[11px] font-semibold text-red-700">Antes</p><JsonCambios value={a.anterior} /></div>
                          <div className="rounded-lg bg-emerald-50 p-2"><p className="mb-1 text-[11px] font-semibold text-emerald-700">Después</p><JsonCambios value={a.nuevo} /></div>
                        </div>
                      )}
                    </li>
                  ))}
                </ol>
              )}
            </Section>
          </>
        )}
      </aside>

      {/* Ventana de confirmación: encima del panel; clic fuera o Escape la cierran sin eliminar. */}
      {confirmar && item && borrar && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/50 p-4"
          onClick={(e) => { e.stopPropagation(); if (!busy) setConfirmar(false); }}>
          <div role="alertdialog" aria-modal="true" aria-labelledby="confirmar-eliminar-titulo" aria-describedby="confirmar-eliminar-texto"
            onClick={(e) => e.stopPropagation()} className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="rounded-full bg-red-100 p-2 text-red-600"><AlertTriangle size={22} /></div>
              <div className="min-w-0">
                <h3 id="confirmar-eliminar-titulo" className="text-lg font-bold text-slate-900">¿Eliminar {item.id_origen}?</h3>
                <p className="break-words text-sm font-medium text-slate-600">{item.cve_codigo ?? item.nombre_alerta}</p>
              </div>
            </div>
            <div id="confirmar-eliminar-texto" className="mt-4 space-y-2 text-sm text-slate-700">
              <p>
                Se quitará el CVE con su correlación con <b>{data.activos.length} equipo(s)</b> y {data.fuentes.length} fuente(s).
                Los equipos del inventario no se modifican.
              </p>
              <p className="rounded-lg bg-slate-50 p-2 text-xs text-slate-600">
                <span className="font-semibold">Motivo:</span> <span className="whitespace-pre-line break-words">{borrar.motivo.trim()}</span>
              </p>
              <p className="font-semibold text-red-700">Esta acción no se puede deshacer.</p>
            </div>
            <div className="mt-6 flex justify-end gap-2">
              <button type="button" autoFocus onClick={() => setConfirmar(false)} disabled={!!busy}
                className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                Cancelar
              </button>
              <button type="button" onClick={eliminar} disabled={!!busy}
                className="inline-flex items-center gap-1.5 rounded-lg bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-50">
                <Trash2 size={16} /> {busy === "eliminar" ? "Eliminando…" : "Sí, eliminar"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
