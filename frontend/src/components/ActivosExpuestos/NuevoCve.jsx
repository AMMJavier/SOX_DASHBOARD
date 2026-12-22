import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Plus, Search, X } from "lucide-react";

import { consultarCveGcve, createCve } from "../../services/activosExpuestos/activosExpuestosApi";
import { ESTADOS_CVE } from "./cveEstados";

const CRITICIDADES = ["Crítica", "Alta", "Media", "Baja"];
// Un CVE nuevo empieza sin mitigar; para marcarlo mitigado se usa «Cambiar estado» con evidencia.
const ESTADOS_INICIALES = ["PENDIENTE", "EN_VALIDACION"];

const CAMPOS_TEXTO = [
  ["impacto", "Impacto (una consecuencia por línea)"],
  ["trama_version_afectada", "Versiones afectadas (una por línea)"],
  ["versiones_afectadas", "Versiones en nuestros equipos"],
  ["version_corregida", "Versión corregida (una por línea)"],
  ["accion_preventiva", "Acción preventiva"],
  ["remediacion_definitiva", "Remediación definitiva"],
  ["observacion", "Observación"],
];

const VACIO = {
  cve_codigo: "", nombre_alerta: "", servicio_afectado: "", producto_validado: "",
  criticidad: "", cvss: "", estado: "", responsable_tecnico: "", duenio_aplicacion: "",
  ...Object.fromEntries(CAMPOS_TEXTO.map(([k]) => [k, ""])),
};

const ORIGEN_TEXTO = { GCVE: "de GCVE", inventario: "del inventario" };
const CVE_RE = /^CVE-\d{4}-\d{4,}$/;
// Todos los CVEs se consultan en Vulnerability-Lookup; la fuente del CVE es siempre su página ahí.
const GCVE_URL = "https://db.gcve.eu/vuln/";

/** Alta manual de un CVE (a medida que salen), sin pasar por el Excel. El ID es automático.
 *  Si el número ya está registrado, el backend actualiza ese registro en vez de crear otro. */
