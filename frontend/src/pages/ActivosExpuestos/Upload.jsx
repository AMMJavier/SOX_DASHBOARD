import { Link } from "react-router-dom";
import { History, Server } from "lucide-react";

import CargaArchivo from "../../components/ActivosExpuestos/CargaArchivo";

const REGLAS = [
  "Se puede cargar las veces que sea necesario: la tabla no se borra.",
  "Si un equipo ya existe en la tabla, se omite completo; no se sobrescribe ni se duplica.",
  "Los equipos nuevos entran con todas sus filas y quedan en el historial de cambios.",
  "Columnas: Equipo (obligatoria), Dominio, IP WAF, IP Publica, IP principal, Aplicación, Versión, Fabricante, Tipo, Ruta y Comentario. El orden no importa y las demás columnas se ignoran.",
  "Antes de guardar se muestra una vista previa; si algo falla durante la carga, la tabla queda como estaba.",
];

export default function Upload() {
  return (
    <div className="space-y-6 pb-10">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <p className="text-sm font-semibold text-rose-600">Activos expuestos</p>
          <h1 className="mt-1 text-3xl font-bold text-slate-900">Upload</h1>
          <p className="mt-2 text-sm text-slate-500">Carga de equipos y aplicaciones desde Excel o CSV.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Link to="/activos-expuestos/inventario"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
            <Server size={17} /> Ir al inventario
          </Link>
          <Link to="/activos-expuestos/historial"
            className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-4 py-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">
            <History size={17} /> Historial de cambios
          </Link>
        </div>
      </div>

      <ul className="list-disc space-y-1 rounded-2xl border border-slate-200 bg-white p-5 pl-10 text-sm text-slate-600 shadow-sm">
        {REGLAS.map((r) => <li key={r}>{r}</li>)}
      </ul>

      <CargaArchivo />
    </div>
  );
}
