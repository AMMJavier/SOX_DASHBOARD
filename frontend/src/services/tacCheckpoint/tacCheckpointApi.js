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

// Un backend anterior a la columna «entidad» ignora el filtro y devolvería las dos entidades mezcladas.
const SIN_FILTRO_ENTIDAD = "El servidor no separa los casos por entidad (Check Point / Ebtel). "
  + "Actualice el backend del módulo TAC, corra el script SQL y reinicie el servicio.";

/**
 * GET /tac-checkpoint/dashboard — tarjetas y datos de los gráficos.
 * entidad: CHECK_POINT, EBTEL o vacío (todas). Con entidad, se exige que el servidor responda
 * filtrado (un backend sin el filtro devolvería todos los casos y mezclaría las entidades).
 */
export async function getDashboard(entidad = "") {
  const data = await request(`/dashboard${buildQuery({ entidad })}`);
  if (entidad && data?.entidad !== entidad) {
    throw new Error(SIN_FILTRO_ENTIDAD);
  }
  return data;
}

/** GET /tac-checkpoint/casos — matriz paginada con filtros. */
export async function getCasos(filters = {}) {
  const data = await request(`/casos${buildQuery(filters)}`);
  if (filters.entidad && (data?.items || []).some((c) => c.entidad !== filters.entidad)) {
    throw new Error(SIN_FILTRO_ENTIDAD);
  }
  return data;
}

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
 * entidad: la de las filas que no traen columna «Entidad».
 */
export function cargarMatriz(file, aplicar = false, entidad = "CHECK_POINT") {
  const form = new FormData();
  form.append("archivo", file);
  form.append("aplicar", aplicar ? "true" : "false");
  form.append("entidad", entidad);
  return request("/cargas", { method: "POST", body: form });
}

/** GET /tac-checkpoint/cargas — últimas cargas de archivos. */
export const getCargas = (limite = 20) => request(`/cargas${buildQuery({ limite })}`);
