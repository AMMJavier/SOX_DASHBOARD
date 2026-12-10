import { useEffect, useState } from "react";
import { Plus, X } from "lucide-react";

import { createCve } from "../../services/activosExpuestos/activosExpuestosApi";
import { ESTADOS_CVE } from "./cveEstados";

const CRITICIDADES = ["Crítica", "Alta", "Media", "Baja"];
// Un CVE nuevo empieza sin mitigar; para marcarlo mitigado se usa «Cambiar estado» con evidencia.
const ESTADOS_INICIALES = ["PENDIENTE", "EN_VALIDACION"];

const CAMPOS_TEXTO = [
  ["trama_version_afectada", "Trama de versión afectada"],
  ["versiones_afectadas", "Versiones afectadas"],
  ["version_corregida", "Versión corregida"],
  ["accion_preventiva", "Acción preventiva"],
  ["remediacion_definitiva", "Remediación definitiva"],
  ["observacion", "Observación"],
];

const VACIO = {
  cve_codigo: "", nombre_alerta: "", id_origen: "", servicio_afectado: "", producto_validado: "",
  criticidad: "", cvss: "", estado: "PENDIENTE", responsable_tecnico: "", duenio_aplicacion: "",
  ...Object.fromEntries(CAMPOS_TEXTO.map(([k]) => [k, ""])),
};

/** Alta manual de un CVE nuevo (a medida que salen), sin pasar por el Excel. */
export default function NuevoCve({ onClose, onCreated }) {
  const [form, setForm] = useState(VACIO);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !saving) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [saving, onClose]);

  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    const codigo = form.cve_codigo.trim().toUpperCase();
    if (codigo && !/^CVE-\d{4}-\d{4,}$/.test(codigo)) {
      setError("El código debe tener el formato CVE-AAAA-NNNN (ej.: CVE-2024-4577).");
      return;
    }
    if (!codigo && !form.nombre_alerta.trim()) {
      setError("Escriba el código CVE o, si no tiene, el nombre de la alerta.");
      return;
    }
    if (!form.servicio_afectado.trim()) {
      setError("Servicio afectado es obligatorio.");
      return;
    }
    const body = Object.fromEntries(Object.entries({ ...form, cve_codigo: codigo }).filter(([, v]) => String(v).trim() !== ""));
    setSaving(true);
    try {
      const r = await createCve(body);
      onCreated(r.item);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const inputCls = "w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500";
  const label = (text, required) => (
    <span className="text-xs font-medium text-slate-500">{text}{required ? " *" : ""}</span>
  );

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40" onClick={() => !saving && onClose()}>
      <aside role="dialog" aria-modal="true" aria-label="Nuevo CVE" onClick={(e) => e.stopPropagation()}
        className="h-full w-full max-w-2xl space-y-4 overflow-y-auto bg-white p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-4">
          <div>
            <p className="text-xs font-semibold text-rose-600">CVEs</p>
            <h2 className="mt-1 text-xl font-bold text-slate-900">Nuevo CVE</h2>
            <p className="mt-1 text-sm text-slate-500">
              Registra una vulnerabilidad nueva. Si no escribes un ID, se asigna MAN-001, MAN-002… El alta queda en el historial del CVE.
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={saving} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar">
            <X size={22} />
          </button>
        </div>

        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}

        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
          <label className="space-y-1">
            {label("Código CVE")}
            <input value={form.cve_codigo} onChange={set("cve_codigo")} disabled={saving} placeholder="CVE-2024-4577" className={inputCls} />
          </label>
          <label className="space-y-1">
            {label("ID de seguimiento")}
            <input value={form.id_origen} onChange={set("id_origen")} disabled={saving} placeholder="Automático (MAN-…)" className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("Nombre de la alerta (si no tiene CVE)")}
            <input value={form.nombre_alerta} onChange={set("nombre_alerta")} disabled={saving} className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("Servicio afectado", true)}
            <input value={form.servicio_afectado} onChange={set("servicio_afectado")} disabled={saving} placeholder="Ej.: PHP en servidores de firma" className={inputCls} />
          </label>
          <label className="space-y-1">
            {label("Producto")}
            <input value={form.producto_validado} onChange={set("producto_validado")} disabled={saving} placeholder="Ej.: PHP" className={inputCls} />
          </label>
          <div className="grid grid-cols-2 gap-3">
            <label className="space-y-1">
              {label("Severidad")}
              <select value={form.criticidad} onChange={set("criticidad")} disabled={saving} className={inputCls}>
                <option value="">—</option>
                {CRITICIDADES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
            <label className="space-y-1">
              {label("CVSS")}
              <input value={form.cvss} onChange={set("cvss")} disabled={saving} inputMode="decimal" placeholder="9.8" className={inputCls} />
            </label>
          </div>
          <label className="space-y-1">
            {label("Estado inicial")}
            <select value={form.estado} onChange={set("estado")} disabled={saving} className={inputCls}>
              {ESTADOS_INICIALES.map((e) => <option key={e} value={e}>{ESTADOS_CVE[e].label}</option>)}
            </select>
          </label>
          <label className="space-y-1">
            {label("Responsable técnico")}
            <input value={form.responsable_tecnico} onChange={set("responsable_tecnico")} disabled={saving} className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("Dueño del servicio / aplicación")}
            <input value={form.duenio_aplicacion} onChange={set("duenio_aplicacion")} disabled={saving} className={inputCls} />
          </label>
          {CAMPOS_TEXTO.map(([k, text]) => (
            <label key={k} className="space-y-1 sm:col-span-2">
              {label(text)}
              <textarea rows={k === "observacion" ? 4 : 2} value={form[k]} onChange={set(k)} disabled={saving} className={inputCls} />
            </label>
          ))}
          <div className="flex justify-end gap-2 sm:col-span-2">
            <button type="button" onClick={onClose} disabled={saving} className="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-700">
              Cancelar
            </button>
            <button type="submit" disabled={saving}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              <Plus size={16} /> {saving ? "Guardando…" : "Crear CVE"}
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}
