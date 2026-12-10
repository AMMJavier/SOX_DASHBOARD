import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { BarChart3, Table2 } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import { ESTADOS_CVE, ORDEN_ESTADOS } from "./cveEstados";

// Paleta categórica validada (orden fijo, nunca se cicla). Con/sin WAF: azul y rojo.
const C = { azul: "#257de0", naranja: "#f47230", aqua: "#00b894", amarillo: "#f2a600", rojo: "#ec4647", gris: "#94a3b8" };
const WAF = { con: C.azul, sin: C.rojo };
// Semáforo de CVEs: mismos tonos que las etiquetas de la pestaña CVEs (texto + color, nunca solo color).
const ESTADO_HEX = Object.fromEntries(Object.entries(ESTADOS_CVE).map(([k, x]) => [k, x.hex]));
const OPERACIONES = [
  { key: "CARGA", label: "Carga", color: C.azul },
  { key: "CREACION", label: "Creación", color: C.naranja },
  { key: "EDICION", label: "Edición", color: C.aqua },
  { key: "ELIMINACION", label: "Eliminación", color: C.amarillo },
];
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const AXIS = { fontSize: 12, fill: "#64748b" };
const num = (v) => Number(v || 0).toLocaleString("es");
const mesLabel = (m) => { const [y, mm] = String(m).split("-"); return `${MESES[Number(mm) - 1] ?? mm} ${y}`; };
const pct = (part, total) => (total ? `${Math.round((part / total) * 100)}%` : "0%");
const datum = (d) => d?.payload ?? d;

function ChartTooltip({ active, payload, label, render }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-lg">
      {render ? render(payload[0].payload, payload) : (
        <>
          <p className="mb-1 font-bold text-slate-800">{label}</p>
          {payload.map((p) => (
            <p key={p.dataKey} className="flex items-center gap-2 text-slate-600">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: p.color }} />
              {p.name}: <span className="font-semibold text-slate-900">{num(p.value)}</span>
            </p>
          ))}
        </>
      )}
    </div>
  );
}

