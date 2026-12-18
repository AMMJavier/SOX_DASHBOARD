import ExcelJS from "exceljs/dist/exceljs.min.js";
import { saveAs } from "file-saver";
import jsPDF from "jspdf";
import autoTable from "jspdf-autotable";

import { COLUMNAS_SEGUIMIENTO, ENTIDADES, SEVERIDADES } from "../../components/TacCheckpoint/campos";
import { nowEcuador, todayEcuador } from "../dateTime";

// Columnas del Excel: las de la matriz de seguimiento (mismos encabezados, así se puede
// volver a cargar en «Cargar archivo») más las propias del portal.
export const COLUMNAS = [
  ...COLUMNAS_SEGUIMIENTO.map((c) => [c.key, c.label, c.ancho, c.tipo]),
  ["entidad", "Entidad", 13, "entidad"],
  ["estado", "Estado del caso", 13, "estado"],
  ["solicitante", "Solicitante", 22, "texto"],
  ["evidencias_nombres", "Evidencia", 40, "evidencia"],
];

const ESTADO = { SIN_ATENDER: "Sin atender", EN_ATENCION: "En atención", CERRADO: "Cerrado" };
const RGB = { SIN_ATENDER: [236, 70, 71], EN_ATENCION: [242, 166, 0], CERRADO: [0, 184, 148] };
const SEV_RGB = { CRITICA: [200, 30, 30], ALTA: [214, 90, 0], MEDIA: [166, 110, 0], BAJA: [90, 100, 115] };
const MIME_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";

function fechaDMY(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value || ""));
  return m ? `${m[3]}/${m[2]}/${m[1]}` : "";
}

function safeExcel(value) {
  const text = value === null || value === undefined ? "" : String(value).trim();
  // No permitir que un texto se interprete como fórmula al abrir Excel.
  return /^[=+\-@\t\r\n]/.test(text) ? `'${text}` : text;
}

// Fecha (y hora) del portal como fecha real de Excel; la hora local se guarda tal cual.
function fechaExcel(value) {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2}))?/.exec(String(value || ""));
  if (!m) return "";
  return new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4] || 0), Number(m[5] || 0)));
}

function valorExcel(item, key, tipo) {
  const v = item[key];
  if (tipo === "fecha" || tipo === "fechaHora") return fechaExcel(v);
  if (tipo === "numero" || (tipo === "calculado" && !key.startsWith("cumplimiento_"))) {
    return v === null || v === undefined || v === "" ? "" : Number(v);
  }
  if (tipo === "severidad") return SEVERIDADES[v]?.label || "";
  if (tipo === "estado") return ESTADO[v] || v || "";
  if (tipo === "entidad") return ENTIDADES[v]?.label || v || "";
  if (tipo === "evidencia") return item.evidencias ? `${item.evidencias}: ${item.evidencias_nombres || ""}` : "Sin evidencia";
  return safeExcel(v);
}

function hojaSeguimiento(wb) {
  const sheet = wb.addWorksheet("Seguimiento de casos", { views: [{ state: "frozen", ySplit: 1, xSplit: 1 }] });
  sheet.columns = COLUMNAS.map(([key, header, width]) => ({ header, key, width }));
  COLUMNAS.forEach(([key, , , tipo]) => {
    if (tipo === "fecha") sheet.getColumn(key).numFmt = "dd/mm/yyyy";
    if (tipo === "fechaHora") sheet.getColumn(key).numFmt = "dd/mm/yyyy hh:mm";
  });
  const head = sheet.getRow(1);
  head.font = { bold: true, color: { argb: "FFFFFFFF" } };
  head.fill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF047857" } };
  head.alignment = { vertical: "middle", wrapText: true };
  head.height = 42;
  // Las columnas calculadas por el portal van con otro tono para distinguirlas.
  COLUMNAS.forEach(([, , , tipo], i) => {
    if (tipo === "calculado") head.getCell(i + 1).fill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF0F766E" } };
  });
  sheet.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: COLUMNAS.length } };
  return sheet;
}

