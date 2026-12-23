import ExcelJS from "exceljs/dist/exceljs.min.js";
import { saveAs } from "file-saver";
import jsPDF from "jspdf";
import autoTable from "jspdf-autotable";
import { nowEcuador } from "../dateTime";

// Todas las columnas del inventario, en el orden de la tabla de Inventario (incluye Gateway).
export const INVENTORY_COLUMNS = [
  ["id", "ID", 8],
  ["especialidad", "Especialidad", 16],
  ["plataforma", "Plataforma", 16],
  ["tipo", "Tipo", 16],
  ["fabricante", "Fabricante", 16],
  ["modelo", "Modelo", 20],
  ["dispositivo", "Hostname", 30],
  ["estado", "Estado", 12],
  ["soporte_fabricante", "Soporte Fabricante", 18],
  ["soporte_extendido", "Soporte Extendido", 12],
  ["fecha_soporte_extendido", "Fecha Soporte Extendido", 14],
  ["criticidad", "Criticidad", 12],
  ["infraestructura", "Infraestructura", 16],
  ["ip", "IP", 16],
  ["mask", "Máscara", 16],
  ["gateway", "Gateway", 16],
  ["mac", "MAC", 19],
  ["localidad", "Localidad", 20],
  ["piso", "Piso", 8],
  ["lado", "Lado", 8],
  ["ciudad", "Ciudad", 14],
  ["region", "Región", 12],
  ["so", "Sistema operativo", 18],
  ["version", "Versión", 14],
  ["firmware", "Firmware", 14],
  ["serial", "Serial", 20],
  ["licencia", "Licencia", 16],
  ["fecha_vencimiento_licencia", "Fecha Vencimiento Licencia", 16],
  ["estado_licencia", "Estado Licencia", 12],
  ["vence_blade", "Vence Blade", 13],
  ["num_blades", "# Blade", 9],
  ["cpu", "CPU (%)", 9],
  ["eos", "EOS", 12],
  ["comentario", "Comentario", 40],
];

const PDF_WIDTHS = { id: 9, dispositivo: 26, mac: 19, serial: 19, comentario: 34 };

function printable(value) {
  const text = value === null || value === undefined ? "" : String(value).trim();
  return ["-", "–", "—"].includes(text) ? "" : text;
}

function safeExcel(value) {
  const text = printable(value);
  // No permitir que datos del inventario se interpreten como fórmulas al abrir Excel.
  return /^[=+\-@\t\r\n]/.test(text) ? `'${text}` : text;
}

// EOS en formato dd/mm/aaaa; la fecha provisional 2099-12-31 se muestra como "Sin definir".
function formatEos(value) {
  const text = printable(value);
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(text);
  if (!match) return text;
  if (text.startsWith("2099-12-31")) return "Sin definir";
  return `${match[3]}/${match[2]}/${match[1]}`;
}

// Fecha dd/mm/aaaa sin más interpretación.
function formatDay(value) {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(printable(value));
  return match ? `${match[3]}/${match[2]}/${match[1]}` : printable(value);
}

function cell(item, key, excel) {
  if (key === "id") return Number(item.id);
  if (key === "eos") return formatEos(item.eos);
  if (key === "fecha_soporte_extendido") return formatEos(item.fecha_soporte_extendido);
  if (key === "fecha_vencimiento_licencia" || key === "vence_blade") return formatDay(item[key]);
  // En Excel van como número (0 incluido); sin dato, la celda queda vacía.
  if (key === "num_blades" || key === "cpu") {
    const text = printable(item[key]);
    return excel && text !== "" ? Number(text) : text;
  }
  return excel ? safeExcel(item[key]) : printable(item[key]);
}

export async function exportInventoryExcel(items, filename, filtersText = "") {
  const workbook = new ExcelJS.Workbook();
  const sheet = workbook.addWorksheet("Inventario", { views: [{ state: "frozen", ySplit: 1 }] });
  sheet.columns = INVENTORY_COLUMNS.map(([key, header, width]) => ({ header, key, width }));
  for (const item of items) {
    sheet.addRow(INVENTORY_COLUMNS.map(([key]) => cell(item, key, true)));
  }
  const heading = sheet.getRow(1);
  heading.font = { bold: true, color: { argb: "FFFFFFFF" } };
  heading.fill = { type: "pattern", pattern: "solid", fgColor: { argb: "FF6D28D9" } };
  heading.alignment = { vertical: "middle", wrapText: true };
  heading.height = 24;
  sheet.autoFilter = { from: { row: 1, column: 1 }, to: { row: 1, column: INVENTORY_COLUMNS.length } };

  const info = workbook.addWorksheet("Información");
  info.columns = [{ width: 22 }, { width: 80 }];
  info.addRows([
    ["Reporte", "HITSS / Assets - Inventario tecnológico"],
    ["Generado", nowEcuador()],
    ["Activos exportados", items.length],
    ["Filtros aplicados", filtersText || "Ninguno (inventario completo)"],
  ]);
  info.getColumn(1).font = { bold: true };

  const buffer = await workbook.xlsx.writeBuffer();
  saveAs(new Blob([buffer], {
    type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  }), filename);
}

export function exportInventoryPdf(items, filename, filtersText = "") {
  const doc = new jsPDF({ orientation: "landscape", unit: "mm", format: "a3" });
  const pageWidth = doc.internal.pageSize.getWidth();
  doc.setFontSize(15);
  doc.text("HITSS / Assets - Inventario tecnológico", 8, 13);
  doc.setFontSize(8.5);
  doc.text(`Activos exportados: ${items.length} | Generado: ${nowEcuador()}`, 8, 19);
  const filterLines = doc.splitTextToSize(`Filtros: ${filtersText || "Ninguno (inventario completo)"}`, pageWidth - 16);
  doc.text(filterLines, 8, 24);
  const startY = 24 + filterLines.length * 3.6 + 2;

  autoTable(doc, {
    startY,
    head: [INVENTORY_COLUMNS.map(([, header]) => header)],
    body: items.map((item) => INVENTORY_COLUMNS.map(([key]) => String(cell(item, key, false)))),
    theme: "striped",
    styles: { fontSize: 5.6, overflow: "linebreak", cellPadding: 1.1, valign: "top" },
    headStyles: { fillColor: [88, 28, 135], fontSize: 5.8 },
    margin: { top: 12, left: 8, right: 8, bottom: 12 },
    // Anchos fijos por clave (no por posición) para que no se descuadren si cambia el orden.
    columnStyles: Object.fromEntries(Object.entries(PDF_WIDTHS)
      .map(([key, cellWidth]) => [INVENTORY_COLUMNS.findIndex(([k]) => k === key), { cellWidth }])),
    didDrawPage: (data) => {
      doc.setFontSize(8);
      doc.text(`Página ${data.pageNumber}`, pageWidth - 24, doc.internal.pageSize.getHeight() - 6);
    },
  });
  doc.save(filename);
}
