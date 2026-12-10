// Piezas visuales compartidas del módulo Activos expuestos.

export function Kpi({ title, hint, value, icon: Icon, color, active, onClick }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      className={`flex w-full items-center gap-4 rounded-2xl border bg-white p-5 text-left shadow-sm transition ${
        active ? "border-rose-500 ring-2 ring-rose-200" : "border-slate-200"
      } ${onClick ? "hover:-translate-y-0.5 hover:shadow-md" : ""}`}
    >
      <div className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl text-white ${color}`}>
        <Icon size={24} />
      </div>
      <div>
        <p className="text-sm text-slate-500">{title}</p>
        <p className="text-2xl font-bold text-slate-900">{value ?? "—"}</p>
        {hint && <p className="text-xs text-slate-400">{hint}</p>}
      </div>
    </Tag>
  );
}

const BADGE_STYLES = {
  green: "bg-emerald-100 text-emerald-700",
  red: "bg-red-100 text-red-700",
  amber: "bg-amber-100 text-amber-700",
  slate: "bg-slate-100 text-slate-600",
  cyan: "bg-cyan-100 text-cyan-700",
  indigo: "bg-indigo-100 text-indigo-700",
};

export function Badge({ color = "slate", children }) {
  return (
    <span className={`inline-block whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-bold ${BADGE_STYLES[color]}`}>
      {children}
    </span>
  );
}

export function EstadoBadge({ estado }) {
  return <Badge color={estado === "Apagado" ? "slate" : "green"}>{estado}</Badge>;
}

export function WafBadge({ conWaf }) {
  return conWaf ? <Badge color="cyan">Con WAF</Badge> : <Badge color="red">Sin WAF</Badge>;
}

export function VigenciaBadge({ vigencia, manual }) {
  if (!vigencia) return <Badge color="slate">Sin dato</Badge>;
  return (
    <Badge color={vigencia === "Vigente" ? "green" : "amber"}>
      {vigencia}
      {manual ? " ✎" : ""}
    </Badge>
  );
}

export function ErrorBox({ message }) {
  if (!message) return null;
  return <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{message}</div>;
}

export function MultiLine({ value }) {
  if (!value) return <span className="text-slate-300">—</span>;
  return <span className="whitespace-pre-line">{value}</span>;
}

export function Select({ label, value, onChange, options, allLabel = "Todos", extra = [] }) {
  return (
    <label className="flex min-w-48 flex-1 flex-col gap-1 text-xs font-bold text-slate-500">
      {label}
      <select
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-normal text-slate-800"
      >
        <option value="">{allLabel}</option>
        {extra.map((o) => (
          <option key={o.value} value={o.value}>{o.label}</option>
        ))}
        {options.map((o) => (
          <option key={o} value={o}>{o}</option>
        ))}
      </select>
    </label>
  );
}
