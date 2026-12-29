import { useEffect, useState } from "react";
import {
  Search,
  RefreshCw,
  Boxes,
  Database,
  Filter,
  ChevronLeft,
  ChevronRight,
  X,
  AlertTriangle,
  HardDrive,
  Pencil,
  Save,
  CheckCircle2,
  Layers,
  Cloud,
  Trash2,
  FileSpreadsheet,
  FileText,
} from "lucide-react";

import { deleteInventoryDevice, getAllInventory, getInventory, getInventoryOptions, getInventoryFieldValues, updateInventoryDevice } from "../../services/assets/catalog";
import { exportInventoryExcel, exportInventoryPdf } from "../../utils/assets/exportInventory";
import { todayEcuador } from "../../utils/dateTime";
import { readStoredUser } from "../../services/authSession";
import ScrollX from "../../components/common/ScrollX";

const FIELDS = [
  ["id", "ID"],
  ["especialidad", "Especialidad"],
  ["plataforma", "Plataforma"],
  ["tipo", "Tipo"],
  ["fabricante", "Fabricante"],
  ["modelo", "Modelo"],
  // En la base la columna sigue llamándose "dispositivo"; en pantalla se muestra como Hostname.
  ["dispositivo", "Hostname"],
  ["estado", "Estado"],
  ["soporte_fabricante", "Soporte Fabricante"],
  ["soporte_extendido", "Soporte Extendido"],
  ["fecha_soporte_extendido", "Fecha Soporte Extendido"],
  ["criticidad", "Criticidad"],
  ["infraestructura", "Infraestructura"],
  ["ip", "IP"],
  ["mask", "Máscara"],
  // gateway: por ahora no se muestra ni se edita (se sigue guardando desde CSV).
  ["mac", "MAC"],
  ["localidad", "Localidad"],
  ["piso", "Piso"],
  ["lado", "Lado"],
  ["ciudad", "Ciudad"],
  ["region", "Región"],
  ["so", "Sistema operativo"],
  ["version", "Versión"],
  ["firmware", "Firmware"],
  ["serial", "Serial"],
  ["licencia", "Licencia"],
  ["fecha_vencimiento_licencia", "Fecha Vencimiento Licencia"],
  // Calculado por el backend con la fecha de vencimiento: no se edita.
  ["estado_licencia", "Estado Licencia"],
  ["vence_blade", "Vence Blade"],
  ["num_blades", "# Blade"],
  ["cpu", "CPU (%)"],
  ["eos", "EOS"],
  ["comentario", "Comentario"],
];

const READ_ONLY_FIELDS = ["id", "estado_licencia"];
const DATE_FIELDS = ["eos", "fecha_soporte_extendido", "fecha_vencimiento_licencia", "vence_blade"];
const NUMBER_FIELDS = { num_blades: 999, cpu: 100 }; // valor máximo
// Se pueden dejar vacíos al editar (CAMPOS_VACIABLES en el backend).
const CLEARABLE_FIELDS = ["comentario", "fecha_vencimiento_licencia", "vence_blade", "num_blades", "cpu"];
const PAGE_SIZE = 20;
// Desglose bajo cada tarjeta del resumen: [clave del backend, etiqueta, color].
// Columna izquierda (estado) y columna derecha (EOS): cada columna suma el total de la tarjeta.
const SUMMARY_DETAIL = [
  ["activos", "Activos", "bg-green-500"],
  ["inactivos", "Inactivos", "bg-slate-400"],
  ["obsoletos", "Obsoletos", "bg-amber-400"],
  ["retirados", "Retirados", "bg-purple-400"],
  ["eos_vigentes", "EOS vigentes", "bg-blue-500"],
  ["eos_vencidos", "EOS vencidos", "bg-red-500"],
  ["eos_sin_definir", "EOS sin definir", "bg-slate-300"],
];
// Fecha provisional de "EOS sin definir" (EOS_SIN_DEFINIR en el backend).
const EOS_SIN_DEFINIR = "2099-12-31";
const PICK_GROUPS = { total: "Inventario total", fisico: "Hardware Físico", virtual: "Hardware Virtual", suscripciones: "Suscripciones" };
// Nombre legible de cada filtro para el encabezado de las exportaciones.
const FILTER_LABELS = {
  q: "Búsqueda", eos_fecha: "Fecha EOS", plataforma: "Plataforma", tipo: "Tipo",
  ciudad: "Ciudad", localidad: "Localidad", modelo: "Modelo", eos: "Estado EOS",
};
const EOS_LABELS = { vencido: "EOS vencidos", generico: "EOS genéricos", vigente: "EOS vigentes" };
// Buscar por campo: cualquier columna de la tabla. campo_modo: contiene (texto), igual (lista) o vacio (sin dato).
const FIELD_LABELS = Object.fromEntries(FIELDS);
const SIN_DATO = "__vacio__"; // valor interno de la opción (Vacío) de las listas
const fieldFilterParams = ({ campo, valor, campo_modo }) => {
  if (!campo) return { campo: "", valor: "", campo_modo: "" };
  if (valor === SIN_DATO) return { campo, valor: "", campo_modo: "vacio" };
  return { campo, valor: valor.trim(), campo_modo };
};
const EMPTY_FILTERS = { q: "", eos_fecha: "", campo: "", valor: "", campo_modo: "contiene", plataforma: "", tipo: "", ciudad: "", localidad: "", modelo: "", eos: "" };

