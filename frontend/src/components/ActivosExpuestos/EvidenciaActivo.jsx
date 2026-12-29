import { useState } from "react";
import { Download, ExternalLink, Paperclip, Trash2 } from "lucide-react";

import { agregarEvidenciaCve, descargarEvidenciaCve, quitarEvidenciaCve } from "../../services/activosExpuestos/activosExpuestosApi";
import { resultadoSugerido } from "../../utils/activosExpuestos/evidencia";
import { formatDateTime } from "../../utils/dateTime";

const RESULTADOS = {
  POR_CONFIRMAR: ["Por confirmar", "bg-amber-100 text-amber-800"],
  NO_AFECTADO: ["No afectado", "bg-emerald-100 text-emerald-700"],
  AFECTADO: ["Afectado", "bg-red-100 text-red-700"],
};
const TIPOS = ".pdf,.png,.jpg,.jpeg,.msg,.eml,.txt,.docx,.xlsx,.zip";
const MAX_MB = 15;
const VACIO = { comentario: "", enlace: "", archivo: null, elegido: "", alcance: "equipo" };

const Etiqueta = ({ valor }) => (
  <span className={`whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${RESULTADOS[valor][1]}`}>{RESULTADOS[valor][0]}</span>
);

/** Evidencia de un equipo «Por confirmar»: lo registrado y el formulario (comentario, enlace o archivo).
 *  iguales = otros equipos por confirmar de este CVE con la misma versión. */
