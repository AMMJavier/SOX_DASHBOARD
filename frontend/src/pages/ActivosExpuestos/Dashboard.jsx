import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AppWindow,
  CheckCircle2,
  Globe,
  PowerOff,
  Server,
  ShieldCheck,
  ShieldOff,
  XCircle,
} from "lucide-react";

import ActivosTable from "../../components/ActivosExpuestos/ActivosTable";
import DashboardGraficos from "../../components/ActivosExpuestos/DashboardGraficos";
import { ErrorBox, Kpi, Select } from "../../components/ActivosExpuestos/ui";
import { getGraficos, getResumen, getServidoresYDominios } from "../../services/activosExpuestos/activosExpuestosApi";

const PENDIENTE = "Pendiente: la tabla aún no tiene este dato";

// Etiquetas de la vista Resumen. "filter" abre el inventario ya filtrado (null = sin enlace).
const SUMMARY_KPIS = [
  { key: "total", title: "Total de activos expuestos", hint: "Equipos distintos", icon: Server, color: "bg-rose-600", filter: {} },
  { key: "dominios", title: "Dominios", hint: "Dominios distintos publicados", icon: Globe, color: "bg-indigo-600", filter: null },
  { key: "aplicaciones", title: "Aplicaciones", hint: "Registros en la tabla", icon: AppWindow, color: "bg-violet-600", filter: {} },
  { key: "vigentes", title: "Activos vigentes", hint: PENDIENTE, icon: CheckCircle2, color: "bg-emerald-600", filter: null },
  { key: "no_vigentes", title: "Activos no vigentes", hint: PENDIENTE, icon: XCircle, color: "bg-orange-500", filter: null },
  { key: "apagados", title: "Activos apagados", hint: PENDIENTE, icon: PowerOff, color: "bg-slate-600", filter: null },
  { key: "con_waf", title: "Activos con WAF", icon: ShieldCheck, color: "bg-cyan-600", filter: { waf: "con" } },
  { key: "sin_waf", title: "Activos sin WAF", icon: ShieldOff, color: "bg-red-600", filter: { waf: "sin" } },
];

const VIEWS = [
  { id: "summary", label: "Resumen" },
  { id: "servers", label: "Servidores y dominios" },
];

const SERVER_COLUMNS = ["equipo", "dominio", "ip_waf", "ip_publica", "ip_principal", "aplicaciones", "waf", "comentario"];

function SummaryView() {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [graficos, setGraficos] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    getResumen().then(setData).catch((err) => setError(err.message));
    getGraficos().then(setGraficos).catch((err) => setError(err.message));
  }, []);

  const openInventory = (filter) => {
    const query = new URLSearchParams(filter).toString();
    navigate(`/activos-expuestos/inventario${query ? `?${query}` : ""}`);
  };

  return (
    <div className="space-y-6">
      <ErrorBox message={error} />
      <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-4">
        {SUMMARY_KPIS.map(({ filter, ...kpi }) => (
          <Kpi
            key={kpi.key}
            {...kpi}
            value={data?.kpis?.[kpi.key]}
            onClick={filter ? () => openInventory(filter) : undefined}
          />
        ))}
      </div>
      {!error && <DashboardGraficos data={graficos} />}
    </div>
  );
}

function ServersView() {
  const [equipo, setEquipo] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    getServidoresYDominios({ equipo })
      .then((r) => { setData(r); setError(""); })
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, [equipo]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <div className="space-y-5">
      <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
        <Kpi title="Total de servidores" icon={Server} color="bg-rose-600" value={data?.totales?.servidores} />
        <Kpi title="Total de dominios" icon={Globe} color="bg-indigo-600" value={data?.totales?.dominios} />
      </div>

      <div className="flex flex-wrap gap-4 rounded-2xl border border-slate-200 bg-white p-4">
        <Select label="Equipo" value={equipo} onChange={setEquipo} options={data?.opciones?.equipo || []} />
        <label className="flex min-w-48 flex-1 flex-col gap-1 text-xs font-bold text-slate-400">
          Responsable técnico
          <select disabled className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-normal">
            <option>{PENDIENTE}</option>
          </select>
        </label>
        <label className="flex min-w-48 flex-1 flex-col gap-1 text-xs font-bold text-slate-400">
          Responsable de la aplicación
          <select disabled className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-normal">
            <option>{PENDIENTE}</option>
          </select>
        </label>
      </div>

      <ErrorBox message={error} />
      <ActivosTable
        items={data?.items || []}
        columns={SERVER_COLUMNS}
        loading={loading}
        rowKey="equipo"
        emptyMessage="No hay equipos en aplicaciones_expuestas_activos."
      />
    </div>
  );
}

export default function Dashboard() {
  const [view, setView] = useState("summary");

  return (
    <div>
      <h1 className="text-3xl font-bold text-slate-900">Dashboard de activos expuestos</h1>
      <p className="mt-1 text-slate-500">Equipos, dominios y aplicaciones publicados, y su cobertura WAF.</p>

      <div className="mt-6 inline-flex rounded-xl border border-slate-200 bg-white p-1">
        {VIEWS.map((v) => (
          <button
            key={v.id}
            type="button"
            onClick={() => setView(v.id)}
            className={`rounded-lg px-4 py-2 text-sm font-bold transition ${
              view === v.id ? "bg-rose-600 text-white" : "text-slate-600 hover:bg-slate-100"
            }`}
          >
            {v.label}
          </button>
        ))}
      </div>

      <div className="mt-6">{view === "summary" ? <SummaryView /> : <ServersView />}</div>
    </div>
  );
}
