import { NavLink } from "react-router-dom";
import { readStoredUser } from "../../services/authSession";
import { FileUp, History, Home, LayoutGrid, LifeBuoy, ListChecks } from "lucide-react";

function MenuItem({ to, icon: Icon, label }) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        `flex h-11 items-center gap-3 rounded-xl px-3 text-sm transition ${
          isActive ? "bg-emerald-600 text-white" : "text-slate-200 hover:bg-white/10"
        }`
      }
    >
      <Icon size={19} />
      <span>{label}</span>
    </NavLink>
  );
}

export default function Sidebar() {
  // assets_viewer solo consulta: no ve la opción de carga.
  const soloLectura = readStoredUser()?.rol === "assets_viewer";
  return (
    <aside className="fixed left-0 top-0 hidden h-screen w-64 bg-gradient-to-b from-emerald-950 to-emerald-900 p-5 text-white lg:block">
      <div className="mb-9 flex items-center gap-3">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-emerald-600">
          <LifeBuoy size={28} />
        </div>
        <div>
          <h1 className="text-xl font-bold leading-tight">Casos TAC</h1>
          <p className="text-xs text-emerald-200">Checkpoint</p>
        </div>
      </div>

      <nav className="space-y-2">
        <MenuItem to="/modules" icon={LayoutGrid} label="Portal de módulos" />
        <MenuItem to="/tac-checkpoint/dashboard" icon={Home} label="Dashboard" />

        <p className="px-2 pt-6 text-xs font-bold text-emerald-300">GESTIÓN</p>
        <MenuItem to="/tac-checkpoint/casos" icon={ListChecks} label="Casos" />
        {!soloLectura && <MenuItem to="/tac-checkpoint/upload" icon={FileUp} label="Cargar archivo" />}

        <p className="px-2 pt-6 text-xs font-bold text-emerald-300">REPORTES</p>
        <MenuItem to="/tac-checkpoint/historial" icon={History} label="Historial de cambios" />
      </nav>
    </aside>
  );
}