export default function EvidenciaActivo({ cveId, activo, iguales, soloLectura, onChanged }) {
  const [form, setForm] = useState(VACIO);
  const [quitar, setQuitar] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const set = (cambios) => setForm((f) => ({ ...f, ...cambios }));

  const vigente = activo.evidencias.find((e) => e.vigente);
  // Si el comentario descarta la vulnerabilidad, «No afectado»; si no, se queda como está. El analista puede elegir otra.
  const descarta = resultadoSugerido(form.comentario) === "NO_AFECTADO";
  const resultado = form.elegido || (descarta ? "NO_AFECTADO" : vigente?.resultado ?? "POR_CONFIRMAR");

  const ejecutar = async (fn, mensaje) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      setForm(VACIO);
      setQuitar(null);
      onChanged(mensaje);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  const guardar = (e) => {
    e.preventDefault();
    if (!form.comentario.trim() && !form.enlace.trim() && !form.archivo) {
      setError("Escriba un comentario, pegue un enlace o adjunte un archivo.");
      return;
    }
    if (form.archivo?.size > MAX_MB * 1024 * 1024) {
      setError(`El archivo supera ${MAX_MB} MB.`);
      return;
    }
    ejecutar(
      () => agregarEvidenciaCve(cveId, { activo_id: activo.id, resultado, alcance: form.alcance, comentario: form.comentario, enlace: form.enlace, archivo: form.archivo }),
      `Evidencia guardada. ${form.alcance === "version" ? `Los equipos con la versión ${activo.version_detectada}` : activo.equipo}: «${RESULTADOS[resultado][0]}».`,
    );
  };

  const inputCls = "w-full rounded-lg border border-slate-300 bg-white p-2 text-xs text-slate-800 outline-none focus:border-rose-500";

  return (
    <div className="space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-3">
      <p className="text-xs font-bold text-slate-800">Evidencia · {activo.equipo}{activo.version_detectada ? ` · versión ${activo.version_detectada}` : ""}</p>
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-2 text-xs text-red-700">{error}</p>}

      {activo.evidencias.length > 0 && (
        <ul className="space-y-2">
          {activo.evidencias.map((e) => (
            <li key={e.id} className="rounded-lg border border-slate-200 bg-white p-2">
              <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-500">
                <Etiqueta valor={e.resultado} />
                <span>{formatDateTime(e.fecha)} · {e.usuario ?? "—"}</span>
                {!e.equipo && <span>· para todos los de la versión {e.version}</span>}
                {!e.vigente && <span className="text-amber-700">· era de {e.version ? `la versión ${e.version}` : "otra versión"}: ya no cuenta</span>}
                {!soloLectura && (quitar === e.id ? (
                  <span className="ml-auto flex items-center gap-2">
                    ¿Quitar{!e.equipo ? " para todos" : ""}?
                    <button type="button" disabled={busy} className="font-semibold text-red-700 hover:underline"
                      onClick={() => ejecutar(() => quitarEvidenciaCve(e.id), "Evidencia quitada. Queda en el historial.")}>Sí</button>
                    <button type="button" disabled={busy} className="hover:underline" onClick={() => setQuitar(null)}>No</button>
                  </span>
                ) : (
                  <button type="button" disabled={busy} onClick={() => setQuitar(e.id)} aria-label="Quitar evidencia" title="Quitar evidencia"
                    className="ml-auto rounded p-1 hover:bg-slate-100 hover:text-red-700"><Trash2 size={13} /></button>
                ))}
              </div>
              {e.comentario && <p className="mt-1 whitespace-pre-line break-words text-xs text-slate-800">{e.comentario}</p>}
              {e.enlace && (
                <a href={e.enlace} target="_blank" rel="noopener noreferrer" className="mt-1 inline-flex items-center gap-1 break-all text-xs text-rose-600 hover:underline">
                  {e.enlace} <ExternalLink size={12} className="shrink-0" />
                </a>
              )}
              {e.nombre_archivo && (
                <button type="button" onClick={() => { setError(""); descargarEvidenciaCve(e).catch((err) => setError(err.message)); }}
                  className="mt-1 flex items-center gap-1 break-all text-left text-xs font-semibold text-slate-700 hover:underline">
                  <Download size={12} className="shrink-0" /> {e.nombre_archivo}
                </button>
              )}
            </li>
          ))}
        </ul>
      )}

      {!soloLectura && activo.evidenciable && (
        <form onSubmit={guardar} className="space-y-2">
          <p className="text-[11px] text-slate-500">Basta con uno: comentario, enlace o archivo.</p>
          <textarea rows={2} maxLength={4000} value={form.comentario} disabled={busy} aria-label="Comentario" onChange={(e) => set({ comentario: e.target.value })}
            placeholder="Comentario. Ej.: No está afectado, el módulo vulnerable no existe en esta versión" className={inputCls} />
          <input value={form.enlace} maxLength={1000} disabled={busy} aria-label="Enlace" onChange={(e) => set({ enlace: e.target.value })}
            placeholder="Enlace: https://…" className={inputCls} />
          <label className="flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <Paperclip size={14} />
            <input key={activo.evidencias.length} type="file" accept={TIPOS} disabled={busy} aria-label="Archivo" onChange={(e) => set({ archivo: e.target.files?.[0] ?? null })} />
            <span className="text-[11px] text-slate-400">PDF, imagen, correo, Word, Excel, txt o zip · hasta {MAX_MB} MB</span>
          </label>
          {iguales > 0 && (
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input type="checkbox" checked={form.alcance === "version"} disabled={busy} onChange={(e) => set({ alcance: e.target.checked ? "version" : "equipo" })} />
              Aplicar también a los otros {iguales} equipo(s) con la versión {activo.version_detectada}
            </label>
          )}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-slate-500">La etiqueta queda en:</span>
            {Object.entries(RESULTADOS).map(([k, [texto, cls]]) => (
              <button key={k} type="button" disabled={busy} aria-pressed={resultado === k} onClick={() => set({ elegido: k })}
                className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${resultado === k ? `${cls} ring-2 ring-slate-400` : "bg-white text-slate-500 ring-1 ring-slate-200 hover:bg-slate-100"}`}>
                {texto}
              </button>
            ))}
            <button type="submit" disabled={busy}
              className="ml-auto rounded-lg bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              {busy ? "Guardando…" : "Guardar evidencia"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
