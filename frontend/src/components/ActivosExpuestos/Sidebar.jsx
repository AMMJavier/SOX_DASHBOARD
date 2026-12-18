import { NavLink } from "react-router-dom";
import { readStoredUser } from "../../services/authSession";
import { Bug, History, Home, LayoutGrid, Radar, Server, Upload } from "lucide-react";

function MenuItem({ to, icon: Icon, label }) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        `flex h-11 items-center gap-3 rounded-xl px-3 text-sm transition ${
          isActive ? "bg-rose-600 text-white" : "text-slate-200 hover:bg-white/10"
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
    <aside className="fixed left-0 top-0 hidden h-screen w-64 bg-gradient-to-b from-rose-950 to-rose-900 p-5 text-white lg:block">
      <div className="mb-9 flex items-center gap-3">
        <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-rose-600">
          <Radar size={28} />
        </div>
        <div>
          <h1 className="text-xl font-bold leading-tight">Activos expuestos</h1>
          <p className="text-xs text-rose-200">Superficie de exposición</p>
        </div>
      </div>

      <nav className="space-y-2">
        <MenuItem to="/modules" icon={LayoutGrid} label="Portal de módulos" />
        <MenuItem to="/activos-expuestos/dashboard" icon={Home} label="Dashboard" />

        <p className="px-2 pt-6 text-xs font-bold text-rose-300">GESTIÓN</p>
        {/* Nombre provisional */}
        <MenuItem to="/activos-expuestos/inventario" icon={Server} label="Inventario" />
        <MenuItem to="/activos-expuestos/cves" icon={Bug} label="CVEs" />
        {!soloLectura && <MenuItem to="/activos-expuestos/upload" icon={Upload} label="Upload" />}

        <p className="px-2 pt-6 text-xs font-bold text-rose-300">REPORTES</p>
        <MenuItem to="/activos-expuestos/historial" icon={History} label="Historial de cambios" />
      </nav>
    </aside>
  );
}