export default function NuevoCve({ onClose, onCreated }) {
  const [form, setForm] = useState(VACIO);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [buscando, setBuscando] = useState(false);
  const [sugerido, setSugerido] = useState(null); // respuesta de /cves/gcve/{codigo}
  const [origen, setOrigen] = useState({}); // campo -> "GCVE" | "inventario"
  const ultimoCodigo = useRef("");
  const enCurso = useRef(""); // evita doble consulta: salir del campo + clic en «Buscar en GCVE»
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

  // Código CVE -> db.gcve.eu (Vulnerability-Lookup). Llena los campos vacíos o que ya se habían
  // llenado solos con otro código; lo escrito a mano no se pisa.
  const buscarGcve = async () => {
    const codigo = form.cve_codigo.trim().toUpperCase();
    if (!CVE_RE.test(codigo)) {
      setError("El código debe tener el formato CVE-AAAA-NNNN (ej.: CVE-2026-123633).");
      return;
    }
    if (enCurso.current === codigo) return;
    enCurso.current = codigo;
    setError("");
    setBuscando(true);
    ultimoCodigo.current = codigo;
    try {
      const r = await consultarCveGcve(codigo);
      const actual = formRef.current;
      const valores = {};
      const nuevos = {};
      // Lo que se llenó solo con un código anterior y este CVE no trae, se vacía.
      Object.keys(origen).forEach((k) => { if (!(k in r.campos)) valores[k] = ""; });
      Object.entries(r.campos).forEach(([k, v]) => {
        if (v == null || v === "" || !(k in actual)) return;
        if (!String(actual[k]).trim() || origen[k] || k === "cve_codigo") {
          valores[k] = String(v);
          nuevos[k] = r.origen[k];
        }
      });
      setForm((f) => ({ ...f, ...valores }));
      setOrigen(nuevos);
      setSugerido(r);
    } catch (err) {
      setError(err.message);
      setSugerido(null);
    } finally {
      enCurso.current = "";
      setBuscando(false);
    }
  };

  const alSalirDeCodigo = () => {
    const codigo = form.cve_codigo.trim().toUpperCase();
    if (CVE_RE.test(codigo) && codigo !== ultimoCodigo.current && !buscando) buscarGcve();
  };

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    const codigo = form.cve_codigo.trim().toUpperCase();
    if (codigo && !CVE_RE.test(codigo)) {
      setError("El código debe tener el formato CVE-AAAA-NNNN (ej.: CVE-2026-123633).");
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
    // La fuente es la página del CVE en GCVE; si se consultó, queda guardado qué se trajo (auditoría).
    if (codigo) {
      body.fuente_url = GCVE_URL + codigo;
      if (sugerido?.cve_codigo === codigo) {
        body.autocompletado = { fuente: "gcve", url: sugerido.url, titulo: sugerido.titulo, cve_codigo: codigo,
          descripcion: sugerido.descripcion, publicado: sugerido.publicado,
          campos: sugerido.campos, origen: sugerido.origen, avisos: sugerido.avisos };
      }
    }
    setSaving(true);
    try {
      const r = await createCve(body);
      onCreated(r.item, r.correlacion, r);
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const inputCls = "w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500";
  const bloqueado = saving || buscando;
  // ID del registro que ya tiene este número de CVE (lo informa la búsqueda en GCVE).
  const existente = sugerido && sugerido.cve_codigo === form.cve_codigo.trim().toUpperCase() ? sugerido.ya_existe?.[0] : null;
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
              {label("cve_codigo", "Código CVE")}
              <div className="flex gap-2">
                <input value={form.cve_codigo} onChange={set("cve_codigo")} onBlur={alSalirDeCodigo}
                  onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); buscarGcve(); } }}
                  disabled={bloqueado} placeholder="CVE-2026-123633" className={inputCls} />
                <button type="button" onClick={buscarGcve} disabled={bloqueado || !form.cve_codigo.trim()}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-violet-600 px-3 py-2 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50">
                  <Search size={15} /> {buscando ? "Buscando…" : "Buscar en GCVE"}
                </button>
              </div>
            </label>
            <p className="text-[11px] text-slate-500">
              Se busca en <a href={GCVE_URL} target="_blank" rel="noreferrer" className="font-semibold text-violet-700 underline">db.gcve.eu/vuln</a> y
              se llenan solos nombre, producto, servicio, severidad, CVSS, impacto, versiones afectadas y versión corregida;
              las versiones en nuestros equipos salen del inventario. Revise los valores antes de guardar.
            </p>
            {sugerido && (
              <div className="space-y-1 text-xs text-slate-600">
                <p>
                  <a href={sugerido.url} target="_blank" rel="noreferrer" className="font-semibold text-violet-700 underline">{sugerido.cve_codigo}</a>
                  {sugerido.titulo && <>: <span className="font-semibold">{sugerido.titulo}</span></>}
                  {sugerido.publicado && <span className="text-slate-400"> · publicado {sugerido.publicado.slice(0, 10)}</span>}
                </p>
                {sugerido.descripcion && <p className="line-clamp-3 text-slate-500" title={sugerido.descripcion}>{sugerido.descripcion}</p>}
                {sugerido.avisos.map((a) => (
                  <p key={a} className="flex items-start gap-1 text-amber-700"><AlertTriangle size={13} className="mt-0.5 shrink-0" />{a}</p>
                ))}
              </div>
            )}
          </div>
          {existente && (
            <p role="status" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900 sm:col-span-2">
              Este CVE ya está registrado como <b>{existente}</b>. Al guardar se actualiza ese registro con lo que escriba aquí;
              no se crea otro, y lo que deje vacío se conserva.
            </p>
          )}
          <label className="space-y-1 sm:col-span-2">
            {label("producto_validado", "Producto")}
            <input value={form.producto_validado} onChange={set("producto_validado")} disabled={bloqueado} placeholder="Ej.: PHP" className={inputCls} />
          </label>
          <label className="space-y-1 sm:col-span-2">
            {label("nombre_alerta", "Nombre de la alerta")}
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
            {label("estado", existente ? "Estado" : "Estado inicial")}
            <select value={form.estado} onChange={set("estado")} disabled={bloqueado} className={inputCls}>
              <option value="">{existente ? "Mantener el estado actual" : ESTADOS_CVE.PENDIENTE.label}</option>
              {ESTADOS_INICIALES.filter((e) => existente || e !== "PENDIENTE").map((e) => <option key={e} value={e}>{ESTADOS_CVE[e].label}</option>)}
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
              <textarea rows={k === "observacion" ? 4 : Math.min(8, Math.max(2, String(form[k]).split("\n").length))} value={form[k]} onChange={set(k)} disabled={bloqueado} className={inputCls} />
            </label>
          ))}
          <div className="flex justify-end gap-2 sm:col-span-2">
            <button type="button" onClick={onClose} disabled={saving} className="rounded-lg border border-slate-300 px-4 py-2 text-sm text-slate-700">
              Cancelar
            </button>
            <button type="submit" disabled={bloqueado}
              className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
              <Plus size={16} /> {saving ? "Guardando…" : existente ? `Actualizar ${existente}` : "Crear CVE"}
            </button>
          </div>
        </form>
      </aside>
    </div>
  );
}
