import { useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Clock, FolderOpen, Hourglass, Inbox, ListChecks, Timer } from "lucide-react";

import DashboardGraficos from "../../components/TacCheckpoint/DashboardGraficos";
import ExportButtons from "../../components/TacCheckpoint/ExportButtons";
import { ENTIDADES, ORDEN_ENTIDADES } from "../../components/TacCheckpoint/campos";
import { ErrorBox, EstadoBadge, Kpi, SlaBadge, dias, fecha } from "../../components/TacCheckpoint/ui";
import { getDashboard } from "../../services/tacCheckpoint/tacCheckpointApi";

// "filtro" abre la pantalla Casos ya filtrada (null = sin enlace).
const KPIS = [
  { key: "total", title: "Total de casos", icon: ListChecks, color: "bg-slate-700", filtro: {} },
  { key: "abiertos", title: "Casos abiertos", hint: "Sin atender + en atención", icon: FolderOpen, color: "bg-blue-600", filtro: { estado: "ABIERTOS" } },
  { key: "sin_atender", title: "Sin atender", hint: "La entidad aún no responde", icon: Inbox, color: "bg-red-600", filtro: { estado: "SIN_ATENDER" } },
  { key: "en_atencion", title: "En atención", icon: Clock, color: "bg-amber-500", filtro: { estado: "EN_ATENCION" } },
  { key: "cerrados", title: "Casos cerrados", icon: CheckCircle2, color: "bg-emerald-600", filtro: { estado: "CERRADO" } },
  { key: "promedio_atencion", title: "Promedio de atención", hint: "Días de los casos cerrados", icon: Timer, color: "bg-violet-600", fmt: dias, filtro: null },
  { key: "promedio_abiertos", title: "Promedio de días abiertos", hint: "Casos aún sin cerrar", icon: Hourglass, color: "bg-cyan-600", fmt: dias, filtro: null },
  { key: "sin_evidencia", title: "Casos sin evidencia", hint: "Sin correos ni archivos adjuntos", icon: AlertTriangle, color: "bg-orange-500", filtro: { evidencia: "sin" } },
];

export default function Dashboard() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const entidad = ENTIDADES[searchParams.get("entidad")] ? searchParams.get("entidad") : "";
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let vigente = true;
    getDashboard(entidad)
      .then((d) => { if (vigente) { setData(d); setError(""); } })
      .catch((err) => { if (vigente) setError(err.message); });
    return () => { vigente = false; };
  }, [entidad]);

  const cambiarEntidad = (valor) => {
    setData(null);
    setSearchParams(valor ? { entidad: valor } : {}, { replace: true });
  };

  const abrir = (filtro) => {
    const query = new URLSearchParams({ ...(entidad ? { entidad } : {}), ...filtro }).toString();
    navigate(`/tac-checkpoint/casos${query ? `?${query}` : ""}`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Dashboard general</h1>
          <p className="text-sm text-slate-500">
            Requerimientos escalados {entidad === "EBTEL" ? "a Ebtel" : entidad ? "al TAC de Check Point" : "a Check Point y Ebtel"}:
            tiempos abiertos, avance y evidencias.
          </p>
        </div>
        <div className="flex flex-wrap items-end gap-3">
          <label className="text-xs font-bold text-slate-600">
            Entidad
            <select value={entidad} onChange={(e) => cambiarEntidad(e.target.value)}
              className="mt-1 block h-10 w-44 rounded-lg border border-slate-300 bg-white px-3 text-sm font-normal text-slate-800">
              <option value="">Todas</option>
              {ORDEN_ENTIDADES.map((e) => <option key={e} value={e}>{ENTIDADES[e].label}</option>)}
            </select>
          </label>
          <ExportButtons entidad={entidad} filtros={entidad ? { entidad } : {}}
            filtrosTexto={entidad ? `Entidad: ${ENTIDADES[entidad].label}` : ""} onError={setError} />
        </div>
      </div>

      <ErrorBox message={error} />

      <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-4">
        {KPIS.map(({ filtro, fmt, ...kpi }) => {
          const v = data?.kpis?.[kpi.key];
          return (
            <Kpi key={kpi.key} {...kpi} value={data ? (fmt ? fmt(v) : v) : undefined}
              onClick={filtro ? () => abrir(filtro) : undefined} />
          );
        })}
      </div>

      {!entidad && data?.por_entidad?.length > 0 && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {data.por_entidad.map((e) => (
            <button key={e.entidad} type="button" onClick={() => cambiarEntidad(e.entidad)}
              className="flex items-center justify-between gap-4 rounded-2xl border border-slate-200 bg-white p-4 text-left shadow-sm hover:border-slate-300 hover:bg-slate-50">
              <div>
                <span className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${ENTIDADES[e.entidad]?.badge || ""}`}>{e.label}</span>
                <p className="mt-2 text-sm text-slate-600">
                  <b className="text-slate-900">{e.total}</b> casos · {e.sin_atender} sin atender · {e.en_atencion} en atención · {e.cerrados} cerrados
                </p>
              </div>
              <span className="text-xs font-semibold text-slate-500">Ver solo {e.label} →</span>
            </button>
          ))}
        </div>
      )}

      {!error && <DashboardGraficos data={data} />}

      {data && (
        <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
          <h3 className="mb-3 font-bold text-slate-900">Casos abiertos con más días de atención</h3>
          {data.mas_antiguos.length === 0 ? (
            <p className="text-sm text-slate-400">No hay casos abiertos.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase text-slate-500">
                    <th className="py-2 pr-3">Requerimiento</th>
                    {!entidad && <th className="py-2 pr-3">Entidad</th>}
                    <th className="py-2 pr-3">Descripción</th>
                    <th className="py-2 pr-3">Ingreso</th><th className="py-2 pr-3">SLA de atención</th>
                    <th className="py-2 pr-3">Estado</th><th className="py-2">Solicitante</th>
                  </tr>
                </thead>
                <tbody>
                  {data.mas_antiguos.map((c) => (
                    <tr key={c.id} className="cursor-pointer border-b border-slate-100 hover:bg-slate-50"
                      onClick={() => navigate(`/tac-checkpoint/casos?caso=${c.id}`)}>
                      <td className="py-2 pr-3 font-semibold text-slate-900">{c.numero_requerimiento}</td>
                      {!entidad && <td className="py-2 pr-3">{ENTIDADES[c.entidad]?.label || c.entidad}</td>}
                      <td className="max-w-md truncate py-2 pr-3 text-slate-600" title={c.descripcion || ""}>{c.descripcion || "—"}</td>
                      <td className="py-2 pr-3">{fecha(c.fecha_ingreso)}</td>
                      <td className="py-2 pr-3"><SlaBadge dias={c.sla_dias} abierto /></td>
                      <td className="py-2 pr-3"><EstadoBadge estado={c.estado} /></td>
                      <td className="py-2">{c.solicitante || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
