import { useCallback, useEffect, useRef, useState } from "react";
import { Download, Paperclip, Save, Trash2, Upload, X } from "lucide-react";

import ConfirmModal from "../common/ConfirmModal";
import { formatDateTime, todayEcuador } from "../../utils/dateTime";
import {
  crearCaso, descargarEvidencia, editarCaso, eliminarCaso, eliminarEvidencia, getCaso, subirEvidencias,
} from "../../services/tacCheckpoint/tacCheckpointApi";
import { CUMPLIMIENTO_CSS, ENTIDADES, ORDEN_ENTIDADES, ORDEN_SEVERIDADES, SEVERIDADES } from "./campos";
import { ESTADOS, ErrorBox, ORDEN_ESTADOS, SlaBadge, tamanio } from "./ui";

const ACCEPT = ".msg,.eml,.pdf,.png,.jpg,.jpeg,.txt,.docx,.xlsx,.zip";
const VACIO = {
  entidad: "CHECK_POINT", numero_requerimiento: "", asunto: "", descripcion: "", fecha_ingreso: "", hora_apertura: "", severidad: "",
  estado: "SIN_ATENDER", estado_detalle: "", motivo_abierto: "", fecha_finalizacion: "", solicitante: "",
  fecha_primera_respuesta: "", compromiso_respuesta_horas: "", fecha_ultima_actualizacion: "",
  acciones_realizadas: "", acciones_pendientes: "", responsable_siguiente: "", proximo_seguimiento: "",
  fecha_estimada_solucion: "", compromiso_resolucion_dias: "", impacto_operativo: "", mitigacion_temporal: "",
  escalamiento: "", comentario: "",
};
const FECHA_HORA = ["fecha_primera_respuesta", "fecha_ultima_actualizacion"];

// Respuesta del backend -> valores del formulario.
function aFormulario(data) {
  const form = Object.fromEntries(Object.keys(VACIO).map((k) => [k, data[k] ?? ""]));
  FECHA_HORA.forEach((k) => { form[k] = data[k] ? String(data[k]).slice(0, 16) : ""; });
  form.hora_apertura = data.fecha_apertura ? String(data.fecha_apertura).slice(11, 16) : "";
  ["compromiso_respuesta_horas", "compromiso_resolucion_dias"].forEach((k) => { form[k] = data[k] ?? ""; });
  return form;
}

function Indicador({ label, value, css }) {
  return (
    <div className="rounded-xl bg-slate-50 px-3 py-2">
      <p className="text-xs text-slate-500">{label}</p>
      {css !== undefined
        ? <span className={`mt-0.5 inline-block rounded-full px-2 py-0.5 text-xs font-bold ${css || "bg-slate-100 text-slate-600"}`}>{value}</span>
        : <p className="font-bold text-slate-800">{value}</p>}
    </div>
  );
}

function Field({ label, required, children, hint }) {
  return (
    <label className="flex flex-col gap-1 text-xs font-bold text-slate-600">
      <span>{label}{required && <span className="text-red-600"> *</span>}</span>
      {children}
      {hint && <span className="font-normal text-slate-400">{hint}</span>}
    </label>
  );
}

const INPUT = "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal text-slate-800 disabled:bg-slate-100 disabled:text-slate-400";

/**
 * Panel lateral: alta o edición de un caso y sus evidencias.
 * casoId = null -> caso nuevo; tras guardarlo el panel queda abierto para subir evidencias.
 */