// El guion es una representación visual de vacío, no un cambio auditable.
const isBlankMarker = (value) =>
  value === null || value === undefined ||
  ["", "-", "–", "—"].includes(String(value).trim());

const display = (value) => isBlankMarker(value) ? "—" : String(value);

export default function Inventory() {
  const [records, setRecords] = useState([]);
  const [filters, setFilters] = useState({ ...EMPTY_FILTERS });
  const [applied, setApplied] = useState({ ...EMPTY_FILTERS });
  const [options, setOptions] = useState({ plataforma: [], tipo: [], ciudad: [], localidad: [], modelo: [] });
  // Cómo se busca el campo elegido en "Buscar por campo" y sus valores si es una lista.
  const [fieldInfo, setFieldInfo] = useState({ campo: "", clase: "", valores: [] });
  const [fieldError, setFieldError] = useState("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [pages, setPages] = useState(1);
  const [summary, setSummary] = useState(null);
  // Tarjeta o etiqueta del resumen clicada: { grupo, detalle } filtra la tabla (no las tarjetas).
  const [pick, setPick] = useState(null);
  const [selected, setSelected] = useState(null);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [editError, setEditError] = useState("");
  const [editSuccess, setEditSuccess] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState("");
  const [deleteNotice, setDeleteNotice] = useState("");
  // Editar y eliminar: Assets Admin y administrador general.
  const canEdit = ["administrador", "assets_admin"].includes(readStoredUser()?.rol);
  const canDelete = canEdit;
  // Exportar Excel/PDF: administradores (general y de Assets) y assets_viewer, que ya consulta estos mismos datos.
  const canExport = ["administrador", "assets_admin", "assets_viewer"].includes(readStoredUser()?.rol);
  const [exporting, setExporting] = useState("");
  const [exportProgress, setExportProgress] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);

  // Filtros en cascada: Plataforma -> Tipo -> Ciudad -> Localidad -> Modelo. Cada lista se recarga
  // con lo ya elegido arriba; sin plataforma se muestran todos los valores.
  useEffect(() => {
    let active = true;
    async function loadOptions() {
      try {
        const data = await getInventoryOptions({
          plataforma: filters.plataforma, tipo: filters.tipo, ciudad: filters.ciudad, localidad: filters.localidad,
        });
        if (!active) return;
        const next = {
          plataforma: data.plataforma ?? [], tipo: data.tipo ?? [], ciudad: data.ciudad ?? [], localidad: data.localidad ?? [], modelo: data.modelo ?? [],
        };
        setOptions(next);
        // Si un valor elegido ya no existe con el nuevo filtro, se limpia.
        setFilters((current) => {
          const cleaned = { ...current };
          ["tipo", "ciudad", "localidad", "modelo"].forEach((key) => {
            if (cleaned[key] && !next[key].some((value) => value.toUpperCase() === cleaned[key].toUpperCase())) cleaned[key] = "";
          });
          return ["tipo", "ciudad", "localidad", "modelo"].some((key) => cleaned[key] !== current[key]) ? cleaned : current;
        });
      } catch (err) {
        if (active) setError(err.message || "No se pudieron cargar las opciones de filtros.");
      }
    }
    loadOptions();
    return () => { active = false; };
  }, [filters.plataforma, filters.tipo, filters.ciudad, filters.localidad, refresh]);

  // Valores del campo elegido. Si fallan, se puede buscar escribiendo.
  useEffect(() => {
    const campo = filters.campo;
    if (!campo) return undefined;
    let active = true;
    getInventoryFieldValues(campo)
      .then((data) => ({ campo, clase: data.clase, valores: data.valores ?? [] }))
      .catch(() => ({ campo, clase: "texto", valores: [] }))
      .then((info) => {
        if (!active) return;
        setFieldInfo(info);
        setFilters((current) => current.campo === campo
          ? { ...current, campo_modo: info.clase === "lista" ? "igual" : "contiene" } : current);
      });
    return () => { active = false; };
  }, [filters.campo, refresh]);

  useEffect(() => {
    let active = true;
    async function load() {
      setLoading(true);
      setError("");
      try {
        const data = await getInventory({
          q: applied.q.trim(),
          eos_fecha: applied.eos_fecha.trim(),
          ...fieldFilterParams(applied),
          plataforma: applied.plataforma,
          tipo: applied.tipo,
          ciudad: applied.ciudad,
          localidad: applied.localidad,
          modelo: applied.modelo,
          eos: applied.eos,
          grupo: pick?.grupo,
          detalle: pick?.detalle,
          page,
          page_size: PAGE_SIZE,
        });
        if (!active) return;
        const list = Array.isArray(data) ? data : data.items ?? [];
        if (!Array.isArray(list)) throw new Error("Formato de inventario no reconocido.");
        const count = Array.isArray(data) ? data.length : Number(data.pagination?.total ?? 0);
        setRecords(list);
        setTotal(count);
        setSummary(data.resumen ?? null);
        setPages(Math.max(1, Number(data.pagination?.total_pages ?? Math.ceil(count / PAGE_SIZE))));
      } catch (err) {
        if (active) {
          setError(err.message || "No fue posible cargar el inventario.");
          setRecords([]);
          setTotal(0);
          setSummary(null);
          setPages(1);
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    load();
    return () => { active = false; };
  }, [applied, pick, page, refresh]);

  // Descarga lo que muestra la tabla (filtros aplicados y tarjeta clicada), no solo la página actual.
  async function downloadInventory(format) {
    if (exporting) return;
    setExporting(format);
    setExportProgress("Consultando el inventario...");
    setError("");
    try {
      const params = {
        ...Object.fromEntries(Object.entries(applied).map(([key, value]) => [key, String(value ?? "").trim()])),
        ...fieldFilterParams(applied),
        grupo: pick?.grupo,
        detalle: pick?.detalle,
      };
      const items = await getAllInventory(params, (downloaded, count) => {
        setExportProgress(`Descargando activos: ${downloaded} de ${count}`);
      });
      if (!items.length) {
        setError("No hay activos que coincidan con los filtros seleccionados.");
        return;
      }
      const filtersText = [
        ...Object.entries(FILTER_LABELS)
          .filter(([key]) => params[key])
          .map(([key, label]) => `${label}: ${key === "eos" ? EOS_LABELS[params.eos] || params.eos : params[key]}`),
        ...(params.campo ? [`${FIELD_LABELS[params.campo]}: ${params.campo_modo === "vacio" ? "(Vacío)" : params.valor}`] : []),
        ...(pick?.grupo ? [`Tarjeta: ${PICK_GROUPS[pick.grupo]}`] : []),
        ...(pick?.detalle ? [`Detalle: ${SUMMARY_DETAIL.find(([key]) => key === pick.detalle)?.[1] ?? pick.detalle}`] : []),
      ].join(" | ");
      const name = `Assets_Inventario_${todayEcuador()}`;
      if (format === "excel") await exportInventoryExcel(items, `${name}.xlsx`, filtersText);
      else exportInventoryPdf(items, `${name}.pdf`, filtersText);
    } catch (err) {
      setError(err.message || "No fue posible exportar el inventario.");
    } finally {
      setExporting("");
      setExportProgress("");
    }
  }

  const types = options.tipo;
  const cities = options.ciudad;
  const localities = options.localidad;

  const updateFilter = (key, value) => setFilters((current) => ({ ...current, [key]: value }));
  const submitSearch = (event) => {
    event.preventDefault();
    if (filters.campo && !filters.valor.trim()) {
      setFieldError(`Indica un valor para ${FIELD_LABELS[filters.campo]}.`);
      return;
    }
    setFieldError("");
    setPage(1);
    setApplied({ ...filters });
  };
  const changeField = (campo) => {
    setFieldError("");
    setFilters((current) => ({ ...current, campo, valor: "", campo_modo: "contiene" }));
  };
  const changeFieldValue = (valor) => {
    setFieldError("");
    updateFilter("valor", valor);
  };
  // Mientras llegan los datos del campo nuevo no se usan los del anterior.
  const fieldClass = filters.campo && fieldInfo.campo === filters.campo ? fieldInfo.clase : "";
  const openDevice = (item) => {
    setSelected(item);
    setEditing(false);
    setDraft(null);
    setEditError("");
    setEditSuccess("");
  };

  const closeDevice = () => {
    if (saving || deleting) return;
    setConfirmDelete(false);
    setSelected(null);
    setDraft(null);
    setEditing(false);
  };

  const startEdit = () => {
    setDraft({
      ...selected,
      eos: selected.eos ? String(selected.eos).slice(0, 10) : "",
      soporte_extendido: selected.soporte_extendido === "SI" ? "SI" : "NO",
      fecha_soporte_extendido: selected.fecha_soporte_extendido
        ? String(selected.fecha_soporte_extendido).slice(0, 10) : "",
      fecha_vencimiento_licencia: String(selected.fecha_vencimiento_licencia ?? "").slice(0, 10),
      vence_blade: String(selected.vence_blade ?? "").slice(0, 10),
    });
    setEditing(true);
    setEditError("");
    setEditSuccess("");
  };

  const saveDevice = async () => {
    if (!selected || !canEdit || saving) return;
    // Soporte Extendido SI exige la fecha (p. ej. al pasar de NO a SI).
    if (draft?.soporte_extendido === "SI" && isBlankMarker(draft?.fecha_soporte_extendido)) {
      setEditError("Con Soporte Extendido SI debes ingresar la Fecha Soporte Extendido.");
      return;
    }
    const changes = {};
    for (const [key] of FIELDS) {
      if (READ_ONLY_FIELDS.includes(key)) continue;
      const next = String(draft?.[key] ?? "").trim();
      const previous = DATE_FIELDS.includes(key)
        ? String(selected[key] ?? "").slice(0, 10)
        : String(selected[key] ?? "").trim();
      // EOS vacío = "EOS sin definir" (2099-12-31): así se deshace una fecha puesta por error.
      if (key === "eos" && isBlankMarker(next)) {
        if (previous && previous !== EOS_SIN_DEFINIR) changes.eos = EOS_SIN_DEFINIR;
        continue;
      }
      // Estos campos sí se pueden borrar: vacío o "-" los deja sin valor.
      if (CLEARABLE_FIELDS.includes(key) && isBlankMarker(next)) {
        if (!isBlankMarker(previous)) changes[key] = "";
        continue;
      }
      // Con Soporte Extendido NO la fecha no se envía: el backend la deja vacía.
      if (key === "fecha_soporte_extendido" && draft?.soporte_extendido !== "SI") continue;
      // Los demás campos vacíos o "-" no reemplazan valores existentes.
      if (isBlankMarker(next)) continue;
      if (next !== previous) changes[key] = next;
    }
    if (!Object.keys(changes).length) {
      setEditing(false);
      setEditSuccess("No se detectaron cambios.");
      return;
    }
    setSaving(true);
    setEditError("");
    try {
      const result = await updateInventoryDevice(selected.id, changes);
      const updated = result.item;
      if (!updated) throw new Error("La API no devolvió el activo actualizado.");
      setSelected(updated);
      setRecords((current) => current.map((item) => item.id === updated.id ? updated : item));
      setEditing(false);
      setEditSuccess(result.actualizado ? "Cambios guardados correctamente." : "No hubo diferencias para guardar.");
      setRefresh((value) => value + 1);
    } catch (err) {
      setEditError(err.message || "No se pudo actualizar el activo.");
    } finally {
      setSaving(false);
    }
  };

  // Eliminar: solo después de confirmar en la ventana emergente.
  const deleteDevice = async () => {
    if (!selected || !canDelete || deleting) return;
    setDeleting(true);
    setDeleteError("");
    try {
      await deleteInventoryDevice(selected.id);
      setDeleteNotice(`Activo ${display(selected.dispositivo)} (ID ${selected.id}) eliminado. Queda registrado en el historial.`);
      setConfirmDelete(false);
      setSelected(null);
      setEditing(false);
      setDraft(null);
      setRecords((current) => current.filter((item) => item.id !== selected.id));
      setRefresh((value) => value + 1);
    } catch (err) {
      setDeleteError(err.message || "No se pudo eliminar el activo.");
    } finally {
      setDeleting(false);
    }
  };

  // Un clic marca la tarjeta/etiqueta; otro clic en la misma la quita.
  const togglePick = (grupo, detalle = "") => {
    setPick((current) => current?.grupo === grupo && (current?.detalle ?? "") === detalle ? null : { grupo, detalle });
    setPage(1);
  };
  const isPicked = (grupo, detalle = "") => pick?.grupo === grupo && (pick?.detalle ?? "") === detalle;

  const clearFilters = () => {
    setPick(null);
    setFieldError("");
    setFilters({ ...EMPTY_FILTERS });
    setApplied({ ...EMPTY_FILTERS });
    setPage(1);
  };

  return (
    <div className="space-y-6 pb-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-violet-600">
            Assets Management
          </p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">
            Inventario tecnológico
          </h1>
          <p className="mt-2 text-sm text-slate-500">
            Consulta de dispositivos registrados en PostgreSQL.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
        {canExport && (
          <>
            <button type="button" onClick={() => downloadInventory("excel")} disabled={!!exporting}
              className="inline-flex items-center gap-2 rounded-xl border border-emerald-300 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800 hover:bg-emerald-100 disabled:opacity-50">
              <FileSpreadsheet size={17} /> {exporting === "excel" ? "Preparando Excel..." : "Exportar Excel"}
            </button>
            <button type="button" onClick={() => downloadInventory("pdf")} disabled={!!exporting}
              className="inline-flex items-center gap-2 rounded-xl border border-rose-300 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700 hover:bg-rose-100 disabled:opacity-50">
              <FileText size={17} /> {exporting === "pdf" ? "Preparando PDF..." : "Exportar PDF"}
            </button>
          </>
        )}
        <button
          type="button"
          onClick={() => setRefresh((value) => value + 1)}
          disabled={loading}
          className="flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-3 text-sm font-semibold text-white hover:bg-violet-700 disabled:opacity-50"
        >
          <RefreshCw
            size={17}
            className={loading ? "animate-spin" : ""}
          />
          Actualizar
        </button>
        </div>
      </div>

      {exportProgress && (
        <p role="status" className="rounded-xl bg-violet-50 p-3 text-sm text-violet-800">{exportProgress}</p>
      )}

      {/* Inventario total y su desglose por tipo: Fisica, Virtual, Cloud (siguen los filtros aplicados). */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[
          { label: "Inventario total", value: summary?.total ?? total, key: "total", icon: Database, color: "bg-blue-600" },
          { label: "Hardware Físico", value: summary?.fisico, key: "fisico", icon: HardDrive, color: "bg-emerald-600" },
          { label: "Hardware Virtual", value: summary?.virtual, key: "virtual", icon: Layers, color: "bg-violet-600" },
          { label: "Suscripciones", value: summary?.suscripciones, key: "suscripciones", icon: Cloud, color: "bg-sky-500" },
        ].map(({ label, value, key, icon: Icon, color }) => (
          <div key={label} className={`rounded-2xl border bg-white p-5 shadow-sm ${pick?.grupo === key ? "border-violet-300" : "border-slate-200"}`}>
            {/* Clic en la cabecera: todos los equipos de la tarjeta. */}
            <button type="button" onClick={() => togglePick(key)} title={`Ver ${label.toLowerCase()} en la tabla`}
              className={`-m-2 block w-[calc(100%+1rem)] rounded-xl p-2 text-left transition hover:bg-slate-50 ${isPicked(key) ? "bg-violet-50 ring-2 ring-violet-400" : ""}`}>
              <div className={`mb-3 flex h-12 w-12 items-center justify-center rounded-full ${color} text-white`}>
                <Icon size={24} />
              </div>
              <p className="text-sm font-medium text-slate-600">{label}</p>
              <p className="mt-1 text-3xl font-bold text-slate-900">
                {value == null ? "—" : Number(value).toLocaleString("es-EC")}
              </p>
            </button>
            {/* Desglose de la tarjeta: estado del equipo y vigencia del EOS. Cada etiqueta filtra la tabla. */}
            <div className="mt-4 grid grid-flow-col grid-cols-2 grid-rows-4 gap-2 border-t border-slate-100 pt-3 text-xs">
              {SUMMARY_DETAIL.map(([metric, text, dot]) => (
                <button type="button" key={metric} onClick={() => togglePick(key, metric)}
                  title={`Ver ${text.toLowerCase()} de ${label.toLowerCase()} en la tabla`}
                  className={`flex items-center justify-between gap-2 rounded-lg px-2.5 py-1.5 text-left transition ${
                    isPicked(key, metric) ? "bg-violet-50 ring-2 ring-violet-400" : "bg-slate-50 hover:bg-slate-100"}`}>
                  <span className="flex items-center gap-1.5 text-slate-500"><span className={`h-2 w-2 rounded-full ${dot}`} />{text}</span>
                  <span className="font-bold text-slate-900">
                    {summary?.detalle?.[key]?.[metric] == null ? "—" : Number(summary.detalle[key][metric]).toLocaleString("es-EC")}
                  </span>
                </button>
              ))}
            </div>
          </div>
        ))}
      </div>

      <form onSubmit={submitSearch} className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-5 flex items-center gap-2">
          <Filter size={18} className="text-violet-600" />
          <h2 className="font-semibold text-slate-900">Filtros del inventario</h2>
        </div>
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">ID, hostname, serial, IP, fabricante, modelo o comentario</span>
            <div className="relative">
              <Search size={16} className="absolute left-3 top-3 text-slate-400" />
              <input value={filters.q} onChange={(e) => updateFilter("q", e.target.value)}
                placeholder="Buscar por ID, hostname, modelo o comentario"
                className="w-full rounded-lg border border-slate-200 py-2 pl-9 pr-3 text-sm outline-none focus:border-violet-400" />
            </div>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Fecha EOS</span>
            {/* Cualquier formato: 2099/11/30, 30/11/2099, 30-11-2099, 30/nov/2099 (el backend la interpreta). */}
            <input value={filters.eos_fecha} onChange={(e) => updateFilter("eos_fecha", e.target.value)}
              placeholder="2099/11/30, 30/11/2099 o 30/nov/2099"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm outline-none focus:border-violet-400" />
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Plataforma</span>
            <select value={filters.plataforma} onChange={(e) => updateFilter("plataforma", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todas las plataformas</option>
              {options.plataforma.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <div className="grid gap-4 rounded-xl border border-violet-200 bg-violet-50/40 p-3 md:col-span-2 md:grid-cols-2 xl:col-span-3">
            <label className="space-y-2">
              <span className="text-xs font-medium text-slate-600">Buscar por campo</span>
              <select value={filters.campo} onChange={(e) => changeField(e.target.value)}
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
                <option value="">Selecciona un campo de la tabla</option>
                {FIELDS.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            <label className="space-y-2">
              <span className="text-xs font-medium text-slate-600">
                {filters.campo ? `Valor de ${FIELD_LABELS[filters.campo]}` : "Valor"}
              </span>
              {fieldClass === "lista" ? (
                <select value={filters.valor} onChange={(e) => changeFieldValue(e.target.value)}
                  aria-describedby="inventory-field-error"
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
                  <option value="">Selecciona un valor</option>
                  {fieldInfo.valores.map((value) => <option key={value} value={value}>{value}</option>)}
                  <option value={SIN_DATO}>(Vacío)</option>
                </select>
              ) : (
                <input key={filters.campo} value={filters.valor} onChange={(e) => changeFieldValue(e.target.value)}
                  type={fieldClass === "fecha" ? "date" : fieldClass === "numero" ? "number" : "text"}
                  {...(fieldClass === "numero" ? { min: 0, step: 1 } : {})}
                  disabled={!fieldClass}
                  aria-describedby="inventory-field-error"
                  placeholder={!filters.campo ? "Primero elige un campo" : !fieldClass ? "Cargando..."
                    : fieldClass === "numero" ? "Escribe el número exacto" : "Escribe el valor completo o una parte"}
                  className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm outline-none focus:border-violet-400 disabled:bg-slate-50" />
              )}
              <span id="inventory-field-error" aria-live="polite" className="block text-xs text-red-600">{fieldError}</span>
            </label>
          </div>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Tipo de dispositivo</span>
            <select value={filters.tipo} onChange={(e) => updateFilter("tipo", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todos los tipos</option>
              {types.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Ciudad</span>
            <select value={filters.ciudad} onChange={(e) => setFilters((current) => ({ ...current, ciudad: e.target.value, localidad: "" }))}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todas las ciudades</option>
              {cities.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Localidad</span>
            <select value={filters.localidad} onChange={(e) => updateFilter("localidad", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todas las localidades</option>
              {localities.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Estado EOS</span>
            <select value={filters.eos} onChange={(e) => updateFilter("eos", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todos los EOS</option>
              <option value="vencido">EOS vencidos</option>
              <option value="generico">EOS genéricos (comentario: no anunciado)</option>
              <option value="vigente">EOS vigentes</option>
            </select>
          </label>
          <label className="space-y-2">
            <span className="text-xs font-medium text-slate-600">Modelo</span>
            <select value={filters.modelo} onChange={(e) => updateFilter("modelo", e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm">
              <option value="">Todos los modelos</option>
              {options.modelo.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
        </div>
        <div className="mt-4 flex flex-wrap justify-end gap-3">
          <button type="button" onClick={clearFilters}
            className="rounded-lg border border-slate-200 px-4 py-2 text-sm text-slate-600 hover:bg-slate-50">Limpiar</button>
          <button type="submit" disabled={loading}
            className="rounded-lg bg-violet-600 px-5 py-2 text-sm font-medium text-white hover:bg-violet-700 disabled:opacity-50">Aplicar filtros</button>
        </div>
      </form>

      {deleteNotice && (
        <div role="status" className="flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-700">
          <CheckCircle2 size={19} />
          <span className="flex-1">{deleteNotice}</span>
          <button type="button" onClick={() => setDeleteNotice("")} aria-label="Cerrar aviso" className="rounded p-1 hover:bg-emerald-100">
            <X size={16} />
          </button>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
          <AlertTriangle size={19} />
          {error}
        </div>
      )}

      <section className="overflow-clip rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 p-5">
          <h2 className="font-semibold text-slate-900">
            Dispositivos registrados
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Selecciona un registro para consultar su información completa.
          </p>
          {pick && (
            <button type="button" onClick={() => togglePick(pick.grupo, pick.detalle)}
              className="mt-3 inline-flex items-center gap-1.5 rounded-full bg-violet-50 px-3 py-1 text-xs font-medium text-violet-700 hover:bg-violet-100">
              Mostrando: {PICK_GROUPS[pick.grupo]}
              {pick.detalle && ` · ${SUMMARY_DETAIL.find(([metric]) => metric === pick.detalle)?.[1]}`}
              {` (${Number(total).toLocaleString("es-EC")})`}
              <X size={13} />
            </button>
          )}
        </div>

        <ScrollX>
          <table className="w-max min-w-full text-left text-sm">
            <thead className="bg-slate-100 text-slate-600">
              <tr>
                {FIELDS.map(([key, label]) => (
                  <th
                    key={key}
                    scope="col"
                    className="whitespace-nowrap px-4 py-3 font-semibold"
                  >
                    {label}
                  </th>
                ))}
              </tr>
            </thead>

            <tbody>
              {records.map((item, index) => (
                <tr
                  key={item.id ?? index}
                  onClick={() => openDevice(item)}
                  className="cursor-pointer border-t border-slate-100 hover:bg-violet-50"
                >
                  {FIELDS.map(([key]) => (
                    <td
                      key={key}
                      className={`
                        px-4 py-3 text-slate-700
                        ${
                          key === "dispositivo"
                            ? "min-w-[380px] max-w-[500px] whitespace-normal break-words"
                            : "whitespace-nowrap"
                        }
                      `}
                      title={display(item[key])}
                    >
                      {display(item[key])}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </ScrollX>

        {!loading && records.length === 0 && !error && (
          <div className="p-12 text-center">
            <Boxes className="mx-auto mb-3 h-10 w-10 text-slate-300" />
            <p className="font-medium text-slate-600">
              No se encontraron dispositivos.
            </p>
            <p className="mt-1 text-sm text-slate-400">
              Los registros aparecerán después de importarlos.
            </p>
          </div>
        )}

        {loading && (
          <p className="p-6 text-center text-sm text-slate-500">
            Consultando inventario...
          </p>
        )}

        <div className="flex items-center justify-between border-t border-slate-200 p-4">
          <span className="text-sm text-slate-500">
            {total} registros encontrados
          </span>

          <div className="flex items-center gap-3">
            <button
              disabled={loading || page <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              className="rounded-lg border border-slate-200 p-2 disabled:opacity-40"
            >
              <ChevronLeft size={18} />
            </button>

            <span className="text-sm text-slate-700">
              {page} de {pages}
            </span>

            <button
              disabled={loading || page >= pages}
              onClick={() => setPage((p) => Math.min(pages, p + 1))}
              className="rounded-lg border border-slate-200 p-2 disabled:opacity-40"
            >
              <ChevronRight size={18} />
            </button>
          </div>
        </div>
      </section>

      {selected && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-950/40">
          <div className="h-full w-full max-w-xl overflow-y-auto bg-white p-6 shadow-2xl">
            <div className="mb-6 flex items-start justify-between">
              <div>
                <p className="text-xs font-semibold text-violet-600">
                  DETALLE DEL ACTIVO
                </p>
                <h2 className="mt-1 text-xl font-bold text-slate-900">
                  {display(selected.dispositivo)}
                </h2>
              </div>

              <button
                onClick={closeDevice}
                className="rounded-lg p-2 hover:bg-slate-100"
                aria-label="Cerrar detalle"
              >
                <X size={22} />
              </button>
            </div>

            <div className="mb-5 flex flex-wrap items-center gap-2">
              {canEdit && !editing && (
                <button type="button" onClick={startEdit}
                  className="inline-flex items-center gap-2 rounded-xl bg-violet-600 px-4 py-2 text-sm font-semibold text-white hover:bg-violet-700">
                  <Pencil size={16} /> Editar activo
                </button>
              )}
              {canDelete && !editing && (
                <button type="button" onClick={() => { setDeleteError(""); setConfirmDelete(true); }}
                  className="inline-flex items-center gap-2 rounded-xl border border-red-300 px-4 py-2 text-sm font-semibold text-red-700 hover:bg-red-50">
                  <Trash2 size={16} /> Eliminar activo
                </button>
              )}
              {canEdit && editing && (
                <>
                  <button type="button" disabled={saving} onClick={saveDevice}
                    className="inline-flex items-center gap-2 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50">
                    <Save size={16} /> {saving ? "Guardando..." : "Guardar cambios"}
                  </button>
                  <button type="button" disabled={saving} onClick={() => { setEditing(false); setDraft(null); setEditError(""); }}
                    className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                    Cancelar
                  </button>
                </>
              )}
            </div>

            {editing && (
              <p className="mb-3 text-xs text-slate-500">
                Los campos vacíos o con «-» se ignoran al guardar, salvo Comentario, Fecha Vencimiento Licencia, Vence Blade, # Blade y CPU, que sí se pueden borrar. Estado Licencia se calcula solo.
              </p>
            )}

            {editError && (
              <p role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{editError}</p>
            )}
            {editSuccess && !editing && (
              <p role="status" className="mb-4 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-700">
                <CheckCircle2 size={16} /> {editSuccess}
              </p>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {FIELDS.map(([key, label]) => (
                <div key={key} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
                  <label htmlFor={editing && !READ_ONLY_FIELDS.includes(key) ? `asset-edit-${key}` : undefined}
                    className="text-xs font-medium text-slate-500">{label}</label>
                  {editing && !READ_ONLY_FIELDS.includes(key) ? (
                    key === "comentario" || key === "licencia" ? (
                      <textarea id={`asset-edit-${key}`} rows={3} disabled={saving}
                        value={draft?.[key] ?? ""}
                        onChange={(e) => setDraft((current) => ({ ...current, [key]: e.target.value }))}
                        className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-violet-500" />
                    ) : key === "soporte_extendido" ? (
                      <select id={`asset-edit-${key}`} disabled={saving}
                        value={draft?.soporte_extendido ?? "NO"}
                        onChange={(e) => {
                          const value = e.target.value;
                          // Con NO la fecha se limpia y la casilla queda bloqueada.
                          setDraft((current) => ({
                            ...current,
                            soporte_extendido: value,
                            fecha_soporte_extendido: value === "SI" ? current.fecha_soporte_extendido : "",
                          }));
                          setEditError("");
                        }}
                        className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-violet-500">
                        <option value="NO">NO</option>
                        <option value="SI">SI</option>
                      </select>
                    ) : key === "fecha_soporte_extendido" ? (
                      <>
                        <input id={`asset-edit-${key}`} type="date"
                          disabled={saving || draft?.soporte_extendido !== "SI"}
                          required={draft?.soporte_extendido === "SI"}
                          value={draft?.fecha_soporte_extendido ?? ""}
                          onChange={(e) => setDraft((current) => ({ ...current, fecha_soporte_extendido: e.target.value }))}
                          className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-violet-500 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-slate-400" />
                        <p className="mt-1 text-xs text-slate-500">
                          {draft?.soporte_extendido === "SI"
                            ? "Obligatoria con Soporte Extendido SI."
                            : "Se habilita cuando Soporte Extendido es SI."}
                        </p>
                      </>
                    ) : (
                      <>
                        <input id={`asset-edit-${key}`} type={DATE_FIELDS.includes(key) ? "date" : key in NUMBER_FIELDS ? "number" : "text"}
                          {...(key in NUMBER_FIELDS ? { min: 0, max: NUMBER_FIELDS[key], step: 1 } : {})}
                          disabled={saving} value={draft?.[key] ?? ""}
                          onChange={(e) => setDraft((current) => ({ ...current, [key]: e.target.value }))}
                          className="mt-2 w-full rounded-lg border border-slate-300 bg-white p-2 text-sm text-slate-800 outline-none focus:border-violet-500" />
                        {key === "eos" && (
                          <button type="button" disabled={saving}
                            onClick={() => setDraft((current) => ({ ...current, eos: EOS_SIN_DEFINIR }))}
                            className="mt-1 text-xs font-medium text-violet-600 hover:underline">
                            Dejar EOS sin definir (2099-12-31)
                          </button>
                        )}
                      </>
                    )
                  ) : (
                    <p className="mt-1 break-words text-sm font-semibold text-slate-800">{display(selected[key])}</p>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {selected && confirmDelete && (
        <div className="fixed inset-0 z-[60] flex items-center justify-center bg-slate-950/50 p-4"
          role="dialog" aria-modal="true" aria-labelledby="delete-asset-title">
          <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl">
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-red-50 text-red-600">
              <AlertTriangle size={22} />
            </div>
            <h3 id="delete-asset-title" className="mt-4 text-lg font-bold text-slate-900">¿Eliminar este activo?</h3>
            <p className="mt-1 text-sm text-slate-600">
              Se quitará del inventario. La eliminación queda registrada en el historial con tu usuario.
            </p>
            <dl className="mt-4 grid grid-cols-[auto,1fr] gap-x-3 gap-y-1 rounded-xl bg-slate-50 p-3 text-sm">
              <dt className="text-slate-500">ID</dt><dd className="font-semibold text-slate-800">{selected.id}</dd>
              <dt className="text-slate-500">Hostname</dt><dd className="break-words font-semibold text-slate-800">{display(selected.dispositivo)}</dd>
              <dt className="text-slate-500">Serial</dt><dd className="break-words font-semibold text-slate-800">{display(selected.serial)}</dd>
              <dt className="text-slate-500">IP</dt><dd className="break-words font-semibold text-slate-800">{display(selected.ip)}</dd>
            </dl>
            {deleteError && (
              <p role="alert" className="mt-3 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-700">{deleteError}</p>
            )}
            <div className="mt-6 flex justify-end gap-2">
              <button type="button" autoFocus disabled={deleting} onClick={() => setConfirmDelete(false)}
                className="rounded-xl border border-slate-300 px-4 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-50">
                Cancelar
              </button>
              <button type="button" disabled={deleting} onClick={deleteDevice}
                className="inline-flex items-center gap-2 rounded-xl bg-red-600 px-4 py-2 text-sm font-semibold text-white hover:bg-red-700 disabled:opacity-50">
                <Trash2 size={16} /> {deleting ? "Eliminando..." : "Sí, eliminar"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}