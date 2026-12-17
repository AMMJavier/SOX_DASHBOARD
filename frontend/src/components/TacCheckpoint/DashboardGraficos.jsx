import { useState } from "react";
import { BarChart3, Table2 } from "lucide-react";
import {
  Bar, BarChart, CartesianGrid, Cell, Legend, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";

import { ESTADOS } from "./ui";

// Paleta validada (scripts/validate_palette.js): ingresados azul, cerrados aqua; estados rojo/ámbar/aqua.
const AZUL = "#257de0";
const AQUA = "#00b894";
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const AXIS = { fontSize: 12, fill: "#64748b" };
const mesLabel = (m) => { const [y, mm] = String(m).split("-"); return `${MESES[Number(mm) - 1] ?? mm} ${String(y).slice(2)}`; };
const ANT_COLOR = ["#00b894", "#00b894", "#f2a600", "#ec4647", "#ec4647"];

function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      {label !== undefined && <p className="mb-1 font-bold text-slate-800">{label}</p>}
      {payload.map((p) => (
        <p key={p.dataKey ?? p.name} className="flex items-center gap-2 text-slate-600">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: p.payload?.fill || p.color }} />
          {p.name}: <span className="font-semibold text-slate-900">{p.value}</span>
        </p>
      ))}
    </div>
  );
}

