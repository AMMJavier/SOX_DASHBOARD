import { saveAs } from "file-saver";

import { authenticatedFetch, API_BASE_URL } from "../apiFetch";

// Endpoints del backend: backend/routes/activos_expuestos
// Tabla: public.aplicaciones_expuestas_activos
const BASE_URL = `${API_BASE_URL}/activos-expuestos`;

async function pedir(endpoint, options = {}) {
  const response = await authenticatedFetch(`${BASE_URL}${endpoint}`, {
    ...options,
    headers: { Accept: "application/json", ...options.headers },
  });
  if (!response.ok) {
    let detail = `Error HTTP ${response.status}`;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : detail;
    } catch {
      // La respuesta no contiene JSON: la cortó el servidor web (nginx) antes de llegar a la API.
      if (response.status === 413) {
        detail = "El servidor web rechazó el archivo por su tamaño (HTTP 413). Hay que subir el límite "
          + "client_max_body_size en la configuración de nginx (la API acepta hasta 50 MB).";
      }
    }
    throw new Error(detail);
  }
  return response;
}

const request = async (endpoint, options) => (await pedir(endpoint, options)).json();

function buildQuery(params = {}) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && String(value).trim() !== "") {
      query.set(key, String(value));
    }
  });
  const result = query.toString();
  return result ? `?${result}` : "";
}

/** GET /activos-expuestos/dashboard — etiquetas de la vista Resumen. */
export const getResumen = () => request("/dashboard");

/** GET /activos-expuestos/dashboard/graficos — datos de los gráficos estadísticos. */
export const getGraficos = () => request("/dashboard/graficos");

/** GET /activos-expuestos/dashboard/servidores — un renglón por equipo. */
export const getServidoresYDominios = (filters = {}) =>
  request(`/dashboard/servidores${buildQuery(filters)}`);

/** GET /activos-expuestos/inventario — filas paginadas con filtros. */
export const getInventario = (filters = {}) => request(`/inventario${buildQuery(filters)}`);

const jsonBody = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** POST /activos-expuestos/inventario — alta rápida de una fila (Equipo obligatorio). */
/** GET /activos-expuestos/inventario/equipos — un equipo por fila con dominios, IPs y total de aplicaciones. */
export const getInventarioEquipos = (filters = {}) => request(`/inventario/equipos${buildQuery(filters)}`);

/** PATCH /activos-expuestos/inventario/equipos — edita equipo, dominio e IPs en todas las filas del equipo. */
export const updateEquipo = (equipoActual, cambios) =>
  request("/inventario/equipos", jsonBody("PATCH", { equipo_actual: equipoActual, cambios }));

export const createFila = (values) => request("/inventario", jsonBody("POST", values));

/** PATCH /activos-expuestos/inventario/{id} — edita los campos enviados (queda en el historial). */
export const updateFila = (id, changes) => request(`/inventario/${id}`, jsonBody("PATCH", changes));

/** DELETE /activos-expuestos/inventario/{id} — elimina la fila (el historial guarda una copia). */
export const deleteFila = (id) => request(`/inventario/${id}`, { method: "DELETE" });

/**
 * POST /activos-expuestos/cargas — agrega un .xlsx o .csv (delimitador detectado por el backend).
 * Las aplicaciones que ya existen se omiten. simular=true solo lee el archivo.
 * reemplazar=true sobrescribe todo el inventario con el archivo (POST /cargas/reemplazar).
 */
export function uploadArchivo(file, { simular = false, reemplazar = false } = {}) {
  const form = new FormData();
  form.append("file", file);
  return request(`/cargas${reemplazar ? "/reemplazar" : ""}${buildQuery({ simular: simular ? "true" : "" })}`, { method: "POST", body: form });
}

/** GET /activos-expuestos/historial — un renglón por equipo con su último movimiento. */
export const getHistorial = (filters = {}) => request(`/historial${buildQuery(filters)}`);

/** GET /activos-expuestos/historial/cves — un renglón por CVE (vigente o eliminado) con su último movimiento. */
export const getHistorialCves = (filters = {}) => request(`/historial/cves${buildQuery(filters)}`);

/** GET /activos-expuestos/historial/cves/detalle — todos los movimientos de un CVE. */
export const getHistorialCve = (cveId, filters = {}) =>
  request(`/historial/cves/detalle${buildQuery({ ...filters, cve_id: cveId })}`);

/** GET /activos-expuestos/historial/detalle — todos los movimientos de un equipo. */
export const getHistorialEquipo = (equipo, filters = {}) =>
  request(`/historial/detalle${buildQuery({ ...filters, equipo })}`);