/** Excel con la matriz completa de seguimiento (todas las filas que cumplen los filtros). */
export async function exportarExcel(items, filtrosTexto = "", entidad = "") {
  const wb = new ExcelJS.Workbook();
  const sheet = hojaSeguimiento(wb);
  items.forEach((item) => sheet.addRow(COLUMNAS.map(([key, , , tipo]) => valorExcel(item, key, tipo))));
  sheet.eachRow((row, n) => {
    if (n === 1) return;
    row.alignment = { vertical: "top", wrapText: true };
    const c = RGB[items[n - 2]?.estado];
    if (c) {
      row.getCell("estado").font = { bold: true, color: { argb: `FF${c.map((x) => x.toString(16).padStart(2, "0")).join("")}` } };
    }
  });

  const info = wb.addWorksheet("Información");
  info.columns = [{ width: 26 }, { width: 90 }];
  info.addRows([
    ["Reporte", "Casos TAC Checkpoint - Seguimiento de casos"],
    ["Entidad", ENTIDADES[entidad]?.label || "Todas (Check Point y Ebtel)"],
    ["Generado", nowEcuador()],
    ["Casos exportados", items.length],
    ["Filtros aplicados", filtrosTexto || "Ninguno (matriz completa)"],
    ["Días abierto", "Días desde la fecha de ingreso hasta la resolución; si el caso sigue abierto, hasta la fecha de generación."],
    ["Columnas calculadas", "Días abierto, tiempos, cumplimientos y días sin actualización los calcula el portal; al volver a cargar este archivo se ignoran."],
  ]);
  info.getColumn(1).font = { bold: true };

  const buffer = await wb.xlsx.writeBuffer();
  saveAs(new Blob([buffer], { type: MIME_XLSX }), `casos_tac_${entidad ? entidad.toLowerCase() : "todas"}_${todayEcuador()}.xlsx`);
}

/** Plantilla vacía con los encabezados que reconoce la carga de archivos. */
export async function exportarPlantilla() {
  const wb = new ExcelJS.Workbook();
  const sheet = hojaSeguimiento(wb);
  const sev = sheet.getColumn("severidad").number;
  const ent = sheet.getColumn("entidad").number;
  for (let r = 2; r <= 200; r += 1) {
    sheet.getCell(r, sev).dataValidation = { type: "list", allowBlank: true, formulae: ['"Crítica,Alta,Media,Baja"'] };
    sheet.getCell(r, ent).dataValidation = { type: "list", allowBlank: true, formulae: ['"Check Point,Ebtel"'] };
  }
  const buffer = await wb.xlsx.writeBuffer();
  saveAs(new Blob([buffer], { type: MIME_XLSX }), "plantilla_seguimiento_casos_tac.xlsx");
}

// ---------------------------------------------------------------------------
// PDF gerencial: una página A4 vertical por entidad, con formato de informe.
// ---------------------------------------------------------------------------
const TEXTOS_ENTIDAD = {
  CHECK_POINT: { nombre: "Check Point", titulo: "Casos TAC Check Point", destino: "al TAC de Check Point", quien: "el TAC", de: "del TAC" },
  EBTEL: { nombre: "Ebtel", titulo: "Casos Ebtel", destino: "a Ebtel", quien: "Ebtel", de: "de Ebtel" },
};
const INK = [15, 23, 42];
const MUTED = [100, 116, 139];
const RULE = [226, 232, 240];
const ACCENT = [4, 120, 87];
const AZUL = [37, 125, 224];
const AQUA = [0, 184, 148];
// Rampa de un solo tono para la antigüedad (más oscuro = más antiguo).
const RAMPA = [[191, 219, 254], [147, 197, 253], [96, 165, 250], [37, 99, 235], [30, 58, 138]];
const MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"];
const MESES_LARGO = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
  "septiembre", "octubre", "noviembre", "diciembre"];

const n = (v) => Number(v || 0);
const plural = (v, uno, varios) => `${v} ${v === 1 ? uno : varios}`;
const dec = (v) => Number(v).toLocaleString("es-EC", { maximumFractionDigits: 1 });
const corto = (t, max) => { const s = String(t || "").replace(/\s+/g, " ").trim(); return s.length > max ? `${s.slice(0, max - 1)}…` : s; };
function fechaLarga(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso);
  return m ? `${Number(m[3])} de ${MESES_LARGO[Number(m[2]) - 1]} de ${m[1]}` : iso;
}

