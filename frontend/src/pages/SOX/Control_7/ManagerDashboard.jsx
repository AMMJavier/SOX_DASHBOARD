import { useEffect, useState } from "react";
import { Briefcase, Save } from "lucide-react";
import { confirmAllValidations, getMyValidations, updateValidation } from "../../../services/sox/control_7/validationService";
import { getCampaignStatus } from "../../../services/sox/control_7/campaignService";
import {
  confirmAllInternal, errorText, getMyInternalAccounts, saveInternalDecision,
} from "../../../services/sox/control_7/internalVpnService";
import SaveAllModal, { SaveOneModal } from "./gerente/SaveAllModal";
import VpnBox from "./gerente/VpnBox";
import { PENDING, SCOPES, buildPlan, externalRow, internalRow, needsObservation, statusFor } from "./gerente/vpnRows";

const SEMAPHORE = {
  verde: { color: "bg-green-500", text: "En plazo" },
  amarillo: { color: "bg-yellow-400", text: "Próximo a vencer" },
  rojo: { color: "bg-red-500", text: "Tiempo agotado" },
};

// Cómo se lee y se guarda cada cuadro.
const API = {
  externas: {
    load: async () => ({ rows: ((await getMyValidations()).items || []).map(externalRow) }),
    saveOne: (r) => updateValidation(r.id, { decision: r.decision, observation: r.observation }),
    saveAll: (rows) => confirmAllValidations({
      validations: rows.map((r) => ({ checkpoint_uid: r.id, decision: r.decision, observation: r.observation })),
    }),
  },
  internas: {
    load: async () => { const r = await getMyInternalAccounts(); return { rows: (r.items || []).map(internalRow), meta: r }; },
    saveOne: (r) => saveInternalDecision(r.id, { decision: r.decision, observation: r.observation }),
    saveAll: (rows) => confirmAllInternal(rows.map((r) => ({ id: r.id, decision: r.decision, observation: r.observation }))),
  },
};
const KEYS = Object.keys(SCOPES);
const EMPTY = { rows: [], loading: true, error: "" };
// Aprobador de directores (David Álava): sus "internas" son las VPN de directores y de colaboradores.
const DIRECTOR_TITLES = { ...SCOPES, internas: { title: "VPN de Directores y VPNs asignadas", lower: "VPN de Directores y VPNs asignadas" } };

