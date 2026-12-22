import { useRef, useState } from "react";
import { AlertTriangle, FileSpreadsheet, Upload, X } from "lucide-react";

import { importarCves } from "../../services/activosExpuestos/activosExpuestosApi";
import { ESTADOS_CVE } from "./cveEstados";
import { textoCorrelacion } from "./correlacionTexto";

function EstadoTexto({ estado }) {
  const x = ESTADOS_CVE[estado];
  if (!x) return <span className="text-slate-500">{estado}</span>;
  return <span className="inline-flex items-center gap-1.5"><span className={`h-2 w-2 rounded-full ${x.dot}`} />{x.label}</span>;
}

const CAMPOS = {
  estado: "Estado", criticidad: "Criticidad", exposicion: "Exposición", responsable_tecnico: "Responsable técnico",
  duenio_aplicacion: "Dueño del servicio / aplicación", dependencia: "Dependencia", accion_preventiva: "Acción preventiva",
  remediacion_definitiva: "Remediación definitiva", proximo_paso: "Próximo paso / bloqueo", observacion: "Observación",
  evidencia_referencia: "Evidencia", producto_componente: "Componente", producto_validado: "Producto", servicio_afectado: "Servicio afectado",
  cvss: "CVSS", fecha_deteccion: "Fecha de detección", trama_version_afectada: "Versiones afectadas",
  versiones_afectadas: "Versiones en nuestros equipos", version_corregida: "Versión corregida", impacto: "Impacto",
  observacion_correlacion: "Observación de correlación", aplicabilidad: "Aplicabilidad", correlacion_estado: "Correlación",
};

function Valor({ campo, value }) {
  if (!value) return <span className="text-slate-400">vacío</span>;
  if (campo === "estado") return <EstadoTexto estado={value} />;
  return <span className="line-clamp-3 whitespace-pre-line break-words" title={value}>{value}</span>;
}

/**
 * Importación del seguimiento de CVEs: el Excel de tres hojas o una sola tabla .xlsx/.csv con la columna CVE.
 * Primero muestra una vista previa; solo guarda al confirmar. Un número de CVE que ya existe se actualiza.
 */
