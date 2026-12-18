import { useState } from "react";
import { FileSpreadsheet, FileText } from "lucide-react";

import { getDashboard, getTodosLosCasos } from "../../services/tacCheckpoint/tacCheckpointApi";
import { ORDEN_ENTIDADES } from "./campos";
import { exportarExcel, exportarPdfGerencial } from "../../utils/tacCheckpoint/exportTac";

/**
 * Excel: la matriz tal cual (con los filtros recibidos).
 * PDF: reporte gerencial de una página por entidad: solo la elegida, o Check Point y Ebtel
 * (una página cada una) cuando no hay entidad elegida.
 */
export default function ExportButtons({ filtros = {}, filtrosTexto = "", entidad = "", onError }) {
  const [busy, setBusy] = useState("");

  const run = (tipo, fn) => async () => {
    setBusy(tipo);
    onError?.("");
    try {
      await fn();
    } catch (err) {
      onError?.(err.message);
    } finally {
      setBusy("");
    }
  };

  const excel = run("excel", async () => {
    const data = await getTodosLosCasos(filtros);
    await exportarExcel(data.items, filtrosTexto, entidad);
  });
  const pdf = run("pdf", async () => {
    const entidades = entidad ? [entidad] : ORDEN_ENTIDADES;
    const datos = await Promise.all(entidades.map((e) => getDashboard(e)));
    exportarPdfGerencial(entidades.map((e, i) => ({ entidad: e, data: datos[i] })));
  });

  return (
    <div className="flex gap-2">
      <button type="button" onClick={excel} disabled={Boolean(busy)}
        className="flex h-10 items-center gap-2 rounded-lg border border-emerald-600 px-4 text-sm font-bold text-emerald-700 hover:bg-emerald-50 disabled:opacity-60">
        <FileSpreadsheet size={17} /> {busy === "excel" ? "Generando…" : "Excel"}
      </button>
      <button type="button" onClick={pdf} disabled={Boolean(busy)}
        className="flex h-10 items-center gap-2 rounded-lg border border-red-600 px-4 text-sm font-bold text-red-700 hover:bg-red-50 disabled:opacity-60"
        title={entidad ? "Reporte gerencial de una página con gráficos"
          : "Reporte gerencial con una página por entidad (Check Point y Ebtel)"}>
        <FileText size={17} /> {busy === "pdf" ? "Generando…" : "PDF gerencial"}
      </button>
    </div>
  );
}
