import { Navigate, Route } from "react-router-dom";

import PrivateRoute from "./PrivateRoute";
import ActivosExpuestosLayout from "../layouts/ActivosExpuestosLayout";
import Dashboard from "../pages/ActivosExpuestos/Dashboard";
import Inventario from "../pages/ActivosExpuestos/Inventario";
import Cves from "../pages/ActivosExpuestos/Cves";
import Upload from "../pages/ActivosExpuestos/Upload";
import Historial from "../pages/ActivosExpuestos/Historial";

// Igual que ACTIVOS_EXPUESTOS_ROLES en backend/auth/dependencies.py
const ACCESS = ["administrador", "desarrollador", "assets_viewer"];
// assets_viewer solo consulta: la carga de archivos queda fuera.
const WRITE = ["administrador", "desarrollador"];

export const activosExpuestosRoutes = (
  <Route
    path="/activos-expuestos"
    element={
      <PrivateRoute allowedRoles={ACCESS}>
        <ActivosExpuestosLayout />
      </PrivateRoute>
    }
  >
    <Route index element={<Navigate to="dashboard" replace />} />
    <Route path="dashboard" element={<Dashboard />} />
    <Route path="inventario" element={<Inventario />} />
    <Route path="upload" element={<PrivateRoute allowedRoles={WRITE}><Upload /></PrivateRoute>} />
    <Route path="cves" element={<Cves />} />
    <Route path="historial" element={<Historial />} />
  </Route>
);
