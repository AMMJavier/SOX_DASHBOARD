import { AlertTriangle, ArrowRight } from "lucide-react";

const fmt = (n) => Number(n ?? 0).toLocaleString("es-EC");
const CAMPOS = { dominio: "Dominio", ip_waf: "IP WAF", ip_publica: "IP pública", ip_principal: "IP principal" };

function Seccion({ title, total, tone, children }) {
  if (!total) return null;
  return (
    <details className={`rounded-xl border p-3 text-sm ${tone}`}>
      <summary className="cursor-pointer font-semibold">{title} ({fmt(total)})</summary>
      <div className="mt-2 max-h-72 overflow-auto rounded-lg bg-white p-2 text-xs text-slate-700">{children}</div>
    </details>
  );
}

function Equipos({ items }) {
  return (
    <ul className="columns-1 gap-6 sm:columns-2">
      {items.map((e) => (
        <li key={e.equipo} className="break-inside-avoid break-words py-0.5">
          <span className="font-semibold">{e.equipo}</span>{e.ip ? ` · ${e.ip}` : ""} · {fmt(e.filas)} aplicación(es)
        </li>
      ))}
    </ul>
  );
}

const Dato = ({ value }) => (value ? <span className="break-words">{value}</span> : <span className="text-slate-400">vacío</span>);

/** Qué cambia al reemplazar el inventario con un archivo (respuesta de POST /cargas/reemplazar). */
export default function ResumenReemplazo({ r }) {
  const menos = r.equipos_antes > 0 && r.filas_despues < r.filas_antes * 0.7;
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        {[
          ["Equipos", r.equipos_antes, r.equipos_despues],
          ["Aplicaciones", r.filas_antes, r.filas_despues],
        ].map(([label, antes, despues]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">{label}: antes y después</p>
            <p className="flex flex-wrap items-center gap-2 text-xl font-bold text-slate-900">
              <span className="text-slate-400">{fmt(antes)}</span><ArrowRight size={16} className="text-slate-400" />{fmt(despues)}
            </p>
          </div>
        ))}
        {[["Cambian de nombre", r.renombrados.length, "text-amber-700"], ["Se quitan", r.retirados.length, "text-red-700"]].map(([label, n, color]) => (
          <div key={label} className="rounded-xl border border-slate-200 bg-slate-50 p-3">
            <p className="text-xs text-slate-500">{label}</p>
            <p className={`text-xl font-bold ${color}`}>{fmt(n)}</p>
          </div>
        ))}
      </div>

      <p className="text-xs text-slate-600">
        {r.formato === "csv" ? `CSV · delimitador ${r.delimitador} · ${r.codificacion}` : `Excel · hoja "${r.hoja}"`}
        {r.columnas_ignoradas.length > 0 && ` · columnas ignoradas: ${r.columnas_ignoradas.join(", ")}`}
        {r.filas_sin_equipo > 0 && ` · ${fmt(r.filas_sin_equipo)} filas sin Equipo descartadas`}
        {r.filas_repetidas > 0 && ` · ${fmt(r.filas_repetidas)} filas repetidas se ingresan una sola vez`}
        {r.comentarios_conservados > 0 && ` · se conservan ${fmt(r.comentarios_conservados)} comentario(s)`}
      </p>

      {(menos || r.comentarios_perdidos > 0) && (
        <div className="flex items-start gap-2 rounded-xl border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900">
          <AlertTriangle size={16} className="mt-0.5 shrink-0" />
          <div>
            {menos && <p>El archivo trae muchas menos aplicaciones que el inventario actual. Revise que esté completo.</p>}
            {r.comentarios_perdidos > 0 && <p>{fmt(r.comentarios_perdidos)} comentario(s) se pierden porque su aplicación ya no viene en el archivo.</p>}
          </div>
        </div>
      )}

      <Seccion title="Equipos que cambian de nombre" total={r.renombrados.length} tone="border-amber-200 bg-amber-50 text-amber-900">
        <ul>
          {r.renombrados.map((e) => (
            <li key={e.despues} className="break-words py-0.5">
              {e.antes} → <span className="font-semibold">{e.despues}</span>{e.ip ? ` · ${e.ip}` : ""} · {fmt(e.filas)} aplicación(es)
            </li>
          ))}
        </ul>
      </Seccion>
      <Seccion title="Cambios de dominio, WAF o IP" total={r.cambios_red.length} tone="border-amber-200 bg-amber-50 text-amber-900">
        <table className="w-full min-w-[620px] table-fixed text-left">
          <thead>
            <tr className="text-slate-500">
              <th className="w-1/4 p-1">Equipo</th><th className="w-24 p-1">Dato</th><th className="p-1">Ahora</th><th className="p-1">Según el archivo</th>
            </tr>
          </thead>
          <tbody>
            {r.cambios_red.map((c) => (
              <tr key={`${c.equipo}|${c.campo}`} className="border-t border-slate-100 align-top">
                <td className="break-words p-1 font-semibold">{c.equipo}</td>
                <td className="p-1">{CAMPOS[c.campo] ?? c.campo}</td>
                <td className="p-1"><Dato value={c.antes} /></td>
                <td className="p-1 font-semibold"><Dato value={c.despues} /></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Seccion>
      <Seccion title="Equipos nuevos" total={r.nuevos.length} tone="border-emerald-200 bg-emerald-50 text-emerald-900">
        <Equipos items={r.nuevos} />
      </Seccion>
      <Seccion title="Equipos que se quitan porque no vienen en el archivo" total={r.retirados.length} tone="border-red-200 bg-red-50 text-red-900">
        <Equipos items={r.retirados} />
      </Seccion>
    </div>
  );
}
