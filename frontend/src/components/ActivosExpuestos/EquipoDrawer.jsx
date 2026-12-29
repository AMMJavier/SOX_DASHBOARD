import { useEffect, useState } from "react";
import { AlertTriangle, Save, X } from "lucide-react";

import { updateEquipo } from "../../services/activosExpuestos/activosExpuestosApi";

const CAMPOS = [
  ["equipo", "Equipo"],
  ["dominio", "Dominio"],
  ["ip_waf", "IP WAF"],
  ["ip_publica", "IP pública"],
  ["ip_principal", "IP principal"],
  ["comentario", "Comentario"],
];
const LARGOS = new Set(["dominio", "comentario"]);

/** Edita los datos de red y el comentario de un equipo (se aplican a todas sus aplicaciones). */
export default function EquipoDrawer({ equipo, onClose, onSaved }) {
  const [draft, setDraft] = useState(() => Object.fromEntries(CAMPOS.map(([k]) => [k, equipo[k] ?? ""])));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !saving) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [saving, onClose]);

  const save = async (e) => {
    e.preventDefault();
    if (!draft.equipo.trim()) {
      setError("El campo Equipo es obligatorio.");
      return;
    }
    const cambios = Object.fromEntries(
      CAMPOS.map(([k]) => [k, draft[k].trim()]).filter(([k, v]) => v !== String(equipo[k] ?? "").trim()),
    );
    if (!Object.keys(cambios).length && equipo.variantes <= 1) {
      onClose();
      return;
    }
    setSaving(true);
    setError("");
    try {
      // Con datos distintos entre filas se envían todos los campos para unificarlos.
      // El comentario solo va si se cambió: si no, borraría los comentarios propios de cada aplicación.
      const body = equipo.variantes > 1
        ? Object.fromEntries(CAMPOS.map(([k]) => [k, draft[k].trim()]).filter(([k]) => k !== "comentario" || k in cambios))
        : cambios;
      const r = await updateEquipo(equipo.equipo, body);
      onSaved(r);
    } catch (err) {
      setError(err.message || "No se pudo guardar.");
    } finally {
      setSaving(false);
    }
  };

  const inputCls = "w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500";

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40" onClick={() => !saving && onClose()}>
      <aside role="dialog" aria-modal="true" aria-label={`Editar ${equipo.equipo}`} onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-xl space-y-4 overflow-y-auto bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold text-rose-600">EDITAR EQUIPO</p>
            <h2 className="mt-1 break-words text-xl font-bold text-slate-900">{equipo.equipo}</h2>
            <p className="mt-1 text-sm text-slate-500">
              Los cambios se aplican a las {equipo.registros.toLocaleString("es-EC")} filas del equipo y quedan en el historial de cambios.
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={saving} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar">
            <X size={22} />
          </button>
        </div>

        {equipo.variantes > 1 && (
          <p className="flex gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
            <AlertTriangle size={18} className="mt-0.5 shrink-0" />
            Las aplicaciones de este equipo tienen datos de red distintos entre sí. Al guardar, todas quedan con los valores de este formulario.
          </p>
        )}
        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}

        <form onSubmit={save} className="space-y-3">
          {CAMPOS.map(([k, label]) => (
            <label key={k} className="block space-y-1">
              <span className="text-xs font-medium text-slate-500">{label}{k === "equipo" ? " *" : ""}</span>
              {LARGOS.has(k) ? (
                <textarea rows={k === "dominio" ? 3 : 2} maxLength={k === "comentario" ? 1000 : undefined} value={draft[k]} disabled={saving}
                  placeholder={k === "comentario" ? "Ej.: DADO DE BAJA" : undefined} onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))} className={inputCls} />
              ) : (
                <input value={draft[k]} disabled={saving} onChange={(e) => setDraft((d) => ({ ...d, [k]: e.target.value }))} className={inputCls} />
              )}
              {k === "comentario" && !equipo.comentario && equipo.comentadas > 0 && (
                <span className="block text-xs text-amber-700">
                  {equipo.comentadas.toLocaleString("es-EC")} aplicaciones ya tienen su propio comentario: si escribes uno aquí, lo reemplaza en todas.
                </span>
              )}
            </label>
          ))}
          <p className="rounded-lg bg-slate-50 p-3 text-xs text-slate-500">
            Varios dominios: sepáralos con <b>|</b> y pon la IP WAF y la IP pública de cada uno en el mismo orden, también con <b>|</b>.
            Ej.: dominio <code>pda.claro.com.ec | thirdpartyapis.claro.com.ec</code>, IP WAF <code>167.86.46.95 | N/A</code>.
            Los alias del mismo dominio van con <b>;</b>. Sin WAF: <code>N/A</code>.
          </p>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={onClose} disabled={saving} className="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-700">Cancelar</button>
            <button type="submit" disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              <Save size={16} /> {saving ? "Guardando…" : "Guardar"}
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}
