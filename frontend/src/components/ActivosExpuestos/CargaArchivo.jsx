import { useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, FileSpreadsheet, Upload, X } from "lucide-react";

import { uploadArchivo } from "../../services/activosExpuestos/activosExpuestosApi";
import { ErrorBox } from "./ui";
import { textoCorrelacion } from "./correlacionTexto";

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

function ListaEquipos({ title, items, total, tone, unidad = "aplicación(es)" }) {
  if (!total) return null;
  return (
    <details className={`rounded-xl border p-3 text-sm ${tone}`}>
      <summary className="cursor-pointer font-semibold">
        {title} ({fmt(total)}){items.length < total ? ` · se muestran ${items.length}` : ""}
      </summary>
      <ul className="mt-2 max-h-56 columns-1 gap-6 overflow-y-auto text-xs sm:columns-2 lg:columns-3">
        {items.map((e) => (
          <li key={e.equipo} className="break-inside-avoid py-0.5">
            <span className="font-semibold">{e.equipo}</span> · {fmt(e.filas)} {unidad}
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
          ["Aplicaciones nuevas a ingresar", r.filas_insertadas, "text-emerald-700"],
          ["Equipos nuevos", r.equipos_nuevos, "text-emerald-700"],
          ["Equipos existentes con aplicaciones nuevas", r.equipos_ampliados, "text-emerald-700"],
          ["Aplicaciones que ya existen (omitidas)", r.filas_omitidas, "text-amber-700"],
        ].map(([label, value, color]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">{label}</p>
            <p className={`text-2xl font-bold ${color}`}>{fmt(value)}</p>
          </div>
        ))}
      </div>
      <Detectado r={r} />
      {r.filas_repetidas > 0 && (
        <p className="text-xs text-slate-600">
          {fmt(r.filas_repetidas)} fila(s) repetidas dentro del archivo (mismo equipo, aplicación, versión y ruta) se ingresan una sola vez.
        </p>
      )}
      {r.equipos_red_distinta > 0 && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <p>
            {fmt(r.equipos_red_distinta)} equipo(s) ya existentes traen en el archivo otro dominio, IP WAF o IP. Sus aplicaciones nuevas
            se ingresan con los datos de red que el equipo ya tiene; si los del archivo son los correctos, edítalos con el lápiz en Inventario.
          </p>
        </div>
      )}
      <ListaEquipos title="Equipos nuevos" items={r.lista_nuevos} total={r.equipos_nuevos} tone="border-emerald-200 bg-emerald-50 text-emerald-900" />
      <ListaEquipos title="Equipos existentes con aplicaciones nuevas" items={r.lista_ampliados ?? []} total={r.equipos_ampliados}
        unidad="aplicación(es) nueva(s)" tone="border-emerald-200 bg-emerald-50 text-emerald-900" />
      <ListaEquipos title="Equipos con datos de red distintos en el archivo" items={r.lista_red_distinta ?? []} total={r.equipos_red_distinta}
        unidad="aplicación(es) nueva(s)" tone="border-amber-200 bg-amber-50 text-amber-900" />
      <ListaEquipos title="Aplicaciones omitidas porque ya existen, por equipo" items={r.lista_omitidos} total={r.lista_omitidos?.length ?? 0}
        unidad="aplicación(es) omitida(s)" tone="border-slate-200 bg-slate-50 text-slate-700" />
    </div>
  );
}

/**
 * Carga de .xlsx o .csv en aplicaciones_expuestas_activos (se puede repetir n veces).
 * 1) Al elegir el archivo se simula la carga y se muestra qué aplicaciones entran y cuáles ya existen.
 * 2) Con "Confirmar carga" se ingresan solo las aplicaciones nuevas (equipo + aplicación + versión + ruta).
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
                ? `Confirmar carga de ${fmt(preview.filas_insertadas)} aplicación(es)`
                : "No hay aplicaciones nuevas"}
            </button>
          </div>
        </div>
      )}

      {result && (
        <div className="space-y-4 rounded-2xl border border-emerald-200 bg-white p-5 shadow-sm">
          <p className="flex items-center gap-2 font-bold text-emerald-700">
            <CheckCircle2 size={19} />
            {result.archivo}: {fmt(result.filas_insertadas)} aplicación(es) ingresadas ({fmt(result.equipos_nuevos)} equipo(s) nuevos, {fmt(result.equipos_ampliados)} existentes con aplicaciones nuevas).
          </p>
          {result.correlacion && (
            <p className="rounded-xl border border-violet-200 bg-violet-50 p-3 text-sm text-violet-900">{textoCorrelacion(result.correlacion)}</p>
          )}
          <Resumen r={result} />
        </div>
      )}
    </div>
  );
}
