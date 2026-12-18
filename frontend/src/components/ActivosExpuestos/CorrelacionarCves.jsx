import { useEffect, useState } from "react";
import { GitCompareArrows, X } from "lucide-react";

import { correlacionarCves } from "../../services/activosExpuestos/activosExpuestosApi";

const fmt = (n) => Number(n ?? 0).toLocaleString("es-MX");

/** Cruza todos los CVEs con todo el inventario: primero vista previa, luego confirmación. */
export default function CorrelacionarCves({ onClose, onDone }) {
  const [preview, setPreview] = useState(null);
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState("simular");
  const [error, setError] = useState("");

  useEffect(() => {
    let vivo = true;
    correlacionarCves()
      .then((r) => { if (vivo) setPreview(r); })
      .catch((err) => { if (vivo) setError(err.message); })
      .finally(() => { if (vivo) setBusy(""); });
    return () => { vivo = false; };
  }, []);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const confirmar = async () => {
    setBusy("guardar");
    setError("");
    try {
      const r = await correlacionarCves({ guardar: true });
      setResult(r);
      onDone?.(r);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
    }
  };

  const r = result ?? preview;
  const hayCambios = preview && (preview.nuevos || preview.actualizados || preview.retirados);

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="correlacionar-title">
      <div className="max-h-[90vh] w-full max-w-3xl space-y-4 overflow-y-auto rounded-2xl bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold text-rose-600">CVEs</p>
            <h2 id="correlacionar-title" className="text-xl font-bold text-slate-900">Correlacionar con el inventario</h2>
            <p className="mt-1 text-xs text-slate-500">
              Cruza todos los CVEs con todos los equipos del inventario por producto y versión. Agrega los equipos que falten,
              actualiza los que cambiaron de versión y retira los que ya no tienen el producto. No toca los equipos que vienen
              del Excel de seguimiento ni los que el analista ya revisó, y no duplica nada.
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={!!busy} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar"><X size={20} /></button>
        </div>

        {busy === "simular" && <p className="text-sm text-slate-500">Calculando la vista previa…</p>}
        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}

        {r && (
          <div className="space-y-3">
            <p className={`text-xs font-semibold ${result ? "text-emerald-700" : "text-rose-600"}`}>
              {result ? "CORRELACIÓN GUARDADA · QUEDA EN EL HISTORIAL DE CADA CVE" : "VISTA PREVIA · TODAVÍA NO SE GUARDA NADA"}
            </p>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              {[["Vínculos nuevos", r.nuevos, "text-violet-700"], ["En rango afectado", r.en_rango, "text-red-700"],
                ["Por validar", r.por_validar, "text-amber-700"], ["CVEs con cambios", r.cves_con_cambios, "text-slate-800"]].map(([l, v, c]) => (
                <div key={l} className="rounded-xl border border-slate-200 p-3">
                  <p className="text-xs text-slate-500">{l}</p>
                  <p className={`text-xl font-bold ${c}`}>{fmt(v)}</p>
                </div>
              ))}
            </div>
            {(r.actualizados > 0 || r.retirados > 0) && (
              <p className="text-xs text-slate-600">
                Además: {fmt(r.actualizados)} vínculo(s) automático(s) actualizado(s) y {fmt(r.retirados)} retirado(s) porque el equipo ya no tiene el producto.
              </p>
            )}
            {r.detalle.length > 0 ? (
              <div className="overflow-x-auto rounded-xl border border-slate-200">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>{["ID", "CVE", "Producto", "Equipos con el producto", "Nuevos", "Actualizados", "Retirados", "En rango"].map((h) => (
                      <th key={h} className="whitespace-nowrap px-3 py-2">{h}</th>))}</tr>
                  </thead>
                  <tbody>
                    {r.detalle.map((d) => (
                      <tr key={d.cve_id} className="border-t border-slate-100">
                        <td className="whitespace-nowrap px-3 py-1.5 font-semibold text-slate-600">{d.id_origen}</td>
                        <td className="px-3 py-1.5 font-semibold text-slate-800">{d.cve}</td>
                        <td className="px-3 py-1.5 text-slate-600">{d.producto}</td>
                        <td className="px-3 py-1.5 text-slate-600">{fmt(d.equipos)}</td>
                        <td className="px-3 py-1.5 font-semibold text-violet-700">{fmt(d.nuevos)}</td>
                        <td className="px-3 py-1.5 text-slate-600">{fmt(d.actualizados)}</td>
                        <td className="px-3 py-1.5 text-slate-600">{fmt(d.retirados)}</td>
                        <td className="px-3 py-1.5 text-red-700">{fmt(d.en_rango)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-800">
                Todo está al día: no hay vínculos por agregar, actualizar ni retirar.
              </p>
            )}
            <p className="text-xs text-slate-500">
              {fmt(r.cves_revisados)} CVE(s) revisados · {fmt(r.sin_cambios)} ya estaban al día (los marcados «No aplica» no se revisan).
            </p>
            {r.sin_producto.length > 0 && (
              <div className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                <p className="mb-1 font-semibold">
                  {r.sin_producto.length} CVE(s) no se pueden cruzar porque el Producto está vacío o no se reconoce
                  (complételo en el CVE, por ejemplo «PHP», «OpenSSL», «nginx»):
                </p>
                <p>{r.sin_producto.map((s) => `${s.id_origen ?? "—"} ${s.cve ?? ""}${s.producto_validado ? ` («${s.producto_validado}»)` : ""}`).join(" · ")}</p>
              </div>
            )}
          </div>
        )}

        <div className="flex justify-end gap-2 border-t border-slate-100 pt-4">
          <button type="button" onClick={onClose} disabled={!!busy} className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 disabled:opacity-50">
            {result ? "Cerrar" : "Cancelar"}
          </button>
          {preview && !result && (
            <button type="button" onClick={confirmar} disabled={!!busy || !hayCambios}
              className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50">
              <GitCompareArrows size={16} /> {busy === "guardar" ? "Guardando…" : hayCambios ? "Confirmar correlación" : "No hay cambios"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