function seccion(doc, x, y, w, titulo, derecha) {
  doc.setFont("helvetica", "bold"); doc.setFontSize(7.5); doc.setTextColor(...ACCENT);
  doc.text(titulo.toUpperCase(), x, y, { charSpace: 0.35 });
  if (derecha) { doc.setFont("helvetica", "normal"); doc.setTextColor(...MUTED); doc.text(derecha, x + w, y, { align: "right" }); }
  doc.setDrawColor(...RULE); doc.setLineWidth(0.25); doc.line(x, y + 2, x + w, y + 2);
  doc.setFont("helvetica", "normal");
}

function resumenTexto(k, corte, antiguos, t) {
  const total = n(k.total);
  if (!total) return `Aún no hay casos escalados ${t.destino} registrados en la bitácora.`;
  const partes = [];
  partes.push(`Al ${fechaLarga(corte)} la bitácora registra ${plural(total, "caso escalado", "casos escalados")} ${t.destino}: `
    + `${plural(n(k.abiertos), "abierto", "abiertos")} (${n(k.en_atencion)} en atención y ${n(k.sin_atender)} sin atender) `
    + `y ${plural(n(k.cerrados), "cerrado", "cerrados")}.`);
  if (k.promedio_atencion === null || k.promedio_atencion === undefined) {
    partes.push("Todavía no hay casos cerrados, por lo que no se puede calcular el tiempo promedio de atención.");
  } else {
    partes.push(`Los casos cerrados tardaron en promedio ${dec(k.promedio_atencion)} días en resolverse.`);
  }
  if (n(k.abiertos)) {
    const viejo = antiguos[0];
    partes.push(`El caso abierto más antiguo${viejo ? ` (${viejo.numero_requerimiento})` : ""} lleva ${plural(n(k.max_abierto), "día", "días")} sin cerrarse.`);
  }
  return partes.join(" ");
}

function alertas(k, data, t) {
  const out = [];
  const ant = data?.antiguedad_abiertos || [];
  const mas30 = ant.slice(3).reduce((s, a) => s + n(a.casos), 0);
  if (n(k.sin_atender)) out.push(["alerta", `${plural(n(k.sin_atender), "caso sigue", "casos siguen")} sin respuesta ${t.de}.`]);
  if (mas30) out.push(["alerta", `${plural(mas30, "caso abierto supera", "casos abiertos superan")} los 30 días.`]);
  if (n(k.sin_evidencia)) out.push(["aviso", `${plural(n(k.sin_evidencia), "caso no tiene", "casos no tienen")} evidencia adjunta (correo .msg u otro respaldo).`]);
  const mes = (data?.por_mes || []).slice(-1)[0];
  if (mes && (n(mes.ingresados) || n(mes.cerrados))) {
    out.push(["info", `En el mes en curso ingresaron ${n(mes.ingresados)} y se cerraron ${n(mes.cerrados)}.`]);
  }
  if (!out.some(([t]) => t !== "info")) out.unshift(["ok", "Sin alertas: no hay casos sin atender ni abiertos por más de 30 días."]);
  return out.slice(0, 4);
}

function barraEstados(doc, x, y, w, k, porEstado) {
  const total = porEstado.reduce((s, e) => s + n(e.casos), 0);
  const h = 6;
  if (!total) {
    doc.setFillColor(...RULE); doc.roundedRect(x, y, w, h, 1, 1, "F");
  } else {
    let cx = x;
    porEstado.filter((e) => n(e.casos)).forEach((e, i, arr) => {
      const sw = (w * n(e.casos)) / total;
      doc.setFillColor(...RGB[e.estado]);
      doc.rect(cx, y, sw - (i < arr.length - 1 ? 0.8 : 0), h, "F");
      cx += sw;
    });
  }
  // Leyenda con valores y porcentaje.
  let lx = x;
  porEstado.forEach((e) => {
    const v = n(e.casos);
    const pct = total ? Math.round((v * 100) / total) : 0;
    doc.setFillColor(...RGB[e.estado]); doc.roundedRect(lx, y + h + 3.2, 2.8, 2.8, 0.5, 0.5, "F");
    doc.setFontSize(8); doc.setTextColor(...INK); doc.setFont("helvetica", "bold");
    doc.text(String(v), lx + 4.2, y + h + 5.6);
    const vw = doc.getTextWidth(String(v));
    doc.setFont("helvetica", "normal"); doc.setTextColor(...MUTED);
    const t = `${e.label} · ${pct} %`;
    doc.text(t, lx + 5.4 + vw, y + h + 5.6);
    lx += 5.4 + vw + doc.getTextWidth(t) + 9;
  });
}

