import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Pencil, Plus, Save, Trash2, X } from "lucide-react";

import { createFila, deleteFila, updateFila } from "../../services/activosExpuestos/activosExpuestosApi";
import { textoCorrelacion } from "./correlacionTexto";

// Campos de public.aplicaciones_expuestas_activos, en el orden del Excel.
export const FIELDS = [
  ["equipo", "Equipo"],
  ["dominio", "Dominio"],
  ["ip_waf", "IP WAF"],
  ["ip_publica", "IP pública"],
  ["ip_principal", "IP principal"],
  ["aplicacion", "Aplicación"],
  ["version", "Versión"],
  ["fabricante", "Fabricante"],
  ["tipo", "Tipo"],
  ["ruta", "Ruta"],
  ["comentario", "Comentario"],
];
const LONG_FIELDS = new Set(["dominio", "ruta", "comentario"]);
const WIDE_FIELDS = new Set(["equipo", "aplicacion", "dominio", "ruta", "comentario"]);

const show = (value) => (value === null || value === undefined || String(value).trim() === "" ? "—" : String(value));
const emptyDraft = (base = {}) => Object.fromEntries(FIELDS.map(([key]) => [key, base[key] ?? ""]));

/**
 * Panel lateral para ver, editar o eliminar una fila; con fila=null y creating=true sirve de alta rápida.
 * plantilla: valores iniciales del alta (p. ej. los datos de red del equipo filtrado).
 */
