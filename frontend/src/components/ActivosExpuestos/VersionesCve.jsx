/** Versiones de un CVE por ítems: tabla por producto o sistema, versiones del inventario y versión corregida.
 *  Los textos se guardan como siempre; aquí solo se ordenan para leerlos. Si un texto no tiene
 *  un formato reconocible (seguimiento en Excel), se muestra tal cual, sin perder nada. */

// «8.2.35», «8.2.*», «3.15.0rc2», «2.0-beta9», «8u511b33-perf»
const V = "\\d+(?:\\.\\d+)*(?:\\.\\*|-?[A-Za-z]\\w*(?:-[A-Za-z]\\w*)?)?";
const RANGO = new RegExp(`^(?:(.*?)\\s+)??(?:(${V})\\s*[–—]\\s*antes de\\s+(${V})|(${V})\\s*[–—-]\\s*(${V})|anteriores a\\s+(${V})|(${V})\\s*<\\s*(${V})|(${V}) y posteriores|(${V}))$`, "i");
const POR_SISTEMA = /^(.*?)\s*anteriores a (\S+) \((.+)\)$/i;
const ESTADO_SISTEMA = /^(.+?):\s*(afectado, sin corrección publicada|no afectado)$/i;

/** Separa por «;» o salto de línea, sin cortar lo que está entre paréntesis. */
export function partes(texto) {
  const salida = [];
  let nivel = 0;
  let actual = "";
  for (const ch of String(texto ?? "")) {
    if (ch === "(") nivel += 1;
    if (ch === ")") nivel = Math.max(0, nivel - 1);
    if (ch === "\n" || (ch === ";" && nivel === 0)) {
      salida.push(actual);
      actual = "";
      nivel = 0;
    } else actual += ch;
  }
  salida.push(actual);
  return salida.map((p) => p.trim()).filter(Boolean);
}

const LISTA = /^((?:.*?\s)??)(\d+(?:\.\d+)+[\w.+~-]*(?:\s*\([^)]*\))?(?:\s+\/\s+\d+(?:\.\d+)+[\w.+~-]*(?:\s*\([^)]*\))?)*)\s*(.*)$/s;

/** «PHP 5.4.16 / 4.3.9 observadas (…)» -> { items: ["PHP 5.4.16", "PHP 4.3.9"], nota: "observadas (…)" } */
export function listaVersiones(texto) {
  const t = String(texto ?? "").trim();
  if (!t) return { items: [], nota: "" };
  if (t.includes("\n")) return { items: partes(t), nota: "" };
  const m = t.match(LISTA);
  if (!m) return { items: [], nota: t };
  const producto = m[1].trim();
  return { items: m[2].split(/\s+\/\s+/).map((v) => `${producto} ${v}`.trim()), nota: m[3].replace(/^[;,]\s*/, "").trim() };
}

const rama = (v) => String(v).split(".").slice(0, 2).join(".");

/** Filas { nombre, afectadas, corregida, estado } o null si algún ítem no tiene un formato conocido. */
export function filasVersiones(trama, corregida) {
  const items = partes(trama);
  if (!items.length) return null;
  const fijas = String(corregida ?? "").match(/\d+(?:\.\d+)+/g) ?? [];
  let producto = "";
  const filas = [];
  for (const t of items) {
    let m = t.match(POR_SISTEMA);
    if (m) {
      producto = m[1].trim() || producto;
      filas.push({ nombre: m[3], paquete: producto, afectadas: `Anteriores a ${m[2]}`, corregida: m[2], estado: "AFECTADO" });
      continue;
    }
    m = t.match(ESTADO_SISTEMA);
    if (m) {
      const afectado = m[2].toLowerCase() !== "no afectado";
      filas.push({ nombre: m[1], paquete: producto, afectadas: afectado ? "Todas" : "Ninguna",
        corregida: afectado ? "Sin corrección publicada" : "No requiere", estado: afectado ? "AFECTADO" : "NO_AFECTADO" });
      continue;
    }
    m = t.match(RANGO);
    if (!m) return null;
    const prefijo = m[1] ?? "";
    // Una frase («posteriores a 3.2») no es un producto con su versión.
    if (/\b(desde|posterior\w*|anterior\w*|hasta|menor\w*|mayor\w*|igual\w*|inferior\w*|superior\w*|antes)\b/i.test(prefijo)) return null;
    producto = prefijo.trim() || producto;
    const desde = m[2] ?? m[4] ?? m[7] ?? m[9] ?? m[10];
    const fija = m[3] ?? m[6] ?? m[8] ?? fijas.find((f) => rama(f) === rama(m[5] ?? desde));
    filas.push({ nombre: producto || "—", afectadas: m[7] ? `${m[7]}, anteriores a ${m[8]}` : t.slice(prefijo.length).trim().replace(/^a/, "A").replace(/\.\*(?=\s*[–—])/, ".0"), corregida: fija ?? "—", estado: "AFECTADO" });
  }
  return filas;
}

