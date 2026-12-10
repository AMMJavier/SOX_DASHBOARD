import { Outlet } from "react-router-dom";

import Sidebar from "../components/ActivosExpuestos/Sidebar";
import ModuleNavbar from "../components/common/ModuleNavbar";

export default function ActivosExpuestosLayout() {
  return (
    <div className="min-h-screen bg-slate-50">
      <Sidebar />
      <main className="lg:ml-64">
        <ModuleNavbar moduleName="Activos expuestos" />
        <section className="p-6">
          <Outlet />
        </section>
      </main>
    </div>
  );
}
