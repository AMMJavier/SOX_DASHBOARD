import { useRef, useState } from "react";
import { CheckCircle2, FileSpreadsheet, Upload, X } from "lucide-react";

import { uploadArchivo } from "../../services/activosExpuestos/activosExpuestosApi";
import { ErrorBox } from "./ui";

const fmt = (n) => Number(n ?? 0).toLocaleString("es-EC");

function Detectado({ r }) {
  return (
    <p className="text-xs text-slate-600">
      {r.formato === "csv"
        ? `CSV · delimitador ${r.delimitador} · ${r.codificacion}`
        : `Excel · hoja "${r.hoja}"`}
      {" · columnas: "}
      {r.columnas_cargadas.join(", ")}
      {r.columnas_ignoradas.length > 0 && ` · ignoradas: ${r.columnas_ignoradas.join(", ")}`}
      {r.filas_sin_equipo > 0 && ` · ${fmt(r.filas_sin_equipo)} filas sin Equipo descartadas`}
    </p>
  );
}

function ListaEquipos({ title, items, total, tone }) {
  if (!total) return null;
  return (
    <details className={`rounded-xl border p-3 text-sm ${tone}`}>
      <summary className="cursor-pointer font-semibold">
        {title} ({fmt(total)}){items.length < total ? ` · se muestran ${items.length}` : ""}
      </summary>
      <ul className="mt-2 max-h-56 columns-1 gap-6 overflow-y-auto text-xs sm:columns-2 lg:columns-3">
        {items.map((e) => (
          <li key={e.equipo} className="break-inside-avoid py-0.5">
            <span className="font-semibold">{e.equipo}</span> · {fmt(e.filas)} fila(s)
          </li>
        ))}
      </ul>
    </details>
  );
}

function Resumen({ r }) {
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          ["Equipos nuevos", r.equipos_nuevos, "text-emerald-700"],
          ["Filas a ingresar", r.filas_insertadas, "text-emerald-700"],
          ["Equipos ya existentes (omitidos)", r.equipos_omitidos, "text-amber-700"],
          ["Filas omitidas", r.filas_omitidas, "text-amber-700"],
        ].map(([label, value, color]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">{label}</p>
            <p className={`text-2xl font-bold ${color}`}>{fmt(value)}</p>
          </div>
        ))}
      </div>
      <Detectado r={r} />
      <ListaEquipos title="Equipos nuevos" items={r.lista_nuevos} total={r.equipos_nuevos} tone="border-emerald-200 bg-emerald-50 text-emerald-900" />
      <ListaEquipos title="Equipos omitidos porque ya existen" items={r.lista_omitidos} total={r.equipos_omitidos} tone="border-amber-200 bg-amber-50 text-amber-900" />
    </div>
  );
}

/**
 * Carga de .xlsx o .csv en aplicaciones_expuestas_activos (se puede repetir n veces).
 * 1) Al elegir el archivo se simula la carga y se muestra qué equipos entran y cuáles se omiten.
 * 2) Con "Confirmar carga" se ingresan solo los equipos nuevos.
 */
export default function CargaArchivo({ onLoaded }) {
  const inputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const reset = () => {
    setFile(null);
    setPreview(null);
    if (inputRef.current) inputRef.current.value = "";
  };

  const pick = async (selected) => {
    if (!selected) return;
    setBusy("simular");
    setError("");
    setResult(null);
    setPreview(null);
    setFile(selected);
    try {
      setPreview(await uploadArchivo(selected, { simular: true }));
    } catch (err) {
      setError(err.message);
      reset();
    } finally {
      setBusy("");
    }
  };

  const confirm = async () => {
    if (!file || busy) return;
    setBusy("cargar");
    setError("");
    try {
      const r = await uploadArchivo(file);
      setResult(r);
      reset();
      onLoaded?.(r);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <FileSpreadsheet className="shrink-0 text-emerald-600" size={30} />
        <div className="min-w-56 flex-1">
          <p className="font-bold text-slate-900">Seleccionar archivo</p>
          <p className="text-xs text-slate-500">
            Excel (.xlsx) o CSV con cualquier delimitador: coma, punto y coma, tabulador o barra. Se detecta solo.
          </p>
        </div>
        <input ref={inputRef} type="file" accept=".xlsx,.csv,.txt" className="hidden" onChange={(e) => pick(e.target.files?.[0])} />
        <button type="button" disabled={!!busy} onClick={() => inputRef.current?.click()}
          className="flex items-center gap-2 rounded-xl bg-slate-900 px-4 py-3 text-sm font-bold text-white disabled:opacity-50">
          <Upload size={16} />
          {busy === "simular" ? "Leyendo archivo…" : "Seleccionar archivo"}
        </button>
      </div>

      <ErrorBox message={error} />

      {preview && (
        <div className="space-y-4 rounded-2xl border border-rose-200 bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <p className="text-xs font-semibold text-rose-600">VISTA PREVIA · TODAVÍA NO SE GUARDA NADA</p>
              <p className="mt-1 font-bold text-slate-900">{preview.archivo}</p>
            </div>
            <button type="button" onClick={reset} disabled={!!busy} aria-label="Descartar archivo" className="rounded-lg p-2 hover:bg-slate-100">
              <X size={18} />
            </button>
          </div>
          <Resumen r={preview} />
          <div className="flex flex-wrap justify-end gap-2 border-t border-slate-100 pt-4">
            <button type="button" onClick={reset} disabled={!!busy}
              className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
              Cancelar
            </button>
            <button type="button" onClick={confirm} disabled={!!busy || !preview.filas_insertadas}
              className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              <Upload size={16} />
              {busy === "cargar" ? "Cargando…" : preview.filas_insertadas
                ? `Confirmar carga de ${fmt(preview.equipos_nuevos)} equipo(s)`
                : "No hay equipos nuevos"}
            </button>
          </div>
        </div>
      )}

      {result && (
        <div className="space-y-4 rounded-2xl border border-emerald-200 bg-white p-5 shadow-sm">
          <p className="flex items-center gap-2 font-bold text-emerald-700">
            <CheckCircle2 size={19} />
            {result.archivo}: {fmt(result.equipos_nuevos)} equipo(s) nuevos y {fmt(result.filas_insertadas)} fila(s) ingresadas.
          </p>
          <Resumen r={result} />
        </div>
      )}
    </div>
  );
}