function Vinetas({ items }) {
  return (
    <ul className="mt-1 list-disc space-y-1 pl-4 text-sm text-slate-800">
      {items.map((t, i) => <li key={`${i}-${t}`} className="break-words">{t}</li>)}
    </ul>
  );
}

function Caja({ label, children }) {
  return (
    <div className="rounded-xl bg-slate-50 p-3 sm:col-span-2">
      <p className="text-xs font-medium text-slate-500">{label}</p>
      {children}
    </div>
  );
}

function Lista({ texto }) {
  const { items, nota } = listaVersiones(texto);
  return (
    <>
      {items.length > 0 && <Vinetas items={items} />}
      {nota && <p className={items.length ? "mt-1 text-xs text-slate-500" : "mt-1 text-sm text-slate-800"}>{nota}</p>}
      {!items.length && !nota && <p className="mt-1 text-sm text-slate-800">—</p>}
    </>
  );
}

const ESTADO = {
  AFECTADO: ["Afectado", "bg-red-100 text-red-700"],
  NO_AFECTADO: ["No afectado", "bg-emerald-100 text-emerald-700"],
};

/** Impacto: una consecuencia por ítem. */
export function ImpactoCve({ texto }) {
  const items = String(texto ?? "").split("\n").map((t) => t.trim()).filter(Boolean);
  return <Caja label="Impacto (qué consigue un atacante)">{items.length ? <Vinetas items={items} /> : <p className="mt-1 text-sm text-slate-800">—</p>}</Caja>;
}

export default function VersionesCve({ item }) {
  const filas = filasVersiones(item.trama_version_afectada, item.version_corregida);
  const sueltas = filas ? [] : partes(item.trama_version_afectada);
  return (
    <>
      <Caja label="Versiones afectadas">
        {filas && (
          <div className="mt-2 overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 text-slate-500">
                <tr>{["Producto / sistema", "Versiones afectadas", "Versión corregida", "Estado"].map((c) => <th key={c} className="px-2 py-2 font-semibold">{c}</th>)}</tr>
              </thead>
              <tbody>
                {filas.map((f, i) => (
                  <tr key={`${i}-${f.nombre}`} className="border-t border-slate-100 align-top text-slate-700">
                    <td className="px-2 py-1.5">
                      <span className="font-semibold text-slate-800">{f.nombre}</span>
                      {f.paquete && <span className="block text-[11px] text-slate-500">{f.paquete}</span>}
                    </td>
                    <td className="px-2 py-1.5">{f.afectadas}</td>
                    <td className="px-2 py-1.5">{f.corregida}</td>
                    <td className="px-2 py-1.5">
                      <span className={`inline-block whitespace-nowrap rounded-full px-2 py-0.5 text-[11px] font-semibold ${ESTADO[f.estado][1]}`}>{ESTADO[f.estado][0]}</span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {sueltas.length > 1 && <Vinetas items={sueltas} />}
        {sueltas.length === 1 && <p className="mt-1 break-words text-sm text-slate-800">{sueltas[0]}</p>}
        {!filas && !sueltas.length && <p className="mt-1 text-sm text-slate-800">—</p>}
      </Caja>
      <Caja label="Versiones en nuestros equipos"><Lista texto={item.versiones_afectadas} /></Caja>
      <Caja label="Versión corregida"><Lista texto={item.version_corregida} /></Caja>
    </>
  );
}