// ---------------------------------------------------------------------------
// CVEs (backend/routes/activos_expuestos/cves.py). El estado lo calcula siempre el backend.
// ---------------------------------------------------------------------------

/** GET /activos-expuestos/cves — listado paginado con filtros y conteos por estado. */
export const getCves = (filters = {}) => request(`/cves${buildQuery(filters)}`);

/** POST /activos-expuestos/cves — alta manual de un CVE (código o alerta y servicio afectado obligatorios). */
export const createCve = (values) => request("/cves", jsonBody("POST", values));

/** POST /activos-expuestos/cves/autocompletar — sugiere producto y versiones desde la URL de la fuente
 *  (la consulta la hace el backend: NVD, la página y el inventario). No guarda nada. */
export const autocompletarCve = (url, cveCodigo) =>
  request("/cves/autocompletar", jsonBody("POST", { url, cve_codigo: cveCodigo || null }));

/** GET /activos-expuestos/cves/gcve/{codigo} — datos del CVE en db.gcve.eu para llenar «Nuevo CVE» (no guarda). */
export const consultarCveGcve = (codigo) => request(`/cves/gcve/${encodeURIComponent(codigo)}`);

/** GET /activos-expuestos/cves/{id} — detalle con activos, fuentes y auditoría. */
export const getCve = (id) => request(`/cves/${id}`);

/** PATCH /activos-expuestos/cves/{id} — textos editables; version = actualizado_en mostrado. */
export const updateCve = (id, changes, version) => request(`/cves/${id}`, jsonBody("PATCH", { ...changes, version }));

/** DELETE /activos-expuestos/cves/{id} — elimina el CVE (motivo obligatorio); su historial se conserva. */
export const deleteCve = (id, motivo) => request(`/cves/${id}`, jsonBody("DELETE", { motivo }));

/** POST /activos-expuestos/cves/{id}/comparar — relee el aviso en GCVE y compara otra vez los equipos. */
export const compararCve = (id) => request(`/cves/${id}/comparar`, jsonBody("POST", {}));

/** POST /activos-expuestos/cves/{id}/estado — estado, comentario (motivo), evidencia si es mitigado. */
export const cambiarEstadoCve = (id, body) => request(`/cves/${id}/estado`, jsonBody("POST", body));

/** POST /activos-expuestos/cves/{id}/evidencias — comentario, enlace y/o archivo de un equipo por confirmar. */
export function agregarEvidenciaCve(cveId, datos) {
  const form = new FormData();
  Object.entries(datos).forEach(([k, v]) => { if (v !== null && v !== "") form.append(k, v); });
  return request(`/cves/${cveId}/evidencias`, { method: "POST", body: form });
}

/** GET /activos-expuestos/cves/evidencias/{id}/descargar */
export async function descargarEvidenciaCve(evidencia) {
  saveAs(await (await pedir(`/cves/evidencias/${evidencia.id}/descargar`)).blob(), evidencia.nombre_archivo);
}

/** DELETE /activos-expuestos/cves/evidencias/{id} — lo que decía queda en el historial del CVE. */
export const quitarEvidenciaCve = (id) => request(`/cves/evidencias/${id}`, { method: "DELETE" });

/** POST /activos-expuestos/cves/{id}/correlacion — correlacion_estado, aplicabilidad, motivo. */
export const revisarCorrelacionCve = (id, body) => request(`/cves/${id}/correlacion`, jsonBody("POST", body));

/** POST /activos-expuestos/cves/importar — Excel de seguimiento; simular=true solo previsualiza. */
export function importarCves(file, { simular = false } = {}) {
  const form = new FormData();
  form.append("file", file);
  return request(`/cves/importar${buildQuery({ simular: simular ? "true" : "" })}`, { method: "POST", body: form });
}

/** POST /activos-expuestos/cves/correlacionar — cruza todos los CVEs con todo el inventario.
 *  guardar=false devuelve la vista previa sin escribir nada. */
export const correlacionarCves = ({ guardar = false } = {}) =>
  request(`/cves/correlacionar?simular=${guardar ? "false" : "true"}`, { method: "POST" });

/** RPA de CVEs desde GCVE (db.gcve.eu): estado, búsqueda (vista previa o real), ejecuciones y productos. */
export const getRpaCves = () => request("/cves-rpa/estado");
export const ejecutarRpaCves = ({ guardar = false } = {}) =>
  request(`/cves-rpa/ejecutar?simular=${guardar ? "false" : "true"}`, { method: "POST" });
export const getEjecucionRpaCves = (id) => request(`/cves-rpa/ejecuciones/${id}`);
export const configurarProductoRpa = (body) => request("/cves-rpa/productos", jsonBody("PATCH", body));
