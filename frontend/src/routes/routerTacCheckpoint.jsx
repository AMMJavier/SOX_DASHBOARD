import { Navigate, Route } from "react-router-dom";

import PrivateRoute from "./PrivateRoute";
import TacCheckpointLayout from "../layouts/TacCheckpointLayout";
import Dashboard from "../pages/TacCheckpoint/Dashboard";
import Casos from "../pages/TacCheckpoint/Casos";
import Historial from "../pages/TacCheckpoint/Historial";
import Upload from "../pages/TacCheckpoint/Upload";

// Igual que TAC_CHECKPOINT_ROLES en backend/auth/dependencies.py
const ACCESS = ["administrador", "desarrollador", "assets_admin"];

export const tacCheckpointRoutes = (
  <Route
    path="/tac-checkpoint"
    element={
      <PrivateRoute allowedRoles={ACCESS}>
        <TacCheckpointLayout />
      </PrivateRoute>
    }
  >
    <Route index element={<Navigate to="dashboard" replace />} />
    <Route path="dashboard" element={<Dashboard />} />
    <Route path="casos" element={<Casos />} />
    <Route path="upload" element={<Upload />} />
    <Route path="historial" element={<Historial />} />
  </Route>
);