// Tarjeta de gráfico con vista de tabla alternativa (lectura exacta y accesibilidad).
function ChartCard({ title, subtitle, columns, rows, empty, className = "", children }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <div className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-sm ${className}`}>
      <div className="mb-3 flex items-start justify-between gap-3">
        <div>
          <h3 className="font-bold text-slate-900">{title}</h3>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        <button type="button" onClick={() => setAsTable((v) => !v)}
          className="flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs text-slate-600 hover:bg-slate-50"
          aria-label={asTable ? "Ver gráfico" : "Ver tabla"}>
          {asTable ? <BarChart3 size={14} /> : <Table2 size={14} />} {asTable ? "Gráfico" : "Tabla"}
        </button>
      </div>
      {empty ? (
        <p className="flex h-56 items-center justify-center text-sm text-slate-400">Sin datos todavía</p>
      ) : asTable ? (
        <table className="w-full text-sm">
          <thead><tr className="border-b text-left text-xs text-slate-500">{columns.map((c) => <th key={c} className="py-1.5">{c}</th>)}</tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r[0]} className="border-b border-slate-100">{r.map((v, i) => <td key={i} className="py-1.5">{v}</td>)}</tr>
          ))}</tbody>
        </table>
      ) : children}
    </div>
  );
}

export default function DashboardGraficos({ data }) {
  if (!data) return <p className="text-sm text-slate-400">Cargando gráficos…</p>;
  const estados = data.por_estado.map((e) => ({ name: e.label, value: e.casos, fill: ESTADOS[e.estado].hex }));
  const totalEstados = estados.reduce((s, e) => s + e.value, 0);
  const meses = data.por_mes.map((m) => ({ ...m, label: mesLabel(m.mes) }));
  const ant = data.antiguedad_abiertos.map((a, i) => ({ ...a, fill: ANT_COLOR[i] }));
  const sol = data.por_solicitante;

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-3">
      <ChartCard title="Estado de los casos" subtitle="Distribución actual" empty={!totalEstados}
        columns={["Estado", "Casos"]} rows={estados.map((e) => [e.name, e.value])}>
        <div className="relative h-64">
          <ResponsiveContainer>
            <PieChart>
              <Pie data={estados} dataKey="value" nameKey="name" innerRadius="58%" outerRadius="85%"
                paddingAngle={1} stroke="#fff" strokeWidth={2}>
                {estados.map((e) => <Cell key={e.name} fill={e.fill} />)}
              </Pie>
              <Tooltip content={<ChartTooltip />} />
              <Legend formatter={(v, entry) => <span className="text-xs text-slate-700">{v}: {entry.payload.value}</span>} />
            </PieChart>
          </ResponsiveContainer>
          <div className="pointer-events-none absolute inset-x-0 top-[38%] text-center">
            <p className="text-2xl font-bold text-slate-900">{totalEstados}</p>
            <p className="text-xs text-slate-500">casos</p>
          </div>
        </div>
      </ChartCard>

      <ChartCard title="Ingresados vs. cerrados por mes" subtitle="Últimos 12 meses" className="xl:col-span-2"
        empty={!meses.some((m) => m.ingresados || m.cerrados)}
        columns={["Mes", "Ingresados", "Cerrados", "Promedio de atención (días)"]}
        rows={meses.map((m) => [m.label, m.ingresados, m.cerrados, m.promedio_atencion ?? "—"])}>
        <div className="h-64">
          <ResponsiveContainer>
            <BarChart data={meses} barGap={2} margin={{ top: 8, right: 8, left: -18, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke="#eef2f6" />
              <XAxis dataKey="label" tick={AXIS} tickLine={false} axisLine={{ stroke: "#cbd5e1" }} />
              <YAxis allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "#f1f5f9" }} />
              <Legend formatter={(v) => <span className="text-xs text-slate-700">{v}</span>} />
              <Bar dataKey="ingresados" name="Ingresados" fill={AZUL} radius={[4, 4, 0, 0]} maxBarSize={18} />
              <Bar dataKey="cerrados" name="Cerrados" fill={AQUA} radius={[4, 4, 0, 0]} maxBarSize={18} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </ChartCard>

      <ChartCard title="Antigüedad de los casos abiertos" subtitle="Días que llevan sin cerrarse"
        empty={!ant.some((a) => a.casos)} columns={["Rango", "Casos"]} rows={ant.map((a) => [a.rango, a.casos])}>
        <div className="h-64">
          <ResponsiveContainer>
            <BarChart data={ant} layout="vertical" margin={{ top: 4, right: 24, left: 8, bottom: 0 }}>
              <CartesianGrid horizontal={false} stroke="#eef2f6" />
              <XAxis type="number" allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
              <YAxis type="category" dataKey="rango" width={92} tick={AXIS} tickLine={false} axisLine={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "#f1f5f9" }} />
              <Bar dataKey="casos" name="Casos" radius={[0, 4, 4, 0]} maxBarSize={20}
                label={{ position: "right", fontSize: 12, fill: "#0f172a" }}>
                {ant.map((a) => <Cell key={a.rango} fill={a.fill} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </div>
      </ChartCard>

      <ChartCard title="Casos por solicitante" subtitle="Los 8 con más casos" className="xl:col-span-2"
        empty={!sol.length} columns={["Solicitante", "Abiertos", "Cerrados", "Total"]}
        rows={sol.map((s) => [s.solicitante, s.abiertos, s.cerrados, s.total])}>
        <div className="h-64">
          <ResponsiveContainer>
            <BarChart data={sol} layout="vertical" margin={{ top: 4, right: 16, left: 8, bottom: 0 }}>
              <CartesianGrid horizontal={false} stroke="#eef2f6" />
              <XAxis type="number" allowDecimals={false} tick={AXIS} tickLine={false} axisLine={false} />
              <YAxis type="category" dataKey="solicitante" width={150} tick={AXIS} tickLine={false} axisLine={false} />
              <Tooltip content={<ChartTooltip />} cursor={{ fill: "#f1f5f9" }} />
              <Legend formatter={(v) => <span className="text-xs text-slate-700">{v}</span>} />
              <Bar dataKey="abiertos" name="Abiertos" stackId="s" fill={AZUL} maxBarSize={20} stroke="#fff" strokeWidth={1} />
              <Bar dataKey="cerrados" name="Cerrados" stackId="s" fill={AQUA} radius={[0, 4, 4, 0]} maxBarSize={20} stroke="#fff" strokeWidth={1} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </ChartCard>
    </div>
  );
}
