import ExcelJS from "exceljs/dist/exceljs.min.js";
import { saveAs } from "file-saver";
import jsPDF from "jspdf";
import autoTable from "jspdf-autotable";
import { nowEcuador } from "../dateTime";

// Equipos con una versión afectada por un CVE (los «Afectado» de la tabla Activos correlacionados).
const COLUMNAS = [
  ["equipo", "Equipo", 38],
  ["ip", "IP", 30],
  ["producto_detectado", "Producto detectado", 22],
  ["version_detectada", "Versión", 18],
  ["resultado", "Resultado", 14],
  ["justificacion", "Detalle", 80],
];

const texto = (v) => (v === null || v === undefined ? "" : String(v).trim());
// Que ningún dato se interprete como fórmula al abrir Excel.
const paraExcel = (v) => (/^[=+\-@\t\r\n]/.test(texto(v)) ? `'${texto(v)}` : texto(v));
// La letra estándar del PDF no tiene estos símbolos.
const paraPdf = (v) => texto(v).replace(/≥/g, ">=").replace(/≤/g, "<=").replace(/[–—−]/g, "-").replace(/→/g, "->").replace(/\u00a0/g, " ");

const valor = (a, clave) => (clave === "resultado" ? "Afectado" : a[clave]);
const nombreCve = (cve) => texto(cve.cve_codigo) || texto(cve.id_origen) || "CVE";
const archivo = (cve, ext) => `Equipos_afectados_${nombreCve(cve).replace(/[^\w.-]+/g, "_")}.${ext}`;

const datosCve = (cve, total) => [
  ["CVE", nombreCve(cve)],
  ["Alerta", texto(cve.nombre_alerta)],
  ["Producto", texto(cve.producto_validado)],
  ["Criticidad", [texto(cve.criticidad), texto(cve.cvss) && `CVSS ${texto(cve.cvss)}`].filter(Boolean).join(" - ")],
  ["Versiones afectadas", texto(cve.trama_version_afectada)],
  ["Versión corregida", texto(cve.version_corregida)],
  ["Equipos afectados", String(total)],
  ["Generado", nowEcuador()],
].filter(([, v]) => v);

export async function exportarAfectadosExcel(cve, afectados) {
  const libro = new ExcelJS.Workbook();
  const hoja = libro.addWorksheet("Equipos afectados", { views: [{ state: "frozen", ySplit: 1 }] });
  hoja.columns = COLUMNAS.map(([key, header, width]) => ({ key, header, width }));
  for (const a of afectados) hoja.addRow(COLUMNAS.map(([clave]) => paraExcel(valor(a, clave))));
  hoja.eachRow((fila) => { fila.alignment = { vertical: "top", wrapText: true }; });
  const titulo = hoja.getRow(1);
  titulo.font = { bold: true, color: { argb: "FFFFFFFF" } };
  titulo.fill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF107C80" } };
  hoja.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: COLUMNAS.length } };

  const info = libro.addWorksheet("Información del CVE");
  info.columns = [{ width: 22 }, { width: 100 }];
  info.addRows(datosCve(cve, afectados.length).map(([k, v]) => [k, paraExcel(v)]));
  info.eachRow((fila) => { fila.alignment = { vertical: "top", wrapText: true }; });
  info.getColumn(1).font = { bold: true };

  const buffer = await libro.xlsx.writeBuffer();
  saveAs(new Blob([buffer], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  }), archivo(cve, "xlsx"));
}

export function exportarAfectadosPdf(cve, afectados) {
  const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a4" });
  const ancho = doc.internal.pageSize.getWidth();
  doc.setFontSize(14);
  doc.text(paraPdf(`Activos expuestos - Equipos afectados por ${nombreCve(cve)}`), 10, 14);

  autoTable(doc, {
    startY: 19,
    body: datosCve(cve, afectados.length).filter(([k]) => k !== "CVE").map(([k, v]) => [k, paraPdf(v)]),
    theme: "plain",
    styles: { fontSize: 8.5, cellPadding: 0.8, overflow: "linebreak" },
    columnStyles: { 0: { fontStyle: "bold", cellWidth: 36 } },
    margin: { left: 10, right: 10, bottom: 14 },
  });
  autoTable(doc, {
    startY: doc.lastAutoTable.finalY + 4,
    head: [COLUMNAS.map(([, t]) => t)],
    body: afectados.map((a) => COLUMNAS.map(([clave]) => paraPdf(valor(a, clave)))),
    theme: "striped",
    rowPageBreak: "avoid",
    styles: { fontSize: 8, overflow: "linebreak", cellPadding: 1.6, valign: "top" },
    headStyles: { fillColor: [16, 124, 128] },
    columnStyles: { 0: { cellWidth: 55 }, 1: { cellWidth: 40 }, 2: { cellWidth: 32 }, 3: { cellWidth: 28 }, 4: { cellWidth: 20 } },
    margin: { top: 14, left: 10, right: 10, bottom: 14 },
  });
  const paginas = doc.getNumberOfPages();
  for (let p = 1; p <= paginas; p += 1) {
    doc.setPage(p);
    doc.setFontSize(8);
    doc.text(`Página ${p} de ${paginas}`, ancho - 10, doc.internal.pageSize.getHeight() - 6, { align: "right" });
  }
  doc.save(archivo(cve, "pdf"));
}
