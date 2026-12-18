import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Plus, Sparkles, X } from "lucide-react";

import { autocompletarCve, createCve } from "../../services/activosExpuestos/activosExpuestosApi";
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

// La URL llena siempre estos campos (es lo que se pidió); severidad y CVSS solo si están vacíos.
const SIEMPRE = ["producto_validado", "trama_version_afectada", "versiones_afectadas", "version_corregida"];
const SI_VACIO = ["cve_codigo", "criticidad", "cvss"];

const VACIO = {
  fuente_url: "", cve_codigo: "", nombre_alerta: "", servicio_afectado: "", producto_validado: "",
  criticidad: "", cvss: "", estado: "PENDIENTE", responsable_tecnico: "", duenio_aplicacion: "",
  ...Object.fromEntries(CAMPOS_TEXTO.map(([k]) => [k, ""])),
};

const ORIGEN_TEXTO = { NVD: "de NVD", "página": "de la página", inventario: "del inventario" };
const URL_RE = /^https?:\/\/\S+$/i;

/** Alta manual de un CVE nuevo (a medida que salen), sin pasar por el Excel. El ID es automático. */
export default function NuevoCve({ onClose, onCreated }) {
  const [form, setForm] = useState(VACIO);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [buscando, setBuscando] = useState(false);
  const [sugerido, setSugerido] = useState(null); // respuesta de /autocompletar
  const [origen, setOrigen] = useState({}); // campo -> "NVD" | "página" | "inventario"
  const ultimaUrl = useRef("");
  const formRef = useRef(form);
  formRef.current = form;

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape" && !saving) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [saving, onClose]);

  // Editar a mano un campo sugerido le quita la marca de origen.
  const set = (k) => (e) => {
    const value = e.target.value;
    setForm((f) => ({ ...f, [k]: value }));
    setOrigen((o) => (o[k] ? Object.fromEntries(Object.entries(o).filter(([c]) => c !== k)) : o));
  };

  const autocompletar = async () => {
    const url = form.fuente_url.trim();
    if (!URL_RE.test(url)) {
      setError("Escriba una URL que empiece con http:// o https://");
      return;
    }
    const codigo = form.cve_codigo.trim().toUpperCase();
    if (codigo && !/^CVE-\d{4}-\d{4,}$/.test(codigo)) {
      setError("El código debe tener el formato CVE-AAAA-NNNN (ej.: CVE-2024-4577).");
      return;
    }
    setError("");
    setBuscando(true);
    ultimaUrl.current = `${url}|${codigo}`;
    try {
      const r = await autocompletarCve(url, codigo);
      // Se decide con el formulario tal como está al llegar la respuesta.
      const actual = formRef.current;
      const valores = {};
      const nuevos = {};
      Object.entries(r.campos).forEach(([k, v]) => {
        if (v == null || v === "") return;
        if (SIEMPRE.includes(k) || (SI_VACIO.includes(k) && !String(actual[k]).trim())) {
          valores[k] = String(v);
          nuevos[k] = r.origen[k];
        }
      });
      setForm((f) => ({ ...f, ...valores }));
      setOrigen((o) => ({ ...o, ...nuevos }));
      setSugerido(r);
    } catch (err) {
      setError(err.message);
      setSugerido(null);
    } finally {
      setBuscando(false);
    }
  };

  // Al salir del campo URL se autocompleta solo, si la URL (o el código) cambió.
  const alSalirDeUrl = () => {
    const url = form.fuente_url.trim();
    const clave = `${url}|${form.cve_codigo.trim().toUpperCase()}`;
    if (URL_RE.test(url) && clave !== ultimaUrl.current && !buscando) autocompletar();
  };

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
    if (form.fuente_url.trim() && !URL_RE.test(form.fuente_url.trim())) {
      setError("La URL de la fuente debe empezar con http:// o https://");
      return;
    }
    const body = Object.fromEntries(Object.entries({ ...form, cve_codigo: codigo }).filter(([, v]) => String(v).trim() !== ""));
    // Queda guardado en la fuente del CVE qué se sugirió y de dónde (para auditoría).
    if (sugerido && body.fuente_url) {
      body.autocompletado = { url: sugerido.url, titulo: sugerido.titulo, cve_codigo: sugerido.cve_codigo,
        campos: sugerido.campos, origen: sugerido.origen, avisos: sugerido.avisos };
    }
    setSaving(true);
    try {
      const r = await createCve(body);
      onCreated(r.item, r.correlacion);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const inputCls = "w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500";
  const bloqueado = saving || buscando;
  const label = (k, text, required) => (
    <span className="flex items-center gap-2 text-xs font-medium text-slate-500">
      {text}{required ? " *" : ""}
      {origen[k] && (
        <span className="rounded-full bg-violet-100 px-1.5 py-0.5 text-[10px] font-semibold text-violet-700"
          title="Valor sugerido automáticamente; revíselo antes de guardar.">
          {ORIGEN_TEXTO[origen[k]] ?? origen[k]}
        </span>
      )}
    </span>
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
              Registra una vulnerabilidad nueva. El ID se asigna solo (CVE-001, CVE-002…) y el alta queda en el historial del CVE.
            </p>
          </div>
          <button type="button" onClick={onClose} disabled={saving} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar">
            <X size={22} />
          </button>
        </div>

        {error && <p role="alert" className="rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}

        <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-2 rounded-xl border border-violet-200 bg-violet-50/60 p-3 sm:col-span-2">
            <label className="block space-y-1">
              <span className="text-xs font-medium text-slate-600">URL de la fuente (aviso del fabricante o boletín de seguridad)</span>
              <div className="flex gap-2">
                <input value={form.fuente_url} onChange={set("fuente_url")} onBlur={alSalirDeUrl} disabled={bloqueado} type="url"
                  placeholder="https://aws.amazon.com/security/security-bulletins/2026-143-aws/" className={inputCls} />
                <button type="button" onClick={autocompletar} disabled={bloqueado || !form.fuente_url.trim()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-2 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50">
                  <Sparkles size={15} /> {buscando ? "Consultando…" : "Autocompletar"}
                </button>
              </div>
            </label>
            <p className="text-[11px] text-slate-500">
              Llena Producto, Trama de versión afectada, Versión corregida (del aviso o de NVD si hay código CVE) y
              Versiones afectadas (las que tienen los equipos del inventario). Revise los valores antes de guardar.
            </p>
            {sugerido && (
              <div className="space-y-1 text-xs text-slate-600">
                {sugerido.titulo && <p>Página: <span className="font-semibold">{sugerido.titulo}</span></p>}
                {Object.keys(sugerido.campos).length === 0 && <p className="font-semibold text-amber-700">No se pudo sugerir ningún campo.</p>}
                {sugerido.avisos.map((a) => (
                  <p key={a} className="flex items-start gap-1 text-amber-700"><AlertTriangle size={13} className="mt-0.5 shrink-0" />{a}</p>
                ))}
              </div>
            )}
          </div>
          <label className="space-y-1">
            {label("cve_codigo", "Código CVE")}
            <input value={form.cve_codigo} onChange={set("cve_codigo")} onBlur={alSalirDeUrl} disabled={bloqueado} placeholder="CVE-2024-4577" className={inputCls} />
          </label>
          <label className="space-y-1">
            {label("producto_validado", "Producto")}
            <input value={form.producto_validado} onChange={set("producto_validado")} disabled={bloqueado} placeholder="Ej.: PHP" className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("nombre_alerta", "Nombre de la alerta (si no tiene CVE)")}
            <input value={form.nombre_alerta} onChange={set("nombre_alerta")} disabled={bloqueado} className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("servicio_afectado", "Servicio afectado", true)}
            <input value={form.servicio_afectado} onChange={set("servicio_afectado")} disabled={bloqueado} placeholder="Ej.: Aplicaciones y servidores que utilizan PHP" className={inputCls} />
          </label>
          <div className="grid grid-cols-2 gap-3 sm:col-span-2">
            <label className="space-y-1">
              {label("criticidad", "Severidad")}
              <select value={form.criticidad} onChange={set("criticidad")} disabled={bloqueado} className={inputCls}>
                <option value="">—</option>
                {CRITICIDADES.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            </label>
            <label className="space-y-1">
              {label("cvss", "CVSS")}
              <input value={form.cvss} onChange={set("cvss")} disabled={bloqueado} inputMode="decimal" placeholder="9.8" className={inputCls} />
            </label>
          </div>
          <label className="space-y-1">
            {label("estado", "Estado inicial")}
            <select value={form.estado} onChange={set("estado")} disabled={bloqueado} className={inputCls}>
              {ESTADOS_INICIALES.map((e) => <option key={e} value={e}>{ESTADOS_CVE[e].label}</option>)}
            </select>
          </label>
          <label className="space-y-1">
            {label("responsable_tecnico", "Responsable técnico")}
            <input value={form.responsable_tecnico} onChange={set("responsable_tecnico")} disabled={bloqueado} className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("duenio_aplicacion", "Dueño del servicio / aplicación")}
            <input value={form.duenio_aplicacion} onChange={set("duenio_aplicacion")} disabled={bloqueado} className={inputCls} />
          </label>
          {CAMPOS_TEXTO.map(([k, text]) => (
            <label key={k} className="space-y-1 sm:col-span-2">
              {label(k, text)}
              <textarea rows={k === "observacion" ? 4 : 2} value={form[k]} onChange={set(k)} disabled={bloqueado} className={inputCls} />
            </label>
          ))}
          <div className="flex justify-end gap-2 sm:col-span-2">
            <button type="button" onClick={onClose} disabled={saving} className="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-700">
              Cancelar
            </button>
            <button type="submit" disabled={bloqueado}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              <Plus size={16} /> {saving ? "Guardando…" : "Crear CVE"}
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}
