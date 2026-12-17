import { saveAs } from "file-saver";

import { authenticatedFetch, API_BASE_URL } from "../apiFetch";

// Endpoints del backend: backend/routes/tac_checkpoint
// Tablas: public.tac_checkpoint_casos, tac_checkpoint_evidencias, tac_checkpoint_historial
const BASE_URL = `${API_BASE_URL}/tac-checkpoint`;

async function errorDetail(response) {
  let detail = `Error HTTP ${response.status}`;
  try {
    const body = await response.json();
    if (typeof body.detail === "string") detail = body.detail;
    else if (Array.isArray(body.detail)) detail = body.detail.map((d) => d.msg).join("; ");
  } catch {
    if (response.status === 413) {
      detail = "El servidor web rechazó el archivo por su tamaño (HTTP 413): revise client_max_body_size en nginx.";
    }
  }
  return detail;
}

async function request(endpoint, options = {}) {
  const response = await authenticatedFetch(`${BASE_URL}${endpoint}`, {
    ...options,
    headers: { Accept: "application/json", ...options.headers },
  });
  if (!response.ok) throw new Error(await errorDetail(response));
  return response.json();
}

function buildQuery(params = {}) {
  const query = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && String(value).trim() !== "") query.set(key, String(value));
  });
  const result = query.toString();
  return result ? `?${result}` : "";
}

const jsonBody = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** GET /tac-checkpoint/dashboard — tarjetas y datos de los gráficos. */
export const getDashboard = () => request("/dashboard");

/** GET /tac-checkpoint/casos — matriz paginada con filtros. */
export const getCasos = (filters = {}) => request(`/casos${buildQuery(filters)}`);

/** Todas las filas que cumplen los filtros (para exportar a Excel). */
export const getTodosLosCasos = (filters = {}) => getCasos({ ...filters, page: 1, page_size: 5000 });

/** GET /tac-checkpoint/casos/{id} — caso con su lista de evidencias. */
export const getCaso = (id) => request(`/casos/${id}`);

export const crearCaso = (data) => request("/casos", jsonBody("POST", data));
export const editarCaso = (id, data) => request(`/casos/${id}`, jsonBody("PATCH", data));
export const eliminarCaso = (id) => request(`/casos/${id}`, { method: "DELETE" });

/** POST /tac-checkpoint/casos/{id}/evidencias — uno o varios archivos (.msg, .eml, .pdf...). */
export function subirEvidencias(id, files, descripcion = "") {
  const form = new FormData();
  [...files].forEach((f) => form.append("archivos", f));
  if (descripcion.trim()) form.append("descripcion", descripcion.trim());
  return request(`/casos/${id}/evidencias`, { method: "POST", body: form });
}

export const eliminarEvidencia = (id) => request(`/evidencias/${id}`, { method: "DELETE" });

/** Descarga la evidencia con el token de la sesión y la guarda con su nombre original. */
export async function descargarEvidencia(evidencia) {
  const response = await authenticatedFetch(`${BASE_URL}/evidencias/${evidencia.id}/descargar`);
  if (!response.ok) throw new Error(await errorDetail(response));
  saveAs(await response.blob(), evidencia.nombre_archivo);
}

/** GET /tac-checkpoint/historial — bitácora de cambios. */
export const getHistorial = (filters = {}) => request(`/historial${buildQuery(filters)}`);

/** Un renglón por requerimiento; el detalle de cada uno se pide con getHistorial({ grupo }). */
export const getHistorialPorRequerimiento = (filters = {}) =>
  request(`/historial/requerimientos${buildQuery(filters)}`);

/**
 * POST /tac-checkpoint/cargas — matriz de seguimiento (.xlsx o .csv).
 * aplicar=false: vista previa sin guardar; aplicar=true: crea los nuevos y actualiza lo que cambió.
 */
export function cargarMatriz(file, aplicar = false) {
  const form = new FormData();
  form.append("archivo", file);
  form.append("aplicar", aplicar ? "true" : "false");
  return request("/cargas", { method: "POST", body: form });
}

/** GET /tac-checkpoint/cargas — últimas cargas de archivos. */
export const getCargas = (limite = 20) => request(`/cargas${buildQuery({ limite })}`);
