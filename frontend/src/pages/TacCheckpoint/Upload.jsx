import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle, CheckCircle2, ChevronDown, ChevronUp, FileSpreadsheet, FileUp, Info, PlusCircle, RefreshCw,
  Upload as UploadIcon, XCircle,
} from "lucide-react";

import ConfirmModal from "../../components/common/ConfirmModal";
import { CAMPOS, ENTIDADES, ORDEN_ENTIDADES } from "../../components/TacCheckpoint/campos";
import { ErrorBox, tamanio } from "../../components/TacCheckpoint/ui";
import { cargarMatriz, getCargas } from "../../services/tacCheckpoint/tacCheckpointApi";
import { formatDateTime } from "../../utils/dateTime";
import { exportarPlantilla } from "../../utils/tacCheckpoint/exportTac";

const ACCEPT = ".xlsx,.csv";
const ACCIONES = {
  CREAR: { label: "Nuevo", css: "bg-blue-100 text-blue-700" },
  ACTUALIZAR: { label: "Con cambios", css: "bg-amber-100 text-amber-800" },
  SIN_CAMBIOS: { label: "Sin cambios", css: "bg-slate-100 text-slate-600" },
  ERROR: { label: "Error", css: "bg-red-100 text-red-700" },
  OMITIDA: { label: "Omitida", css: "bg-slate-200 text-slate-700" },
};
const FILTROS = [
  ["", "Todas"], ["CREAR", "Nuevos"], ["ACTUALIZAR", "Con cambios"], ["SIN_CAMBIOS", "Sin cambios"], ["PROBLEMAS", "Errores y omitidas"],
];

function Resumen({ icon: Icon, title, value, hint, color }) {
  return (
    <div className="flex items-center gap-4 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm">
      <div className={`flex h-11 w-11 shrink-0 items-center justify-center rounded-xl text-white ${color}`}><Icon size={22} /></div>
      <div>
        <p className="text-sm text-slate-500">{title}</p>
        <p className="text-2xl font-bold text-slate-900">{value}</p>
        {hint && <p className="text-xs text-slate-400">{hint}</p>}
      </div>
    </div>
  );
}

function Valor({ value, tono }) {
  if (!value) return <span className="text-slate-300">vacío</span>;
  const css = tono === "antes" ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700";
  return <span className={`inline-block max-w-full whitespace-pre-line break-words rounded-md px-2 py-0.5 ${css}`}><span className="line-clamp-3">{value}</span></span>;
}