function columnas(doc, x, y, w, h, datos) {
  const series = [{ key: "ingresados", color: AZUL }, { key: "cerrados", color: AQUA }];
  const max = Math.max(1, ...datos.flatMap((d) => series.map((s) => n(d[s.key]))));
  const tope = Math.max(2, Math.ceil(max / 2) * 2);
  const izq = 6;
  doc.setFontSize(6); doc.setLineWidth(0.15);
  [0, 0.5, 1].forEach((f) => {
    const gy = y + h - h * f;
    doc.setDrawColor(...(f === 0 ? [203, 213, 225] : [241, 245, 249]));
    doc.line(x + izq, gy, x + w, gy);
    doc.setTextColor(...MUTED); doc.text(String(tope * f), x + izq - 1.5, gy + 1, { align: "right" });
  });
  const grupo = (w - izq) / Math.max(1, datos.length);
  const barra = Math.min(3, (grupo - 1.6) / 2);
  datos.forEach((d, i) => {
    const gx = x + izq + grupo * i + (grupo - barra * 2 - 0.5) / 2;
    series.forEach((s, j) => {
      const v = n(d[s.key]);
      const bh = (v / tope) * h;
      if (!bh) return;
      doc.setFillColor(...s.color);
      doc.rect(gx + j * (barra + 0.5), y + h - bh, barra, bh, "F");
    });
    const [yy, mm] = String(d.mes).split("-");
    doc.setFontSize(5.8); doc.setTextColor(...MUTED);
    doc.text(i === 0 || mm === "01" ? `${MESES[n(mm) - 1]} ${String(yy).slice(2)}` : MESES[n(mm) - 1],
      x + izq + grupo * i + grupo / 2, y + h + 3.4, { align: "center" });
  });
}

function antiguedad(doc, x, y, w, datos) {
  const max = Math.max(1, ...datos.map((d) => n(d.casos)));
  const etiqueta = 20;
  const pista = w - etiqueta - 7;
  datos.forEach((d, i) => {
    const by = y + i * 7.2;
    doc.setFontSize(7.2); doc.setTextColor(...INK);
    doc.text(d.rango, x, by + 3.4);
    doc.setFillColor(241, 245, 249); doc.rect(x + etiqueta, by, pista, 4.6, "F");
    if (n(d.casos)) { doc.setFillColor(...RAMPA[i] || RAMPA[4]); doc.rect(x + etiqueta, by, (pista * n(d.casos)) / max, 4.6, "F"); }
    doc.setFont("helvetica", "bold");
    doc.text(String(n(d.casos)), x + w, by + 3.4, { align: "right" });
    doc.setFont("helvetica", "normal");
  });
}

/**
 * Reporte gerencial a partir de GET /tac-checkpoint/dashboard?entidad=…
 * paginas: [{ entidad: "CHECK_POINT" | "EBTEL", data }] → una página por entidad.
 */
export function exportarPdfGerencial(paginas) {
  const corte = todayEcuador();
  const generado = nowEcuador({ seconds: false });
  const doc = new jsPDF({ orientation: "portrait", unit: "mm", format: "a4" });
  paginas.forEach(({ entidad, data }, i) => {
    if (i) doc.addPage();
    paginaGerencial(doc, data, TEXTOS_ENTIDAD[entidad] || TEXTOS_ENTIDAD.CHECK_POINT,
      { corte, generado, pagina: i + 1, total: paginas.length });
  });
  const sufijo = paginas.length === 1 ? (paginas[0].entidad || "").toLowerCase() : "por_entidad";
  doc.save(`reporte_gerencial_tac_${sufijo}_${corte}.pdf`);
}

