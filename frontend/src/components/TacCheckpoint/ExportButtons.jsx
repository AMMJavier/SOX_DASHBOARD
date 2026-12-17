import { useState } from "react";
import { FileSpreadsheet, FileText } from "lucide-react";

import { getDashboard, getTodosLosCasos } from "../../services/tacCheckpoint/tacCheckpointApi";
import { exportarExcel, exportarPdfGerencial } from "../../utils/tacCheckpoint/exportTac";

/**
 * Excel: la matriz tal cual (con los filtros recibidos).
 * PDF: reporte gerencial de una página con todos los casos.
 */
export default function ExportButtons({ filtros = {}, filtrosTexto = "", onError }) {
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
    await exportarExcel(data.items, filtrosTexto);
  });
  const pdf = run("pdf", async () => exportarPdfGerencial(await getDashboard()));

  return (
    <div className="flex gap-2">
      <button type="button" onClick={excel} disabled={Boolean(busy)}
        className="flex h-10 items-center gap-2 rounded-lg border border-emerald-600 px-4 text-sm font-bold text-emerald-700 hover:bg-emerald-50 disabled:opacity-60">
        <FileSpreadsheet size={17} /> {busy === "excel" ? "Generando…" : "Excel"}
      </button>
      <button type="button" onClick={pdf} disabled={Boolean(busy)}
        className="flex h-10 items-center gap-2 rounded-lg border border-red-600 px-4 text-sm font-bold text-red-700 hover:bg-red-50 disabled:opacity-60"
        title="Reporte gerencial de una página con gráficos">
        <FileText size={17} /> {busy === "pdf" ? "Generando…" : "PDF gerencial"}
      </button>
    </div>
  );
}