export default function Upload() {
  const [archivo, setArchivo] = useState(null);
  const [entidad, setEntidad] = useState("CHECK_POINT");
  const [resultado, setResultado] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [arrastrando, setArrastrando] = useState(false);
  const [confirmar, setConfirmar] = useState(false);
  const [filtro, setFiltro] = useState("");
  const [abiertos, setAbiertos] = useState({});
  const [cargas, setCargas] = useState(null);
  const fileRef = useRef(null);

  const cargarHistorial = () => getCargas().then((r) => setCargas(r.items)).catch(() => setCargas([]));
  useEffect(() => {
    getCargas().then((r) => setCargas(r.items)).catch(() => setCargas([]));
  }, []);

  async function analizar(file, ent = entidad) {
    if (!file) return;
    setArchivo(file); setResultado(null); setError(""); setFiltro(""); setAbiertos({});
    if (!/\.(xlsx|csv)$/i.test(file.name)) {
      setError("Formato no admitido: use Excel (.xlsx) o CSV (.csv). Si tiene un .xls antiguo, guárdelo como .xlsx.");
      return;
    }
    setBusy("analizar");
    try {
      setResultado(await cargarMatriz(file, false, ent));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy("");
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function aplicar() {
    setBusy("aplicar"); setError("");
    try {
      setResultado(await cargarMatriz(archivo, true, entidad));
      setFiltro(""); setAbiertos({});
      cargarHistorial();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(""); setConfirmar(false);
    }
  }

  // Cambiar la entidad vuelve a analizar el archivo elegido (la vista previa depende de ella).
  const cambiarEntidad = (valor) => {
    setEntidad(valor);
    if (archivo) analizar(archivo, valor);
  };

  const descargarPlantilla = () => exportarPlantilla().catch((err) => setError(err.message));
  const r = resultado?.resumen;
  const items = (resultado?.items || []).filter((it) => !filtro
    || (filtro === "PROBLEMAS" ? ["ERROR", "OMITIDA"].includes(it.accion) : it.accion === filtro));
  const porAplicar = r ? r.crear + r.actualizar : 0;
  const alternar = (fila) => setAbiertos((a) => ({ ...a, [fila]: !a[fila] }));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Cargar archivo</h1>
          <p className="text-sm text-slate-500">Matriz de seguimiento de casos (Check Point o Ebtel) en Excel (.xlsx) o CSV.</p>
        </div>
        <button type="button" onClick={descargarPlantilla}
          className="flex h-10 items-center gap-2 rounded-lg border border-emerald-600 px-4 text-sm font-bold text-emerald-700 hover:bg-emerald-50">
          <FileSpreadsheet size={17} /> Descargar plantilla
        </button>
      </div>

      <div className="flex gap-3 rounded-2xl border border-blue-200 bg-blue-50 p-4 text-sm text-blue-900">
        <Info size={20} className="mt-0.5 shrink-0" />
        <ul className="list-disc space-y-1 pl-4">
          <li>Cada fila es de la <b>entidad</b> elegida abajo, salvo que el archivo traiga la columna «Entidad» (Check Point o Ebtel).</li>
          <li>La llave es la entidad + el <b>N.º caso</b>. Si el caso no existe se crea; si ya existe, solo se actualizan los datos que cambiaron y cada cambio queda en el historial.</li>
          <li>Una celda vacía <b>no borra</b> lo que ya está guardado. Para quitar un dato, edítelo en la pantalla Casos.</li>
          <li>Días abierto, tiempos, cumplimientos y días sin actualización se ignoran: el portal los calcula.</li>
          <li>Con «Fecha resolución real» el caso queda Cerrado; con primera respuesta, En atención; si no, Sin atender.</li>
          <li>Primero se muestra una vista previa; nada se guarda hasta que pulse «Aplicar carga».</li>
        </ul>
      </div>

      <div className="flex flex-wrap items-end gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <label className="flex flex-col gap-1 text-xs font-bold text-slate-600">
          Entidad de los casos
          <select value={entidad} onChange={(e) => cambiarEntidad(e.target.value)} disabled={Boolean(busy)}
            className="h-10 w-52 rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-800">
            {ORDEN_ENTIDADES.map((k) => <option key={k} value={k}>{ENTIDADES[k].label}</option>)}
          </select>
        </label>
        <p className="pb-2 text-xs text-slate-500">Si el archivo trae la columna «Entidad», se usa la de cada fila.</p>
      </div>

      <div
        onDragOver={(e) => { e.preventDefault(); setArrastrando(true); }}
        onDragLeave={() => setArrastrando(false)}
        onDrop={(e) => { e.preventDefault(); setArrastrando(false); analizar(e.dataTransfer.files[0]); }}
        className={`rounded-2xl border-2 border-dashed bg-white p-8 text-center ${arrastrando ? "border-emerald-500 bg-emerald-50" : "border-slate-300"}`}
      >
        <FileUp size={36} className="mx-auto text-emerald-600" />
        <p className="mt-2 text-slate-700">Arrastre aquí el Excel o CSV, o</p>
        <label className="mt-3 inline-flex cursor-pointer items-center gap-2 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-bold text-white hover:bg-emerald-700">
          <UploadIcon size={16} /> Elegir archivo
          <input ref={fileRef} type="file" accept={ACCEPT} className="hidden" onChange={(e) => analizar(e.target.files[0])} />
        </label>
        {archivo && (
          <p className="mt-3 text-sm text-slate-600">
            {archivo.name} ({tamanio(archivo.size)})
            {busy === "analizar" && " · analizando…"}
          </p>
        )}
      </div>

      <ErrorBox message={error} />

      {resultado && (
        <>
          {resultado.aplicado ? (
            <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-emerald-200 bg-emerald-50 p-4 text-sm text-emerald-900">
              <CheckCircle2 size={20} />
              <span>Carga aplicada: {r.crear} caso(s) nuevo(s) y {r.actualizar} actualizado(s) ({r.campos} campo(s)).</span>
              <Link to="/tac-checkpoint/casos?vista=completa" className="font-bold underline">Ver casos</Link>
            </div>
          ) : resultado.ya_cargado && (
            <div className="flex gap-3 rounded-2xl border border-amber-200 bg-amber-50 p-4 text-sm text-amber-900">
              <AlertTriangle size={20} className="shrink-0" />
              Este mismo archivo ya se cargó el {formatDateTime(resultado.ya_cargado.fecha, { seconds: false })}
              {resultado.ya_cargado.usuario ? ` (${resultado.ya_cargado.usuario})` : ""}. Puede aplicarlo de nuevo: solo cambiará lo que sea distinto.
            </div>
          )}

          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="font-semibold text-slate-900">{resultado.archivo}</h2>
            <p className="mt-1 text-xs text-slate-500">
              {resultado.formato === "xlsx" ? `Hoja «${resultado.hoja}»` : `CSV separado por ${resultado.delimitador}`}
              {" · "}encabezado en la fila {resultado.fila_encabezado} · {r.filas} fila(s) con datos
            </p>
            <div className="mt-3 flex flex-wrap gap-1.5 text-xs">
              {resultado.columnas.reconocidas.map((c) => (
                <span key={c.columna} className="rounded-full bg-emerald-50 px-2.5 py-1 text-emerald-800" title={`Se guarda en: ${CAMPOS[c.campo] || c.campo}`}>
                  {c.columna}
                </span>
              ))}
              {resultado.columnas.calculadas.map((c) => (
                <span key={c} className="rounded-full bg-slate-100 px-2.5 py-1 text-slate-500" title="Columna calculada: la calcula el portal">{c} · calculada</span>
              ))}
              {resultado.columnas.ignoradas.map((c) => (
                <span key={c} className="rounded-full bg-amber-50 px-2.5 py-1 text-amber-800" title="No corresponde a ningún campo; se ignora">{c} · ignorada</span>
              ))}
            </div>
          </section>

          <div className="grid grid-cols-2 gap-4 xl:grid-cols-4">
            <Resumen icon={PlusCircle} title={resultado.aplicado ? "Creados" : "Nuevos"} value={r.crear} color="bg-blue-600" />
            <Resumen icon={RefreshCw} title={resultado.aplicado ? "Actualizados" : "Con cambios"} value={r.actualizar}
              hint={`${r.campos} campo(s)`} color="bg-amber-500" />
            <Resumen icon={CheckCircle2} title="Sin cambios" value={r.sin_cambios} color="bg-slate-500" />
            <Resumen icon={XCircle} title="Errores / omitidas" value={r.errores + r.omitidas} color="bg-red-600" />
          </div>

          <section className="overflow-clip rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 p-4">
              <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filtrar filas">
                {FILTROS.map(([v, label]) => (
                  <button key={label} type="button" onClick={() => setFiltro(v)} aria-pressed={filtro === v}
                    className={`rounded-full px-3 py-1 text-xs font-bold ${filtro === v ? "bg-emerald-600 text-white" : "bg-slate-100 text-slate-600 hover:bg-slate-200"}`}>
                    {label}
                  </button>
                ))}
              </div>
              {!resultado.aplicado && (
                <button type="button" onClick={() => setConfirmar(true)} disabled={!porAplicar || Boolean(busy)}
                  className="flex h-10 items-center gap-2 rounded-lg bg-slate-900 px-5 text-sm font-bold text-white hover:bg-slate-800 disabled:opacity-50">
                  <UploadIcon size={16} /> {porAplicar ? `Aplicar carga (${porAplicar})` : "Nada que aplicar"}
                </button>
              )}
            </div>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[820px] text-left text-sm">
                <thead className="bg-slate-100 text-xs text-slate-600">
                  <tr>
                    <th className="px-4 py-3">Fila</th>
                    <th className="px-4 py-3">N.º caso</th>
                    <th className="px-4 py-3">Resultado</th>
                    <th className="px-4 py-3">Detalle</th>
                    <th className="px-4 py-3 text-right">Campos</th>
                  </tr>
                </thead>
                <tbody>
                  {items.length === 0 && <tr><td colSpan={5} className="py-10 text-center text-slate-400">No hay filas en este filtro.</td></tr>}
                  {items.map((it) => {
                    const a = ACCIONES[it.accion] || ACCIONES.ERROR;
                    const open = abiertos[it.fila];
                    return (
                      <Fragment key={it.fila}>
                        <tr className="border-t border-slate-100 align-top">
                          <td className="px-4 py-3 text-slate-500">{it.fila}</td>
                          <td className="whitespace-nowrap px-4 py-3 font-semibold text-slate-900">
                            {it.numero_requerimiento || "—"}
                            <span className="block text-xs font-normal text-slate-500">{ENTIDADES[it.entidad]?.label}</span>
                          </td>
                          <td className="px-4 py-3"><span className={`whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${a.css}`}>{a.label}</span></td>
                          <td className="px-4 py-3 text-slate-600">
                            {it.error && <p className="text-red-700">{it.error}</p>}
                            {it.avisos.map((t) => <p key={t} className="text-amber-800">{t}</p>)}
                            {!it.error && !it.avisos.length && it.accion === "SIN_CAMBIOS" && <span className="text-slate-400">Igual a lo guardado</span>}
                            {!it.error && !it.avisos.length && it.accion !== "SIN_CAMBIOS" && (
                              <span className="text-slate-500">{it.cambios.slice(0, 4).map((c) => CAMPOS[c.campo] || c.campo).join(", ")}{it.cambios.length > 4 ? "…" : ""}</span>
                            )}
                          </td>
                          <td className="px-4 py-3 text-right">
                            {it.cambios.length > 0 && (
                              <button type="button" onClick={() => alternar(it.fila)} aria-expanded={Boolean(open)}
                                className="inline-flex items-center gap-1 rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 hover:bg-emerald-100">
                                {open ? <ChevronUp size={14} /> : <ChevronDown size={14} />} {it.cambios.length}
                              </button>
                            )}
                          </td>
                        </tr>
                        {open && (
                          <tr className="bg-slate-50">
                            <td colSpan={5} className="px-4 py-3">
                              <table className="w-full text-xs md:text-sm">
                                <thead className="text-slate-500">
                                  <tr><th className="py-1 pr-3 text-left">Campo</th><th className="py-1 pr-3 text-left">Guardado</th><th className="py-1 text-left">En el archivo</th></tr>
                                </thead>
                                <tbody>
                                  {it.cambios.map((c) => (
                                    <tr key={c.campo} className="border-t border-slate-200 align-top">
                                      <td className="py-1.5 pr-3 font-medium text-emerald-700">{CAMPOS[c.campo] || c.campo}</td>
                                      <td className="max-w-[320px] py-1.5 pr-3">{it.accion === "CREAR" ? <span className="text-slate-300">—</span> : <Valor value={c.anterior} tono="antes" />}</td>
                                      <td className="max-w-[320px] py-1.5"><Valor value={c.nuevo} tono="despues" /></td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}

      <section className="rounded-2xl border border-slate-200 bg-white shadow-sm">
        <h2 className="border-b border-slate-200 p-4 font-semibold text-slate-900">Últimas cargas</h2>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-600">
              <tr>
                <th className="px-4 py-3">Fecha</th><th className="px-4 py-3">Usuario</th><th className="px-4 py-3">Entidad</th>
                <th className="px-4 py-3">Archivo</th>
                <th className="px-4 py-3 text-right">Filas</th><th className="px-4 py-3 text-right">Nuevos</th>
                <th className="px-4 py-3 text-right">Actualizados</th><th className="px-4 py-3 text-right">Sin cambios</th>
                <th className="px-4 py-3 text-right">Errores</th>
              </tr>
            </thead>
            <tbody>
              {cargas === null && <tr><td colSpan={9} className="py-8 text-center text-slate-400">Cargando…</td></tr>}
              {cargas?.length === 0 && <tr><td colSpan={9} className="py-8 text-center text-slate-400">Todavía no se ha cargado ningún archivo.</td></tr>}
              {(cargas || []).map((c) => (
                <tr key={c.id} className="border-t border-slate-100">
                  <td className="whitespace-nowrap px-4 py-3">{formatDateTime(c.fecha, { seconds: false })}</td>
                  <td className="px-4 py-3">{c.usuario || "—"}</td>
                  <td className="whitespace-nowrap px-4 py-3">{ENTIDADES[c.entidad]?.label || "Check Point"}</td>
                  <td className="max-w-xs truncate px-4 py-3" title={c.nombre_archivo}>{c.nombre_archivo}</td>
                  <td className="px-4 py-3 text-right">{c.filas}</td>
                  <td className="px-4 py-3 text-right">{c.creados}</td>
                  <td className="px-4 py-3 text-right">{c.actualizados}<span className="block text-xs text-slate-400">{c.campos_cambiados} campo(s)</span></td>
                  <td className="px-4 py-3 text-right">{c.sin_cambios}</td>
                  <td className={`px-4 py-3 text-right ${c.con_error ? "font-bold text-red-700" : ""}`}>{c.con_error}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {confirmar && (
        <ConfirmModal title="Aplicar carga" tone="green" icon={UploadIcon} confirmLabel="Aplicar" busy={busy === "aplicar"}
          onClose={() => setConfirmar(false)} onConfirm={aplicar}>
          <p>Se crearán <b>{r.crear}</b> caso(s) y se actualizarán <b>{r.actualizar}</b> ({r.campos} campo(s)) con los datos de <b>{archivo?.name}</b>
            (entidad: <b>{ENTIDADES[entidad].label}</b>, salvo las filas que traen su propia entidad).</p>
          {r.errores + r.omitidas > 0 && <p>{r.errores + r.omitidas} fila(s) con error u omitidas no se cargan.</p>}
          <p>Cada cambio queda registrado en el historial.</p>
        </ConfirmModal>
      )}
    </div>
  );
}