// Tarjeta de gráfico con vista de tabla alternativa (accesibilidad y lectura exacta).
function ChartCard({ title, subtitle, table, height = 280, empty, hint, actions, raw, className = "", children }) {
  const [asTable, setAsTable] = useState(false);
  return (
    <section className={`rounded-2xl border border-slate-200 bg-white p-5 shadow-sm ${className}`}>
      <div className="mb-4 flex items-start justify-between gap-3">
        <div>
          <h2 className="font-bold text-slate-900">{title}</h2>
          {subtitle && <p className="text-xs text-slate-500">{subtitle}</p>}
        </div>
        <div className="flex shrink-0 items-center gap-2">
        {actions}
        {!empty && table && (
          <button
            type="button"
            onClick={() => setAsTable((v) => !v)}
            className="inline-flex shrink-0 items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs font-semibold text-slate-600 hover:bg-slate-50"
          >
            {asTable ? <><BarChart3 size={14} /> Gráfico</> : <><Table2 size={14} /> Tabla</>}
          </button>
        )}
        </div>
      </div>
      {empty ? (
        <div className="flex flex-col items-center justify-center rounded-xl bg-slate-50 text-center text-sm text-slate-400" style={{ height }}>
          <BarChart3 className="mb-2 h-8 w-8 text-slate-300" />
          {empty}
        </div>
      ) : asTable ? (
        <div className="overflow-auto" style={{ maxHeight: height }}>
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-white text-left text-xs text-slate-500">
              <tr>{table.columns.map((c, i) => <th key={c} className={`border-b border-slate-200 py-2 ${i ? "text-right" : ""}`}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {table.rows.map((r, i) => (
                <tr key={i} className="border-b border-slate-100">
                  {r.map((v, j) => <td key={j} className={`py-1.5 ${j ? "text-right tabular-nums" : "text-slate-700"}`}>{j && typeof v === "number" ? num(v) : v}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div style={{ height }}>
          {raw ? children : <ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer>}
        </div>
      )}
      {hint && !empty && <p className="mt-2 text-xs text-slate-400">{hint}</p>}
    </section>
  );
}

const NIVELES_WAF = { Equipos: "Equipos", Dominios: "Dominios", Aplicaciones: "Aplicaciones" };

// Gráfico de pastel (dona) al estilo del dashboard de Assets: valor central y leyenda con cantidades.
function Donut({ data, total, centro, centroLabel, unidad, onClick }) {
  return (
    <div className="relative h-full w-full [&_*:focus]:outline-none">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={data}
            dataKey="total"
            nameKey="nombre"
            cx="50%"
            cy="45%"
            innerRadius={75}
            outerRadius={105}
            paddingAngle={data.length > 1 ? 3 : 0}
            stroke="none"
            style={onClick ? { cursor: "pointer" } : undefined}
            onClick={onClick ? (d) => onClick(datum(d)) : undefined}
          >
            {data.map((e) => <Cell key={e.nombre} fill={e.color} />)}
          </Pie>
          <Tooltip content={<ChartTooltip render={(r) => (
            <p className="font-semibold text-slate-800">
              {r.nombre}: {num(r.total)} {unidad} ({pct(r.total, total)})
            </p>
          )} />} />
          <Legend verticalAlign="bottom" formatter={(value) => {
            const item = data.find((e) => e.nombre === value);
            return <span className="text-xs text-slate-600">{value} ({num(item?.total)})</span>;
          }} />
        </PieChart>
      </ResponsiveContainer>
      <div className="pointer-events-none absolute left-1/2 top-[45%] -translate-x-1/2 -translate-y-1/2 text-center">
        <p className="text-3xl font-bold text-slate-900">{centro}</p>
        <p className="text-xs text-slate-500">{centroLabel}</p>
      </div>
    </div>
  );
}

// Leyenda fija: el color de cada barra indica si el equipo tiene WAF.
function WafLegend() {
  return (
    <div className="flex justify-center gap-4 pt-2 text-xs text-slate-600">
      {[["Con WAF", WAF.con], ["Sin WAF", WAF.sin]].map(([label, color]) => (
        <span key={label} className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: color }} /> {label}
        </span>
      ))}
    </div>
  );
}

function LegendText(value) {
  return <span className="text-xs text-slate-600">{value}</span>;
}

export default function DashboardGraficos({ data }) {
  const navigate = useNavigate();
  const [nivelWaf, setNivelWaf] = useState("Equipos");
  const go = (path, params) => {
    const q = new URLSearchParams(params).toString();
    navigate(`/activos-expuestos/${path}${q ? `?${q}` : ""}`);
  };

  if (!data) {
    return <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-400">Cargando gráficos…</div>;
  }

  const cobertura = data.cobertura_waf || [];
  const wafSel = cobertura.find((r) => r.nombre === nivelWaf);
  const wafTotal = (wafSel?.con_waf || 0) + (wafSel?.sin_waf || 0);
  const wafData = [
    { nombre: "Con WAF", total: wafSel?.con_waf || 0, color: WAF.con, waf: "con" },
    { nombre: "Sin WAF", total: wafSel?.sin_waf || 0, color: WAF.sin, waf: "sin" },
  ];
  const equipos = data.aplicaciones_por_equipo || [];
  const tipos = data.tipos || [];
  const fabricantes = data.fabricantes || [];
  const actividad = (data.actividad || []).map((m) => ({ ...m, label: mesLabel(m.mes) }));
  const cves = data.cves;
  const estados = cves
    ? ORDEN_ESTADOS.map((k) => ({ key: k, nombre: ESTADOS_CVE[k].label, total: cves.por_estado?.[k] || 0 }))
    : [];
  const totalCves = estados.reduce((s, e) => s + e.total, 0);
  const criticidad = cves?.por_criticidad || [];
  const afectados = cves?.equipos_afectados || [];
  const operacionesUsadas = OPERACIONES.filter((o) => actividad.some((m) => m[o.key]));
  const clickable = { cursor: "pointer" };

  return (
    <div className="grid grid-cols-1 gap-5 xl:grid-cols-2">
      <ChartCard
        title="Cobertura WAF"
        subtitle={`${NIVELES_WAF[nivelWaf]} con y sin WAF`}
        height={320}
        raw
        empty={!wafTotal && "Sin datos en el inventario."}
        hint={nivelWaf === "Dominios" ? "" : "Clic en un segmento para abrir el inventario filtrado."}
        actions={(
          <div className="inline-flex rounded-lg border border-slate-200 p-0.5">
            {Object.keys(NIVELES_WAF).map((n) => (
              <button key={n} type="button" onClick={() => setNivelWaf(n)}
                className={`rounded-md px-2 py-0.5 text-xs font-semibold ${nivelWaf === n ? "bg-rose-600 text-white" : "text-slate-600 hover:bg-slate-100"}`}>
                {n}
              </button>
            ))}
          </div>
        )}
        table={{
          columns: ["Nivel", "Con WAF", "Sin WAF", "% con WAF"],
          rows: cobertura.map((r) => [r.nombre, r.con_waf, r.sin_waf, pct(r.con_waf, r.con_waf + r.sin_waf)]),
        }}
      >
        <Donut
          data={wafData}
          total={wafTotal}
          centro={pct(wafSel?.con_waf || 0, wafTotal)}
          centroLabel="Con WAF"
          unidad={NIVELES_WAF[nivelWaf].toLowerCase()}
          onClick={nivelWaf === "Dominios" ? undefined : (d) => go("inventario", { waf: d.waf })}
        />
      </ChartCard>

      <ChartCard
        title="Semáforo de CVEs"
        subtitle="Alertas por estado: Pendiente, En validación, Mitigado temporalmente y Mitigado"
        height={320}
        raw
        empty={!cves ? "Las tablas de CVEs aún no existen en la base." : !totalCves && "Aún no se importaron CVEs."}
        hint="Clic en un segmento para abrir la pestaña CVEs filtrada por ese estado."
        table={{ columns: ["Estado", "Alertas", "%"], rows: estados.map((e) => [e.nombre, e.total, pct(e.total, totalCves)]) }}
      >
        <Donut
          data={estados.filter((e) => e.total).map((e) => ({ nombre: e.nombre, total: e.total, estado: e.key, color: ESTADO_HEX[e.key] }))}
          total={totalCves}
          centro={num(totalCves)}
          centroLabel="Alertas"
          unidad="alertas"
          onClick={(d) => go("cves", { estado: d.estado })}
        />
      </ChartCard>

      <ChartCard
        title="Aplicaciones por equipo"
        subtitle="Registros de aplicaciones instaladas en cada equipo expuesto"
        height={Math.max(260, equipos.length * 24 + 60)}
        empty={!equipos.length && "Sin equipos en el inventario."}
        hint="Clic en un equipo para ver sus aplicaciones en el inventario."
        table={{
          columns: ["Equipo", "Aplicaciones", "WAF"],
          rows: equipos.map((e) => [e.nombre, e.total, e.con_waf ? "Con WAF" : "Sin WAF"]),
        }}
      >
        <BarChart data={equipos} layout="vertical" margin={{ left: 8, right: 48 }} barCategoryGap={4}>
          <CartesianGrid horizontal={false} stroke="#e2e8f0" />
          <XAxis type="number" allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} tickFormatter={num} />
          <YAxis type="category" dataKey="nombre" tick={{ ...AXIS, fontSize: 11 }} width={140} interval={0} axisLine={false} tickLine={false} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={<ChartTooltip render={(r) => (
            <>
              <p className="font-bold text-slate-800">{r.nombre}</p>
              <p className="text-slate-600">Aplicaciones: <b className="text-slate-900">{num(r.total)}</b></p>
              <p className="text-slate-600">{r.con_waf ? "Con WAF" : "Sin WAF"} · {r.con_dominio ? "Con dominio" : "Sin dominio"}</p>
            </>
          )} />} />
          <Legend content={WafLegend} />
          <Bar dataKey="total" name="Aplicaciones" radius={[0, 4, 4, 0]} style={clickable} label={{ position: "right", fontSize: 11, fill: "#334155", formatter: num }}
            onClick={(d) => go("inventario", { equipo: datum(d).nombre })}>
            {equipos.map((e) => <Cell key={e.nombre} fill={e.con_waf ? WAF.con : WAF.sin} />)}
          </Bar>
        </BarChart>
      </ChartCard>

      <div className="grid grid-cols-1 gap-5">
        <ChartCard
          title="Aplicaciones por tipo"
          subtitle="Los 7 tipos más frecuentes; el resto se suma en «Otros»"
          height={260}
          empty={!tipos.length && "Sin datos de tipo."}
          hint="Clic en un tipo para filtrar el inventario."
          table={{ columns: ["Tipo", "Aplicaciones"], rows: tipos.map((t) => [t.nombre, t.total]) }}
        >
          <BarChart data={tipos} layout="vertical" margin={{ left: 8, right: 48 }} barCategoryGap={6}>
            <CartesianGrid horizontal={false} stroke="#e2e8f0" />
            <XAxis type="number" allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} tickFormatter={num} />
            <YAxis type="category" dataKey="nombre" tick={AXIS} width={130} interval={0} axisLine={false} tickLine={false} />
            <Tooltip cursor={{ fill: "#f1f5f9" }} content={<ChartTooltip />} />
            <Bar dataKey="total" name="Aplicaciones" radius={[0, 4, 4, 0]} style={clickable} label={{ position: "right", fontSize: 12, fill: "#334155", formatter: num }}
              onClick={(d) => { const t = datum(d); if (!t.otros && t.nombre !== "Sin tipo") go("inventario", { tipo: t.nombre }); }}>
              {tipos.map((t) => <Cell key={t.nombre} fill={t.otros ? C.gris : C.azul} />)}
            </Bar>
          </BarChart>
        </ChartCard>

        <ChartCard
          title="Fabricantes con más aplicaciones"
          subtitle="Top 10; el resto se suma en «Otros»"
          height={320}
          empty={!fabricantes.length && "Sin datos de fabricante."}
          hint="Clic en un fabricante para buscarlo en el inventario."
          table={{ columns: ["Fabricante", "Aplicaciones"], rows: fabricantes.map((f) => [f.nombre, f.total]) }}
        >
          <BarChart data={fabricantes} layout="vertical" margin={{ left: 8, right: 48 }} barCategoryGap={5}>
            <CartesianGrid horizontal={false} stroke="#e2e8f0" />
            <XAxis type="number" allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} tickFormatter={num} />
            <YAxis type="category" dataKey="nombre" tick={{ ...AXIS, fontSize: 11 }} width={150} interval={0} axisLine={false} tickLine={false} />
            <Tooltip cursor={{ fill: "#f1f5f9" }} content={<ChartTooltip />} />
            <Bar dataKey="total" name="Aplicaciones" radius={[0, 4, 4, 0]} style={clickable} label={{ position: "right", fontSize: 11, fill: "#334155", formatter: num }}
              onClick={(d) => { const f = datum(d); if (!f.otros && f.nombre !== "Sin fabricante") go("inventario", { q: f.nombre }); }}>
              {fabricantes.map((f) => <Cell key={f.nombre} fill={f.otros ? C.gris : C.azul} />)}
            </Bar>
          </BarChart>
        </ChartCard>
      </div>

      <ChartCard
        title="CVEs por criticidad"
        subtitle="Alertas registradas según la criticidad informada"
        height={240}
        empty={!cves ? "Las tablas de CVEs aún no existen en la base." : !criticidad.length && "Aún no se importaron CVEs."}
        hint="Clic en una barra para abrir la pestaña CVEs filtrada."
        table={{ columns: ["Criticidad", "Alertas"], rows: criticidad.map((c) => [c.nombre, c.total]) }}
      >
        <BarChart data={criticidad} margin={{ top: 20, left: -12, right: 8 }} barCategoryGap="30%">
          <CartesianGrid vertical={false} stroke="#e2e8f0" />
          <XAxis dataKey="nombre" tick={AXIS} axisLine={{ stroke: "#cbd5e1" }} tickLine={false} />
          <YAxis allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={<ChartTooltip />} />
          <Bar dataKey="total" name="Alertas" fill={C.azul} radius={[4, 4, 0, 0]} style={clickable} label={{ position: "top", fontSize: 12, fill: "#334155" }}
            onClick={(d) => { const c = datum(d); if (c.nombre !== "Sin dato") go("cves", { criticidad: c.nombre }); }} />
        </BarChart>
      </ChartCard>

      <ChartCard
        title="Equipos con más CVEs relacionados"
        subtitle="Top 10 por alertas distintas; en rojo, las pendientes"
        height={Math.max(240, afectados.length * 26 + 70)}
        empty={!cves ? "Las tablas de CVEs aún no existen en la base." : !afectados.length && "Ningún CVE tiene equipos relacionados."}
        hint="Clic en un equipo para verlo en el inventario."
        table={{ columns: ["Equipo", "CVEs", "Pendientes"], rows: afectados.map((a) => [a.nombre, a.total, a.en_riesgo]) }}
      >
        <BarChart
          data={afectados.map((a) => ({ ...a, otros_estados: a.total - a.en_riesgo }))}
          layout="vertical"
          margin={{ left: 8, right: 24 }}
          barCategoryGap={5}
        >
          <CartesianGrid horizontal={false} stroke="#e2e8f0" />
          <XAxis type="number" allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} />
          <YAxis type="category" dataKey="nombre" tick={{ ...AXIS, fontSize: 11 }} width={140} interval={0} axisLine={false} tickLine={false} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={<ChartTooltip render={(r) => (
            <>
              <p className="font-bold text-slate-800">{r.nombre}</p>
              <p className="text-slate-600">CVEs relacionados: <b className="text-slate-900">{r.total}</b></p>
              <p className="text-slate-600">Pendientes: <b className="text-slate-900">{r.en_riesgo}</b></p>
            </>
          )} />} />
          <Legend formatter={LegendText} />
          <Bar dataKey="en_riesgo" name="Pendientes" stackId="c" fill={ESTADO_HEX.PENDIENTE} stroke="#fff" strokeWidth={2} style={clickable}
            onClick={(d) => go("inventario", { equipo: datum(d).nombre })} />
          <Bar dataKey="otros_estados" name="Otros estados" stackId="c" fill={C.azul} stroke="#fff" strokeWidth={2} radius={[0, 4, 4, 0]} style={clickable}
            onClick={(d) => go("inventario", { equipo: datum(d).nombre })} />
        </BarChart>
      </ChartCard>

      <ChartCard
        className="xl:col-span-2"
        title="Actividad del inventario"
        subtitle="Cambios registrados en el historial por mes (últimos 12 meses)"
        height={260}
        empty={!actividad.length && "Aún no hay cambios en el historial."}
        hint="Una carga cuenta un evento por equipo nuevo; una edición, uno por campo cambiado."
        table={{
          columns: ["Mes", ...OPERACIONES.map((o) => o.label)],
          rows: actividad.map((m) => [m.label, ...OPERACIONES.map((o) => m[o.key] || 0)]),
        }}
      >
        <BarChart data={actividad} margin={{ top: 8, left: -12, right: 8 }} barCategoryGap="35%">
          <CartesianGrid vertical={false} stroke="#e2e8f0" />
          <XAxis dataKey="label" tick={AXIS} axisLine={{ stroke: "#cbd5e1" }} tickLine={false} />
          <YAxis allowDecimals={false} tick={AXIS} axisLine={false} tickLine={false} />
          <Tooltip cursor={{ fill: "#f1f5f9" }} content={<ChartTooltip />} />
          <Legend formatter={LegendText} />
          {operacionesUsadas.map((o, i) => (
            <Bar
              key={o.key}
              dataKey={o.key}
              name={o.label}
              stackId="a"
              fill={o.color}
              stroke="#fff"
              strokeWidth={2}
              radius={i === operacionesUsadas.length - 1 ? [4, 4, 0, 0] : 0}
            />
          ))}
        </BarChart>
      </ChartCard>
    </div>
  );
}