/** Panel del gerente: SUS VPN externas e internas en una sola página. */
export default function ManagerDashboard() {
  const [boxes, setBoxes] = useState({ externas: EMPTY, internas: EMPTY });
  const [touched, setTouched] = useState({ externas: false, internas: false });
  const [campaign, setCampaign] = useState(null);
  const [plan, setPlan] = useState(null);
  const [confirmOne, setConfirmOne] = useState(null); // { key, row } a la espera de Aceptar / Cancelar
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const [director, setDirector] = useState(null); // { nombre } si el usuario es el aprobador de directores

  const setBox = (key, patch) => setBoxes((b) => ({ ...b, [key]: { ...b[key], ...patch } }));
  const setRows = (key, update) => setBoxes((b) => ({ ...b, [key]: { ...b[key], rows: update(b[key].rows) } }));

  async function load(key) {
    try {
      const { rows, meta } = await API[key].load();
      if (meta?.aprobador_directores) setDirector({ nombre: meta.nombre_saludo || "", demo: !!meta.demo });
      setBox(key, { rows, loading: false, error: "" });
    }
    catch (e) { setBox(key, { loading: false, error: errorText(e, `No se pudieron cargar tus ${SCOPES[key].lower}.`) }); }
  }

  useEffect(() => {
    KEYS.forEach(load);
    getCampaignStatus().then(setCampaign).catch((e) => console.error("Estado de campaña:", e));
  }, []);

  const expired = !!campaign?.expired;
  const demo = !!director?.demo; // vista de demostración: solo lectura
  // "Tiempo agotado" solo cuando la fecha límite ya pasó; en rojo con días por delante se avisa que vence pronto.
  const daysLeft = Math.max(Number(campaign?.dias_restantes) || 0, 0);
  const semaphore = expired ? SEMAPHORE.rojo
    : campaign?.semaforo === "rojo" ? { color: "bg-red-500", text: daysLeft === 0 ? "Hoy es el último día para validar" : "Por vencer: quedan pocos días" }
    : SEMAPHORE[campaign?.semaforo];
  // El aprobador de directores solo trabaja el cuadro de directores (las internas a su cargo).
  const keys = director ? ["internas"] : KEYS;
  const titles = director ? DIRECTOR_TITLES : SCOPES;
  const rowsByScope = { externas: director ? [] : boxes.externas.rows, internas: boxes.internas.rows };
  // Sin VPN por validar en ningún cuadro (ya cargados): "Guardar todas" se deshabilita.
  const allSaved = keys.every((k) => !boxes[k].loading && !boxes[k].error)
    && keys.every((k) => !boxes[k].rows.some((r) => r.status === PENDING));

  // Un cuadro sin VPN asignadas no se muestra (mientras carga o si falló, sí).
  const shown = (key) => boxes[key].loading || !!boxes[key].error || boxes[key].rows.length > 0;
  // Vista del aprobador: las internas se reparten en dos cuadros (se guardan igual, como internas).
  const internalPart = (isDirector) => ({ ...boxes.internas, rows: boxes.internas.rows.filter((r) => r.director === isDirector) });

  const change = (key) => (id, field, value) => setRows(key, (rows) => rows.map((r) => (
    r.id !== id ? r : { ...r, [field]: value, ...(field === "decision" && value !== "Otro" ? { observation: "" } : {}) })));
  const touch = (key) => () => setTouched((t) => (t[key] ? t : { ...t, [key]: true }));
  const markSaved = (key, ids) => setRows(key, (rows) => rows.map((r) => (
    ids.includes(r.id) ? { ...r, status: statusFor(r.decision) } : r)));

  // Guardado individual: primero se valida y se pide confirmación; guarda solo con "Aceptar".
  const saveOne = (key) => (row) => {
    if (!row.decision) { setFeedback({ error: true, text: "Debe seleccionar una decisión antes de guardar." }); return; }
    if (needsObservation(row)) { setFeedback({ error: true, text: "Debe ingresar una observación cuando seleccione \"Otro\"." }); return; }
    setFeedback(null); setConfirmOne({ key, row });
  };

  async function confirmSaveOne() {
    const { key, row } = confirmOne;
    setBusy(true); setFeedback(null);
    try {
      await API[key].saveOne(row);
      markSaved(key, [row.id]);
      setFeedback({ error: false, text: statusFor(row.decision) === "reportada"
        ? `Guardada. La VPN queda pendiente hasta que el administrador la revise ("${row.decision}").`
        : "Validación guardada correctamente." });
    } catch (e) { setFeedback({ error: true, text: errorText(e, "No se pudo guardar la validación.") }); }
    finally { setBusy(false); setConfirmOne(null); }
  }

  async function saveAll() {
    setBusy(true); setFeedback(null);
    const done = [], failed = [];
    for (const scope of plan.scopes) { // Cada cuadro se guarda por separado: si uno falla, el otro queda guardado.
      try {
        const r = await API[scope.key].saveAll(scope.toSave);
        const ids = r.guardadas || [];
        markSaved(scope.key, ids);
        setTouched((t) => ({ ...t, [scope.key]: false }));
        const skipped = scope.toSave.length - ids.length;
        done.push(`${titles[scope.key].title}: ${ids.length} guardada(s)${skipped ? `, ${skipped} no se guardaron porque ya estaban respondidas o cambiaron` : ""}`);
        if (skipped) await load(scope.key);
      } catch (e) { failed.push(`${titles[scope.key].title}: ${errorText(e, "no se pudieron guardar")}`); }
    }
    const missing = plan.missing.map((m) => `faltan ${m.count} de ${titles[m.key].lower}`);
    setFeedback({ error: failed.length > 0, text: [...done, ...failed, ...missing].join(" · ") });
    setPlan(null); setBusy(false);
  }

  const semaphoreCard = campaign?.active && <div className="mt-6 flex items-center gap-3 rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
    <span className={`h-4 w-4 shrink-0 rounded-full ${semaphore?.color || "bg-slate-300"}`}/>
    <div>
      <p className="font-bold">Estado de campaña: {semaphore?.text || "-"}</p>
      <p className="text-sm text-slate-500">Fecha límite: {campaign.fecha_limite} ({expired ? "plazo vencido" : daysLeft === 0 ? "vence hoy" : `${daysLeft} ${daysLeft === 1 ? "día restante" : "días restantes"}`})</p>
    </div>
  </div>;

  return (
    <div>
      {director ? <>
        {demo && <p className="mb-4 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm font-semibold text-amber-900">
          Vista de demostración: así ve la página el aprobador de Directores. Solo lectura, no se guarda ninguna decisión.</p>}
        <div className="rounded-2xl bg-gradient-to-r from-red-800 via-red-600 to-rose-400 p-7 text-white shadow-md">
          <p className="flex items-center gap-2 text-sm font-semibold uppercase tracking-wider text-red-100"><Briefcase size={16}/>Validación de VPN de Directores</p>
          <h1 className="mt-2 text-3xl font-bold">Saludos cordiales{director.nombre ? `, ${director.nombre}` : ""}.</h1>
          <p className="mt-3 max-w-3xl text-base leading-7 text-red-50">
            Usted tiene a cargo las VPN de los Directores y las VPNs que se le asignaron. Por favor, confirme para cada una si se debe
            <b> Mantener</b>, <b>Eliminar</b> u <b>Otro</b>.</p>
        </div>
        <div className="mt-6 rounded-2xl border border-red-200 bg-gradient-to-r from-red-50 to-rose-50 p-5 text-sm text-red-900">
          <ul className="list-disc space-y-2 pl-5">
            <li><b>VPN de Directores:</b> accesos de las cuentas con cargo de Director. Por su nivel no las valida un gerente, por eso
              están a su cargo (incluida la suya).</li>
            <li><b>VPNs asignadas:</b> accesos de colaboradores que no son directores, pero que el administrador de la plataforma le
              asignó para que usted los confirme.</li>
            <li>Elija la decisión de cada VPN y presione <b>Guardar</b> en la fila, o <b>Guardar todas</b> al final.</li>
            <li>Con <b>Otro</b> escriba el motivo en <b>Observación</b>; la VPN queda en revisión del administrador.</li>
            <li>Una vez guardada, la decisión <b>no se puede cambiar</b>.</li>
          </ul>
        </div>
      </> : <>
      <h1 className="text-2xl font-bold">Dashboard Gerente</h1>
      <p className="mt-1 text-slate-500">Valida tus VPN externas e internas de la campaña activa.</p>

      <div className="mt-6 rounded-2xl border border-amber-200 bg-amber-50 p-5">
        <h3 className="text-base font-bold text-amber-800">Instrucciones para la validación</h3>
        <ul className="mt-3 list-disc space-y-2 pl-5 text-sm text-amber-700">
          <li>Solo ves las VPN asignadas a tu usuario: las <b className="text-sky-700">externas</b> en el cuadro azul y las <b className="text-violet-700">internas</b> en el cuadro violeta.</li>
          <li>En la columna <b>Decisión</b>, seleccione una opción: Mantener, Eliminar, Cesante, No pertenece a mi área u Otro.</li>
          <li>Con la opción <b>Otro</b>, el campo <b>Observación</b> se pone en blanco: escriba el motivo (es obligatorio). Con <b>Otro</b> la VPN queda <b>pendiente</b> hasta que el administrador la revise.</li>
          <li>Hay <b>dos formas de guardar</b>:
            <ul className="mt-2 list-[circle] space-y-2 pl-5">
              <li><b>Guardado individual</b> (botón <b>Guardar</b> de cada fila): guarda solo esa VPN. Una vez que presiona Guardar,
                esa VPN <b>queda lista y no tiene que hacer nada más</b> con ella.</li>
              <li><b>Guardado masivo</b> (botón <b>Guardar todas</b>, al final de la página): sirve para cuando <b>todas las VPN se van a
                Mantener</b>. Elija Mantener en todas (si ya aparece, déjelo así) y presione Guardar todas una sola vez.</li>
            </ul>
          </li>
          <li>Una vez guardada la decisión <b>no se puede cambiar</b>.</li>
        </ul>
      </div>
      </>}

      {semaphoreCard}
      {campaign && !campaign.active && <p className="mt-6 rounded-2xl bg-amber-50 p-5 text-sm text-amber-800">No hay una campaña activa.</p>}

      {director ? <>
        <VpnBox tone="directores" title="VPN de Directores" headers={["Cuenta", "Director", "Acceso"]} {...internalPart(true)}
          expired={expired || demo} busy={busy} deadline={campaign?.fecha_limite} emptyText="No hay VPN de Directores en esta campaña."
          onChange={change("internas")} onSave={saveOne("internas")} onTouch={touch("internas")}/>
        <VpnBox tone="colaboradores" title="VPNs asignadas" headers={["Cuenta", "Colaborador", "Acceso"]} {...internalPart(false)}
          expired={expired || demo} busy={busy} deadline={campaign?.fecha_limite} emptyText="No tiene VPNs asignadas en esta campaña."
          onChange={change("internas")} onSave={saveOne("internas")} onTouch={touch("internas")}/>
      </> : <>
      {shown("externas") && <VpnBox tone="externas" title="Cliente VPN Externos" headers={["REQ", "Nombre VPN", "Solicitante", "Gerente Asignado"]} {...boxes.externas}
        expired={expired} busy={busy} deadline={campaign?.fecha_limite} emptyText="No tienes VPN externas asignadas a tu usuario en esta campaña."
        onChange={change("externas")} onSave={saveOne("externas")} onTouch={touch("externas")}/>}

      {shown("internas") && <VpnBox tone="internas" title="VPN Internas" headers={["Cuenta", "Nombre", "Acceso"]} {...boxes.internas}
        expired={expired} busy={busy} deadline={campaign?.fecha_limite} emptyText="No tienes cuentas con VPN interna a cargo en esta campaña."
        onChange={change("internas")} onSave={saveOne("internas")} onTouch={touch("internas")}/>}

      {!KEYS.some(shown) && <p className="mt-6 rounded-2xl border border-slate-200 bg-white p-8 text-center text-slate-500 shadow-sm">
        No tienes VPN externas ni internas asignadas a tu usuario en esta campaña.</p>}
      </>}

      <div className="sticky bottom-4 z-10 mt-6 flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4 shadow-lg">
        <p className={`text-sm ${feedback ? (feedback.error ? "font-semibold text-red-700" : "font-semibold text-emerald-700") : "text-slate-500"}`} role="status">
          {feedback?.text || (allSaved ? (director ? "Ya guardó todas las VPN de Directores y VPNs asignadas de esta campaña." : "Ya guardaste todas tus VPN de esta campaña.")
            : director ? "Guardar todas guarda las decisiones elegidas en las VPN de Directores y en las VPNs asignadas." : "Guardar todas guarda solo el cuadro en el que trabajaste (externas, internas o ambos).")}</p>
        <button type="button" disabled={expired || demo || busy || !campaign?.active || allSaved} onClick={() => { setFeedback(null); setPlan(buildPlan(rowsByScope, touched)); }}
          className="flex items-center gap-2 rounded-lg bg-amber-500 px-5 py-2 font-bold text-white hover:bg-amber-600 disabled:cursor-not-allowed disabled:bg-slate-400">
          <Save size={16}/>{demo ? "Solo demostración" : expired ? "Campaña cerrada" : allSaved ? "Todas guardadas" : "Guardar todas"}</button>
      </div>

      {plan && <SaveAllModal plan={plan} titles={titles} touchedAny={touched.externas || touched.internas} busy={busy}
        onClose={() => setPlan(null)} onConfirm={saveAll}/>}
      {confirmOne && <SaveOneModal row={confirmOne.row} scopeTitle={confirmOne.key === "externas" ? "VPN externa" : director ? (confirmOne.row.director ? "VPN de Director" : "VPN asignada") : "Cuenta interna"} busy={busy}
        onClose={() => setConfirmOne(null)} onConfirm={confirmSaveOne}/>}
    </div>
  );
}
