import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, CheckCircle2, Clock, FolderOpen, Hourglass, Inbox, ListChecks, Timer } from "lucide-react";

import DashboardGraficos from "../../components/TacCheckpoint/DashboardGraficos";
import ExportButtons from "../../components/TacCheckpoint/ExportButtons";
import { ErrorBox, EstadoBadge, Kpi, SlaBadge, dias, fecha } from "../../components/TacCheckpoint/ui";
import { getDashboard } from "../../services/tacCheckpoint/tacCheckpointApi";

// "filtro" abre la pantalla Casos ya filtrada (null = sin enlace).
const KPIS = [
  { key: "total", title: "Total de casos", icon: ListChecks, color: "bg-slate-700", filtro: {} },
  { key: "abiertos", title: "Casos abiertos", hint: "Sin atender + en atención", icon: FolderOpen, color: "bg-blue-600", filtro: { estado: "ABIERTOS" } },
  { key: "sin_atender", title: "Sin atender", hint: "El TAC aún no responde", icon: Inbox, color: "bg-red-600", filtro: { estado: "SIN_ATENDER" } },
  { key: "en_atencion", title: "En atención", icon: Clock, color: "bg-amber-500", filtro: { estado: "EN_ATENCION" } },
  { key: "cerrados", title: "Casos cerrados", icon: CheckCircle2, color: "bg-emerald-600", filtro: { estado: "CERRADO" } },
  { key: "promedio_atencion", title: "Promedio de atención", hint: "Días de los casos cerrados", icon: Timer, color: "bg-violet-600", fmt: dias, filtro: null },
  { key: "promedio_abiertos", title: "Promedio de días abiertos", hint: "Casos aún sin cerrar", icon: Hourglass, color: "bg-cyan-600", fmt: dias, filtro: null },
  { key: "sin_evidencia", title: "Casos sin evidencia", hint: "Sin correos ni archivos adjuntos", icon: AlertTriangle, color: "bg-orange-500", filtro: { evidencia: "sin" } },
];

export default function Dashboard() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getDashboard().then(setData).catch((err) => setError(err.message));
  }, []);

  const abrir = (filtro) => {
    const query = new URLSearchParams(filtro).toString();
    navigate(`/tac-checkpoint/casos${query ? `?${query}` : ""}`);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Dashboard general</h1>
          <p className="text-sm text-slate-500">Requerimientos subidos al TAC de Check Point: tiempos abiertos, avance y evidencias.</p>
        </div>
        <ExportButtons onError={setError} />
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
                    <th className="py-2 pr-3">Requerimiento</th><th className="py-2 pr-3">Descripción</th>
                    <th className="py-2 pr-3">Ingreso</th><th className="py-2 pr-3">SLA de atención</th>
                    <th className="py-2 pr-3">Estado</th><th className="py-2">Solicitante</th>
                  </tr>
                </thead>
                <tbody>
                  {data.mas_antiguos.map((c) => (
                    <tr key={c.id} className="cursor-pointer border-b border-slate-100 hover:bg-slate-50"
                      onClick={() => navigate(`/tac-checkpoint/casos?caso=${c.id}`)}>
                      <td className="py-2 pr-3 font-semibold text-slate-900">{c.numero_requerimiento}</td>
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