export default function ImportarCves({ onClose, onImported }) {
  const inputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const pick = async (selected) => {
    if (!selected) return;
    setBusy("simular");
    setError("");
    setPreview(null);
    setResult(null);
    setFile(selected);
    try {
      setPreview(await importarCves(selected, { simular: true }));
    } catch (err) {
      setError(err.message);
      setFile(null);
    } finally {
      setBusy("");
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const confirm = async () => {
    setBusy("importar");
    setError("");
    try {
      const r = await importarCves(file);
      setResult(r);
      setPreview(null);
      setFile(null);
      onImported?.(r);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const r = result ?? preview;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="importar-cves-title">
      <div className="max-h-[90vh] w-full max-w-4xl space-y-4 overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold text-rose-600">CVEs</p>
            <h2 id="importar-cves-title" className="text-xl font-bold text-slate-900">Importar Excel o CSV de seguimiento</h2>
            <p className="mt-1 text-xs text-slate-500">
              Sirve el Excel de seguimiento o una tabla .xlsx / .csv con la columna CVE y los datos a actualizar. Si el número de
              CVE ya existe, no se duplica: se actualizan estado, responsable, dueño, criticidad, exposición, acciones, próximo paso y
              observación, y se completan las versiones que falten. Una celda vacía no borra nada y el motivo del estado es opcional.
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={!!busy} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar"><X size={20} /></button>
        </div>

        <div className="flex items-center gap-3 rounded-xl border border-slate-200 p-4">
          <FileSpreadsheet className="text-emerald-600" size={26} />
          <p className="flex-1 text-sm text-slate-600">{file ? file.name : "Selecciona el .xlsx o .csv"}</p>
          <input ref={inputRef} type="file" accept=".xlsx,.csv" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
          <button type="button" disabled={!!busy} onClick={() => inputRef.current?.click()}
            className="inline-flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">
            <Upload size={16} /> {busy === "simular" ? "Leyendo…" : "Seleccionar archivo"}
          </button>
        </div>

        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}

        {r && (
          <div className="space-y-3">
            <p className={`text-xs font-semibold ${result ? "text-emerald-700" : "text-rose-600"}`}>
              {result ? `IMPORTACIÓN TERMINADA · ${r.archivo}` : "VISTA PREVIA · TODAVÍA NO SE GUARDA NADA"}
            </p>
            <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
              {[["CVEs nuevos", r.nuevos], [result ? "Actualizados" : "Se actualizan", r.actualizados], ["Sin cambios", r.sin_cambios], ["Filas del archivo", r.filas]].map(([l, v]) => (
                <div key={l} className="rounded-xl bg-slate-50 p-3"><p className="text-xs text-slate-500">{l}</p><p className="text-2xl font-bold text-slate-900">{v}</p></div>
              ))}
            </div>
            {result?.correlacion && (
              <p className="rounded-xl border border-violet-200 bg-violet-50 p-3 text-xs text-violet-900">
                Cruce con el inventario: {textoCorrelacion(result.correlacion)}
              </p>
            )}
            {r.advertencias.length > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                <p className="mb-1 flex items-center gap-1 font-semibold"><AlertTriangle size={14} /> Para revisión ({r.advertencias.length})</p>
                <ul className="list-disc space-y-0.5 pl-5">{r.advertencias.map((a) => <li key={a}>{a}</li>)}</ul>
              </div>
            )}
            {r.lista_nuevos.length > 0 && (
              <div className="max-h-56 overflow-y-auto rounded-xl border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500"><tr><th className="px-3 py-2">ID</th><th className="px-3 py-2">CVE / alerta</th><th className="px-3 py-2">Estado</th><th className="px-3 py-2">Activos</th></tr></thead>
                  <tbody>
                    {r.lista_nuevos.map((n) => (
                      <tr key={n.id_origen} className="border-t border-slate-100">
                        <td className="px-3 py-1.5 font-semibold">{n.id_origen}</td>
                        <td className="px-3 py-1.5">{n.cve}</td>
                        <td className="px-3 py-1.5"><EstadoTexto estado={n.estado} /></td>
                        <td className="px-3 py-1.5">{n.activos}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {r.lista_actualizados.length > 0 && (
              <div className="max-h-72 overflow-auto rounded-xl border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-slate-500"><tr><th className="px-3 py-2">CVE</th><th className="px-3 py-2">Dato</th><th className="px-3 py-2">Ahora</th><th className="px-3 py-2">Según el archivo</th></tr></thead>
                  <tbody>
                    {r.lista_actualizados.flatMap((n) => n.cambios.map((c, i) => (
                      <tr key={`${n.id_origen}-${c.campo}`} className={`align-top ${i === 0 ? "border-t border-slate-200" : ""}`}>
                        <td className="whitespace-nowrap px-3 py-1.5">{i === 0 && <><b>{n.cve}</b><br /><span className="text-slate-400">{n.id_origen}</span></>}</td>
                        <td className="px-3 py-1.5 text-slate-500">{CAMPOS[c.campo] ?? c.campo}</td>
                        <td className="px-3 py-1.5 text-slate-500"><Valor campo={c.campo} value={c.antes} /></td>
                        <td className="px-3 py-1.5 font-medium text-slate-800"><Valor campo={c.campo} value={c.despues} /></td>
                      </tr>
                    )))}
                  </tbody>
                </table>
              </div>
            )}
            {r.sin_cambios > 0 && <p className="text-xs text-slate-500">Ya existen y no cambian: {r.lista_sin_cambios.join(", ")}</p>}
          </div>
        )}

        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <button type="button" onClick={onClose} disabled={!!busy} className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 disabled:opacity-50">
            {result ? "Cerrar" : "Cancelar"}
          </button>
          {preview && (
            <button type="button" onClick={confirm} disabled={!!busy || !(preview.nuevos || preview.actualizados)}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              <Upload size={16} /> {busy === "importar" ? "Importando…" : preview.nuevos || preview.actualizados
                ? `Confirmar (${preview.nuevos} nuevo(s), ${preview.actualizados} a actualizar)` : "No hay cambios"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