function paginaGerencial(doc, data, t, { corte, generado, pagina, total: paginas }) {
  const k = data?.kpis || {};
  const antiguos = data?.mas_antiguos || [];
  const W = doc.internal.pageSize.getWidth();
  const H = doc.internal.pageSize.getHeight();
  const M = 16;
  const CW = W - 2 * M;

  // Encabezado tipo informe
  doc.setFillColor(...ACCENT); doc.rect(0, 0, W, 2.2, "F");
  doc.setFont("helvetica", "bold"); doc.setFontSize(7.5); doc.setTextColor(...ACCENT);
  doc.text(`INFORME GERENCIAL · SOPORTE ${t.nombre.toUpperCase()}`, M, 15, { charSpace: 0.4 });
  doc.setFontSize(20); doc.setTextColor(...INK);
  doc.text(t.titulo, M, 24);
  doc.setFont("helvetica", "normal"); doc.setFontSize(9); doc.setTextColor(...MUTED);
  doc.text(`Seguimiento de requerimientos escalados ${t.destino}`, M, 30);
  doc.setFontSize(7); doc.text("Fecha de corte", W - M, 15, { align: "right" });
  doc.setFont("helvetica", "bold"); doc.setFontSize(10.5); doc.setTextColor(...INK);
  doc.text(fechaLarga(corte), W - M, 21, { align: "right" });
  doc.setFont("helvetica", "normal"); doc.setFontSize(7); doc.setTextColor(...MUTED);
  doc.text(`Generado: ${generado} (hora de Ecuador)`, W - M, 26, { align: "right" });
  doc.setDrawColor(...INK); doc.setLineWidth(0.5); doc.line(M, 35, W - M, 35);

  // Resumen ejecutivo
  seccion(doc, M, 43, CW, "Resumen ejecutivo");
  doc.setFontSize(9.5); doc.setTextColor(...INK);
  const lineas = doc.splitTextToSize(resumenTexto(k, corte, antiguos, t), CW);
  doc.text(lineas, M, 51, { lineHeightFactor: 1.45 });
  let y = 51 + lineas.length * 5 + 4;

  // Indicadores clave en banda (sin tarjetas)
  const total = n(k.total);
  const tasa = total ? Math.round((n(k.cerrados) * 100) / total) : 0;
  const kpis = [
    ["Casos abiertos", String(n(k.abiertos)), "", `${n(k.en_atencion)} en atención · ${n(k.sin_atender)} sin atender`],
    ["Casos cerrados", String(n(k.cerrados)), "", `${tasa} % del total (${total})`],
    ["Tiempo promedio de atención", k.promedio_atencion === null || k.promedio_atencion === undefined ? "—" : dec(k.promedio_atencion), k.promedio_atencion == null ? "" : "días", "casos cerrados"],
    ["Abierto más antiguo", String(n(k.max_abierto)), "días", antiguos[0] ? `Req. ${antiguos[0].numero_requerimiento}` : "sin casos abiertos"],
  ];
  const kw = CW / kpis.length;
  doc.setFillColor(248, 250, 252); doc.rect(M, y, CW, 25, "F");
  kpis.forEach(([label, valor, unidad, sub], i) => {
    const kx = M + i * kw + 5;
    if (i) { doc.setDrawColor(...RULE); doc.setLineWidth(0.3); doc.line(M + i * kw, y + 4, M + i * kw, y + 21); }
    doc.setFontSize(7); doc.setTextColor(...MUTED); doc.text(label, kx, y + 6.5);
    doc.setFont("helvetica", "bold"); doc.setFontSize(21); doc.setTextColor(...INK);
    doc.text(valor, kx, y + 15.5);
    if (unidad) {
      const vw = doc.getTextWidth(valor);
      doc.setFont("helvetica", "normal"); doc.setFontSize(9); doc.setTextColor(...MUTED);
      doc.text(unidad, kx + vw + 1.2, y + 15.5);
    }
    doc.setFont("helvetica", "normal"); doc.setFontSize(6.8); doc.setTextColor(...MUTED);
    doc.text(sub, kx, y + 20.5);
  });
  y += 33;

  // Estado
  seccion(doc, M, y, CW, "Estado", `${plural(total, "caso", "casos")} en total`);
  barraEstados(doc, M, y + 6, CW, k, data?.por_estado || []);
  y += 29;

  // Tendencia + antigüedad, en dos columnas
  const w1 = 104;
  const gap = 10;
  const w2 = CW - w1 - gap;
  seccion(doc, M, y, w1, "Ingresados y cerrados por mes", "Últimos 12 meses");
  // Leyenda arriba del gráfico
  [["Ingresados", AZUL], ["Cerrados", AQUA]].forEach(([t, c], i) => {
    const lx = M + i * 24;
    doc.setFillColor(...c); doc.rect(lx, y + 5.5, 2.6, 2.6, "F");
    doc.setFontSize(7); doc.setTextColor(...INK); doc.text(t, lx + 3.8, y + 7.6);
  });
  columnas(doc, M, y + 12, w1, 34, data?.por_mes || []);
  const x2 = M + w1 + gap;
  seccion(doc, x2, y, w2, "Antigüedad de abiertos", "días");
  antiguedad(doc, x2, y + 7, w2, data?.antiguedad_abiertos || []);
  doc.setFontSize(6.8); doc.setTextColor(...MUTED);
  doc.text(`Promedio de los abiertos: ${dec(n(k.promedio_abiertos))} días`, x2, y + 48);
  y += 58;

  // Puntos de atención
  seccion(doc, M, y, CW, "Puntos de atención");
  const COLOR = { alerta: RGB.SIN_ATENDER, aviso: RGB.EN_ATENCION, ok: RGB.CERRADO, info: MUTED };
  alertas(k, data, t).forEach(([tipo, texto], i) => {
    const ay = y + 8 + i * 5.6;
    doc.setFillColor(...COLOR[tipo]); doc.circle(M + 1.3, ay - 1.1, 1.1, "F");
    doc.setFontSize(8.5); doc.setTextColor(...INK); doc.text(texto, M + 4.5, ay);
  });
  y += 8 + alertas(k, data, t).length * 5.6 + 3;

  // Tabla
  seccion(doc, M, y, CW, "Casos abiertos con más días de atención");
  autoTable(doc, {
    startY: y + 4,
    head: [["Requerimiento", "Descripción", "Ingreso", "Días", "Estado", "Solicitante", "Severidad"]],
    body: antiguos.length
      ? antiguos.map((c) => [c.numero_requerimiento, corto(c.descripcion, 60), fechaDMY(c.fecha_ingreso),
        String(c.sla_dias ?? ""), ESTADO[c.estado] || c.estado, c.solicitante || "", SEVERIDADES[c.severidad]?.label || "—"])
      : [["", "No hay casos abiertos", "", "", "", "", ""]],
    theme: "plain",
    styles: { fontSize: 7.6, cellPadding: { top: 1.9, bottom: 1.9, left: 1.2, right: 1.2 }, textColor: INK, overflow: "ellipsize", lineColor: RULE },
    headStyles: { fontStyle: "bold", textColor: MUTED, fontSize: 7 },
    columnStyles: { 0: { cellWidth: 26, fontStyle: "bold" }, 2: { cellWidth: 18 }, 3: { cellWidth: 11, halign: "right" }, 4: { cellWidth: 24 }, 5: { cellWidth: 30 }, 6: { cellWidth: 17 } },
    margin: { left: M, right: M },
    didParseCell: (h) => {
      if (h.section !== "body") return;
      if (h.column.index === 4) h.cell.styles.cellPadding = { top: 1.9, bottom: 1.9, left: 4.6, right: 1.2 };
      const sev = antiguos[h.row.index]?.severidad;
      if (h.column.index === 6) {
        if (SEV_RGB[sev]) { h.cell.styles.textColor = SEV_RGB[sev]; h.cell.styles.fontStyle = "bold"; } else h.cell.styles.textColor = MUTED;
      }
    },
    didDrawCell: (h) => {
      const { doc: d, cell } = h;
      d.setDrawColor(...(h.section === "head" ? INK : RULE)); d.setLineWidth(h.section === "head" ? 0.3 : 0.15);
      d.line(cell.x, cell.y + cell.height, cell.x + cell.width, cell.y + cell.height);
      if (h.section === "body" && h.column.index === 4 && antiguos[h.row.index]) {
        const c = RGB[antiguos[h.row.index].estado];
        if (c) { d.setFillColor(...c); d.circle(cell.x + 2.2, cell.y + cell.height / 2, 1, "F"); }
      }
    },
  });

  // Pie
  doc.setDrawColor(...RULE); doc.setLineWidth(0.25); doc.line(M, H - 15, W - M, H - 15);
  doc.setFontSize(6.5); doc.setTextColor(...MUTED);
  doc.text(doc.splitTextToSize("Definiciones: SLA de atención = días desde el ingreso hasta la finalización, o hasta la fecha de corte si el caso sigue abierto. "
    + `Sin atender = ${t.quien} aún no responde. Fuente: Portal SOX, módulo Casos TAC Checkpoint (${t.nombre}).`, CW - 48), M, H - 11);
  doc.text(`Uso interno · Página ${pagina} de ${paginas}`, W - M, H - 11, { align: "right" });
}