export default function FilaDrawer({ fila, creating = false, plantilla, onClose, onSaved, onDeleted }) {
  const [editing, setEditing] = useState(creating);
  const [draft, setDraft] = useState(() => emptyDraft(creating ? plantilla : fila));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const busy = saving || deleting;

  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape" || busy) return;
      if (confirmDelete) setConfirmDelete(false);
      else onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, confirmDelete, onClose]);

  const startEdit = () => {
    setDraft(emptyDraft(fila));
    setEditing(true);
    setError("");
    setNotice("");
  };

  const save = async () => {
    if (busy) return;
    if (!String(draft.equipo ?? "").trim()) {
      setError("El campo Equipo es obligatorio.");
      return;
    }
    setSaving(true);
    setError("");
    try {
      if (creating) {
        const values = Object.fromEntries(
          Object.entries(draft).map(([k, v]) => [k, String(v ?? "").trim()]).filter(([, v]) => v),
        );
        const { item, correlacion } = await createFila(values);
        onSaved(item, `Registro agregado. Queda en el historial de cambios. ${textoCorrelacion(correlacion)}`.trim());
        return;
      }
      const changes = {};
      FIELDS.forEach(([key]) => {
        const next = String(draft[key] ?? "").trim();
        if (next !== String(fila[key] ?? "").trim()) changes[key] = next;
      });
      if (!Object.keys(changes).length) {
        setEditing(false);
        setNotice("No se detectaron cambios.");
        return;
      }
      const result = await updateFila(fila.id, changes);
      setEditing(false);
      setNotice(`Cambios guardados. Quedan en el historial de cambios. ${textoCorrelacion(result.correlacion)}`.trim());
      onSaved(result.item);
    } catch (err) {
      setError(err.message || "No se pudo guardar.");
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (busy) return;
    setDeleting(true);
    setError("");
    try {
      const r = await deleteFila(fila.id);
      onDeleted(fila, r?.correlacion);
    } catch (err) {
      setError(err.message || "No se pudo eliminar.");
      setConfirmDelete(false);
    } finally {
      setDeleting(false);
    }
  };

  const title = creating ? "Nuevo registro" : show(fila.equipo);

  return (
    <>
      <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40" onClick={() => !busy && onClose()}>
        <aside
          role="dialog"
          aria-modal="true"
          aria-label={title}
          onClick={(e) => e.stopPropagation()}
          className="h-full w-full max-w-xl overflow-y-auto bg-white p-6 shadow-2xl"
        >
          <div className="mb-6 flex items-start justify-between gap-4">
            <div className="min-w-0">
              <p className="text-xs font-semibold text-rose-600">
                {creating ? "ALTA RÁPIDA" : "DETALLE DEL ACTIVO EXPUESTO"}
              </p>
              <h2 className="mt-1 break-words text-xl font-bold text-slate-900">{title}</h2>
              {!creating && <p className="mt-1 text-sm text-slate-500">{show(fila.aplicacion)} · {show(fila.version)}</p>}
            </div>
            <button type="button" onClick={onClose} disabled={busy} className="rounded-lg p-2 hover:bg-slate-100" aria-label="Cerrar">
              <X size={22} />
            </button>
          </div>

          <div className="mb-5 flex flex-wrap items-center gap-2">
            {!editing && (
              <>
                <button type="button" onClick={startEdit}
                  className="inline-flex items-center gap-2 rounded-xl bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700">
                  <Pencil size={16} /> Editar
                </button>
                <button type="button" onClick={() => { setError(""); setConfirmDelete(true); }}
                  className="inline-flex items-center gap-2 rounded-xl border border-red-300 px-4 py-2 text-sm font-semibold text-red-700 hover:bg-red-50">
                  <Trash2 size={16} /> Eliminar
                </button>
              </>
            )}
            {editing && (
              <>
                <button type="button" onClick={save} disabled={busy}
                  className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
                  {creating ? <Plus size={16} /> : <Save size={16} />}
                  {saving ? "Guardando…" : creating ? "Agregar registro" : "Guardar cambios"}
                </button>
                <button type="button" disabled={busy}
                  onClick={() => (creating ? onClose() : (setEditing(false), setError("")))}
                  className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                  Cancelar
                </button>
              </>
            )}
          </div>

          {editing && (
            <p className="mb-3 text-xs text-slate-500">
              Equipo es obligatorio. Un campo vacío queda sin valor. Cada cambio se guarda en el historial con tu usuario.
            </p>
          )}
          {error && <p role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          {notice && !editing && (
            <p role="status" className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
              <CheckCircle2 size={16} /> {notice}
            </p>
          )}

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {FIELDS.map(([key, label]) => (
              <div key={key} className={`rounded-xl border border-slate-200 bg-slate-50 p-3 ${WIDE_FIELDS.has(key) ? "sm:col-span-2" : ""}`}>
                <label htmlFor={editing ? `ae-${key}` : undefined} className="text-xs font-medium text-slate-500">
                  {label}{key === "equipo" && editing ? " *" : ""}
                </label>
                {editing ? (
                  LONG_FIELDS.has(key) ? (
                    <textarea id={`ae-${key}`} rows={3} disabled={busy} value={draft[key]}
                      onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
                      className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500" />
                  ) : (
                    <input id={`ae-${key}`} disabled={busy} value={draft[key]} autoFocus={creating && key === "equipo"}
                      onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
                      className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-rose-500" />
                  )
                ) : (
                  <p className="mt-1 whitespace-pre-line break-words text-sm font-semibold text-slate-800">{show(fila[key])}</p>
                )}
              </div>
            ))}
          </div>
        </aside>
      </div>

      {confirmDelete && fila && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/50 p-4"
          role="dialog" aria-modal="true" aria-labelledby="ae-delete-title">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-red-50 text-red-600">
              <AlertTriangle size={22} />
            </div>
            <h3 id="ae-delete-title" className="mt-4 text-lg font-bold text-slate-900">¿Eliminar este registro?</h3>
            <p className="mt-1 text-sm text-slate-600">
              Se quitará de la tabla. El historial guarda una copia completa con tu usuario.
            </p>
            <dl className="mt-4 grid grid-cols-[auto,1fr] gap-x-3 gap-y-1 rounded-xl bg-slate-50 p-3 text-sm">
              <dt className="text-slate-500">Equipo</dt><dd className="break-words font-semibold text-slate-800">{show(fila.equipo)}</dd>
              <dt className="text-slate-500">Aplicación</dt><dd className="break-words font-semibold text-slate-800">{show(fila.aplicacion)}</dd>
              <dt className="text-slate-500">Versión</dt><dd className="break-words font-semibold text-slate-800">{show(fila.version)}</dd>
              <dt className="text-slate-500">IP principal</dt><dd className="break-words font-semibold text-slate-800">{show(fila.ip_principal)}</dd>
            </dl>
            <div className="mt-6 flex justify-end gap-2">
              <button type="button" autoFocus disabled={deleting} onClick={() => setConfirmDelete(false)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                Cancelar
              </button>
              <button type="button" disabled={deleting} onClick={remove}
                className="inline-flex items-center gap-2 rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-50">
                <Trash2 size={16} /> {deleting ? "Eliminando…" : "Sí, eliminar"}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