export default function CasoDrawer({
  casoId: casoInicial, entidadInicial, solicitantes = [], onClose, onChanged, focusEvidencias,
}) {
  const [casoId, setCasoId] = useState(casoInicial);
  const [caso, setCaso] = useState(null);
  const [form, setForm] = useState({
    ...VACIO, entidad: ENTIDADES[entidadInicial] ? entidadInicial : VACIO.entidad, fecha_ingreso: todayEcuador(),
  });
  const nombreEntidad = ENTIDADES[form.entidad]?.label || "la entidad";
  const [error, setError] = useState("");
  const [aviso, setAviso] = useState("");
  const [busy, setBusy] = useState(false);
  const [confirmar, setConfirmar] = useState(null); // {tipo: "caso"} | {tipo: "evidencia", ev}
  const [archivos, setArchivos] = useState([]);
  const [nota, setNota] = useState("");
  const [arrastrando, setArrastrando] = useState(false);
  const evidRef = useRef(null);
  const fileRef = useRef(null);

  const cargar = useCallback(async (id) => {
    const data = await getCaso(id);
    setCaso(data);
    setForm(aFormulario(data));
  }, []);

  useEffect(() => {
    if (!casoId) return;
    cargar(casoId).catch((e) => setError(e.message));
  }, [casoId, cargar]);

  useEffect(() => {
    if (focusEvidencias && caso) evidRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [focusEvidencias, caso]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !confirmar) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, confirmar]);

  const set = (campo) => (e) => {
    const value = e.target.value;
    setForm((f) => {
      const next = { ...f, [campo]: value };
      // Solo un caso cerrado lleva fecha de finalización.
      if (campo === "estado") next.fecha_finalizacion = value === "CERRADO" ? (f.fecha_finalizacion || todayEcuador()) : "";
      return next;
    });
  };

  const guardar = async (e) => {
    e.preventDefault();
    setBusy(true); setError(""); setAviso("");
    try {
      const { hora_apertura: hora, ...resto } = form;
      const body = {
        ...resto,
        fecha_apertura: hora && form.fecha_ingreso ? `${form.fecha_ingreso}T${hora}` : null,
        fecha_finalizacion: form.estado === "CERRADO" ? form.fecha_finalizacion : null,
      };
      const saved = casoId ? await editarCaso(casoId, body) : await crearCaso(body);
      if (!casoId) {
        setCasoId(saved.id);
        setAviso("Caso registrado. Ya puede adjuntar las evidencias (correos .msg).");
      } else {
        await cargar(saved.id);
        setAviso("Cambios guardados.");
      }
      onChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const subir = async () => {
    if (!archivos.length) return;
    setBusy(true); setError(""); setAviso("");
    try {
      const r = await subirEvidencias(casoId, archivos, nota);
      setArchivos([]); setNota("");
      if (fileRef.current) fileRef.current.value = "";
      await cargar(casoId);
      setAviso(`${r.subidos.length} evidencia(s) adjuntada(s).`);
      onChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const ejecutarConfirmacion = async () => {
    setBusy(true); setError("");
    try {
      if (confirmar.tipo === "caso") {
        await eliminarCaso(casoId);
        onChanged?.();
        onClose();
        return;
      }
      await eliminarEvidencia(confirmar.ev.id);
      await cargar(casoId);
      onChanged?.();
      setConfirmar(null);
    } catch (err) {
      setError(err.message);
      setConfirmar(null);
    } finally {
      setBusy(false);
    }
  };

  const descargar = (ev) => descargarEvidencia(ev).catch((err) => setError(err.message));
  const abierto = form.estado !== "CERRADO";

  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-slate-900/30" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <aside className="flex h-full w-full max-w-2xl flex-col bg-white shadow-2xl" role="dialog" aria-modal="true"
        aria-label={casoId ? "Editar caso TAC" : "Nuevo caso TAC"}>
        <header className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
          <div>
            <p className="text-xs font-bold uppercase text-emerald-700">{casoId ? "Caso TAC" : "Nuevo caso TAC"}</p>
            <h2 className="text-lg font-bold text-slate-900">{caso?.numero_requerimiento || "Registrar requerimiento"}</h2>
            {caso && (
              <p className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                SLA de atención: <SlaBadge dias={caso.sla_dias} abierto={caso.estado !== "CERRADO"} />
              </p>
            )}
          </div>
          <button type="button" onClick={onClose} className="rounded-lg p-1 text-slate-500 hover:bg-slate-100" aria-label="Cerrar">
            <X size={22} />
          </button>
        </header>

        <div className="flex-1 space-y-6 overflow-y-auto px-6 py-5">
          <ErrorBox message={error} />
          {aviso && <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{aviso}</div>}

          <form id="caso-form" onSubmit={guardar} className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <Field label="Entidad" required hint="Quién atiende el caso">
              <select className={INPUT} value={form.entidad} onChange={set("entidad")} required>
                {ORDEN_ENTIDADES.map((k) => <option key={k} value={k}>{ENTIDADES[k].label}</option>)}
              </select>
            </Field>
            <Field label="Número de requerimiento" required>
              <input className={INPUT} value={form.numero_requerimiento} onChange={set("numero_requerimiento")}
                maxLength={100} required placeholder={form.entidad === "CHECK_POINT" ? "p. ej. 6-0003845123" : "N.º de caso"} />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Subject" hint={`Asunto del caso en el portal de ${nombreEntidad}`}>
                <input className={INPUT} value={form.asunto} onChange={set("asunto")} maxLength={1000} />
              </Field>
            </div>
            <div className="sm:col-span-2">
              <Field label="Descripción del incidente">
                <textarea className={INPUT} rows={3} value={form.descripcion} onChange={set("descripcion")} maxLength={4000} />
              </Field>
            </div>
            <Field label="Fecha de ingreso" required>
              <input type="date" className={INPUT} value={form.fecha_ingreso} onChange={set("fecha_ingreso")}
                max={todayEcuador()} required />
            </Field>
            <Field label="Hora de apertura" hint="Opcional; sirve para el tiempo de primera respuesta">
              <input type="time" className={INPUT} value={form.hora_apertura} onChange={set("hora_apertura")} />
            </Field>
            <Field label="Severidad">
              <select className={INPUT} value={form.severidad} onChange={set("severidad")}>
                <option value="">Sin definir</option>
                {ORDEN_SEVERIDADES.map((k) => <option key={k} value={k}>{SEVERIDADES[k].label}</option>)}
              </select>
            </Field>
            <Field label="Estado" required>
              <select className={INPUT} value={form.estado} onChange={set("estado")}>
                {ORDEN_ESTADOS.map((e) => <option key={e} value={e}>{ESTADOS[e].label}</option>)}
              </select>
            </Field>
            <Field label="Fecha resolución real" hint={abierto ? "Se habilita al marcar el caso como Cerrado" : undefined}>
              <input type="date" className={INPUT} value={form.fecha_finalizacion} onChange={set("fecha_finalizacion")}
                disabled={abierto} required={!abierto} min={form.fecha_ingreso || undefined} max={todayEcuador()} />
            </Field>
            <Field label="Solicitante" hint="Quién pidió ingresar el caso">
              <input className={INPUT} value={form.solicitante} onChange={set("solicitante")} maxLength={200} list="tac-solicitantes" />
              <datalist id="tac-solicitantes">
                {solicitantes.map((s) => <option key={s} value={s} />)}
              </datalist>
            </Field>
            <Field label={`Estado en ${nombreEntidad}`} hint={`Texto libre, p. ej. «Pendiente ${nombreEntidad}»`}>
              <input className={INPUT} value={form.estado_detalle} onChange={set("estado_detalle")} maxLength={200} />
            </Field>

            <h3 className="border-t border-slate-200 pt-4 text-sm font-bold text-slate-900 sm:col-span-2">Seguimiento con {nombreEntidad}</h3>
            {caso && (
              <div className="grid grid-cols-2 gap-2 sm:col-span-2 md:grid-cols-3">
                <Indicador label="Tiempo primera respuesta"
                  value={caso.tiempo_primera_respuesta_h === null || caso.tiempo_primera_respuesta_h === undefined ? "—" : `${caso.tiempo_primera_respuesta_h} h`} />
                <Indicador label="Cumplimiento respuesta" value={caso.cumplimiento_respuesta} css={CUMPLIMIENTO_CSS[caso.cumplimiento_respuesta] || ""} />
                <Indicador label="Días sin actualización" value={caso.dias_sin_actualizacion ?? "—"} />
                <Indicador label="Tiempo resolución"
                  value={caso.tiempo_resolucion_dias === null || caso.tiempo_resolucion_dias === undefined ? "—" : `${caso.tiempo_resolucion_dias} días`} />
                <Indicador label="Cumplimiento resolución" value={caso.cumplimiento_resolucion} css={CUMPLIMIENTO_CSS[caso.cumplimiento_resolucion] || ""} />
              </div>
            )}
            <Field label="Fecha primera respuesta">
              <input type="datetime-local" className={INPUT} value={form.fecha_primera_respuesta} onChange={set("fecha_primera_respuesta")} />
            </Field>
            <Field label="Compromiso respuesta (h)">
              <input type="number" min="0" step="0.5" className={INPUT} value={form.compromiso_respuesta_horas} onChange={set("compromiso_respuesta_horas")} />
            </Field>
            <Field label="Fecha última actualización">
              <input type="datetime-local" className={INPUT} value={form.fecha_ultima_actualizacion} onChange={set("fecha_ultima_actualizacion")} />
            </Field>
            <Field label="Próximo seguimiento">
              <input type="date" className={INPUT} value={form.proximo_seguimiento} onChange={set("proximo_seguimiento")} />
            </Field>
            <Field label="Fecha estimada solución" hint="Previsión comunicada, no es compromiso">
              <input type="date" className={INPUT} value={form.fecha_estimada_solucion} onChange={set("fecha_estimada_solucion")} />
            </Field>
            <Field label="Compromiso resolución (días)" hint="Solo si hay un plazo comprometido">
              <input type="number" min="0" step="1" className={INPUT} value={form.compromiso_resolucion_dias} onChange={set("compromiso_resolucion_dias")} />
            </Field>
            <div className="sm:col-span-2">
              <Field label="Responsable siguiente acción">
                <input className={INPUT} value={form.responsable_siguiente} onChange={set("responsable_siguiente")} maxLength={200} />
              </Field>
            </div>
            {[
              ["motivo_abierto", "Motivo sigue abierto", 2, 4000],
              ["acciones_realizadas", "Acciones realizadas", 3, 8000],
              ["acciones_pendientes", "Acciones pendientes", 3, 8000],
              ["impacto_operativo", "Impacto operativo", 2, 4000],
              ["mitigacion_temporal", "Mitigación temporal", 2, 4000],
              ["escalamiento", "Escalamiento", 2, 4000],
            ].map(([campo, label, filas, max]) => (
              <div key={campo} className="sm:col-span-2">
                <Field label={label}>
                  <textarea className={INPUT} rows={filas} value={form[campo]} onChange={set(campo)} maxLength={max} />
                </Field>
              </div>
            ))}
            <div className="sm:col-span-2">
              <Field label="Observaciones / fuente / compromiso proveedor" hint="Avance del caso, respuestas del TAC, próximos pasos">
                <textarea className={INPUT} rows={4} value={form.comentario} onChange={set("comentario")} maxLength={8000} />
              </Field>
            </div>
          </form>

          <section ref={evidRef} className="rounded-2xl border border-slate-200 p-4">
            <h3 className="mb-1 flex items-center gap-2 font-bold text-slate-900"><Paperclip size={18} /> Evidencias</h3>
            {!casoId ? (
              <p className="text-sm text-slate-500">Guarde el caso para adjuntar evidencias.</p>
            ) : (
              <>
                <p className="mb-3 text-xs text-slate-500">Correos (.msg / .eml), PDF, capturas u otros archivos. Máx. 25 MB por archivo.</p>
                <ul className="mb-4 divide-y divide-slate-100">
                  {(caso?.archivos || []).length === 0 && <li className="py-2 text-sm text-slate-400">Sin evidencias todavía.</li>}
                  {(caso?.archivos || []).map((ev) => (
                    <li key={ev.id} className="flex items-center justify-between gap-3 py-2">
                      <div className="min-w-0">
                        <p className="truncate text-sm font-semibold text-slate-800" title={ev.nombre_archivo}>{ev.nombre_archivo}</p>
                        <p className="text-xs text-slate-500">
                          {tamanio(ev.tamanio_bytes)} · {ev.subido_por || "—"} · {formatDateTime(ev.subido_en, { seconds: false })}
                          {ev.descripcion ? ` · ${ev.descripcion}` : ""}
                        </p>
                      </div>
                      <div className="flex shrink-0 gap-1">
                        <button type="button" onClick={() => descargar(ev)} className="rounded-lg p-2 text-slate-600 hover:bg-slate-100" title="Descargar" aria-label={`Descargar ${ev.nombre_archivo}`}>
                          <Download size={17} />
                        </button>
                        <button type="button" onClick={() => setConfirmar({ tipo: "evidencia", ev })} className="rounded-lg p-2 text-red-600 hover:bg-red-50" title="Eliminar" aria-label={`Eliminar ${ev.nombre_archivo}`}>
                          <Trash2 size={17} />
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>

                <div
                  onDragOver={(e) => { e.preventDefault(); setArrastrando(true); }}
                  onDragLeave={() => setArrastrando(false)}
                  onDrop={(e) => { e.preventDefault(); setArrastrando(false); setArchivos([...e.dataTransfer.files]); }}
                  className={`rounded-xl border-2 border-dashed p-4 text-center text-sm ${arrastrando ? "border-emerald-500 bg-emerald-50" : "border-slate-300"}`}
                >
                  <p className="text-slate-600">Arrastre aquí los correos o</p>
                  <label className="mt-2 inline-flex cursor-pointer items-center gap-2 rounded-lg border border-slate-300 px-3 py-1.5 font-bold text-slate-700 hover:bg-slate-50">
                    <Upload size={16} /> Elegir archivos
                    <input ref={fileRef} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => setArchivos([...e.target.files])} />
                  </label>
                  {archivos.length > 0 && (
                    <ul className="mt-3 text-left text-xs text-slate-600">
                      {archivos.map((f) => <li key={f.name + f.size}>• {f.name} ({tamanio(f.size)})</li>)}
                    </ul>
                  )}
                </div>
                {archivos.length > 0 && (
                  <div className="mt-3 flex gap-2">
                    <input className={`${INPUT} flex-1`} placeholder="Nota opcional (p. ej. respuesta del 12/12)" value={nota}
                      onChange={(e) => setNota(e.target.value)} maxLength={500} />
                    <button type="button" onClick={subir} disabled={busy}
                      className="flex items-center gap-2 rounded-lg bg-emerald-600 px-4 text-sm font-bold text-white hover:bg-emerald-700 disabled:opacity-60">
                      <Upload size={16} /> Adjuntar
                    </button>
                  </div>
                )}
              </>
            )}
          </section>
        </div>

        <footer className="flex items-center justify-between gap-3 border-t border-slate-200 px-6 py-4">
          {casoId ? (
            <button type="button" onClick={() => setConfirmar({ tipo: "caso" })} disabled={busy}
              className="flex h-11 items-center gap-2 rounded-lg border border-red-200 px-4 text-sm font-bold text-red-600 hover:bg-red-50">
              <Trash2 size={16} /> Eliminar caso
            </button>
          ) : <span />}
          <div className="flex gap-3">
            <button type="button" onClick={onClose} className="h-11 rounded-lg border border-slate-300 px-5 text-sm font-bold text-slate-700 hover:bg-slate-50">
              Cerrar
            </button>
            <button type="submit" form="caso-form" disabled={busy}
              className="flex h-11 items-center gap-2 rounded-lg bg-slate-900 px-5 text-sm font-bold text-white hover:bg-slate-800 disabled:opacity-60">
              <Save size={16} /> {casoId ? "Guardar cambios" : "Registrar caso"}
            </button>
          </div>
        </footer>
      </aside>

      {confirmar && (
        <ConfirmModal
          title={confirmar.tipo === "caso" ? "Eliminar caso" : "Eliminar evidencia"}
          tone="red" icon={Trash2} confirmLabel="Eliminar" busy={busy}
          onClose={() => setConfirmar(null)} onConfirm={ejecutarConfirmacion}
        >
          {confirmar.tipo === "caso" ? (
            <p>Se eliminará el caso <b>{caso?.numero_requerimiento}</b> y sus {caso?.archivos?.length || 0} evidencia(s). Los archivos no se
              pueden recuperar; el historial conserva una copia de los datos del caso.</p>
          ) : (
            <p>Se eliminará el archivo <b>{confirmar.ev.nombre_archivo}</b>. No se puede recuperar.</p>
          )}
        </ConfirmModal>
      )}
    </div>
  );
}
