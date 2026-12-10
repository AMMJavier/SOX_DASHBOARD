/*
 * Verificación previa a "vite build": recorre todos los imports desde src/main.jsx y
 * comprueba que cada archivo exista, que exporte lo que se importa y que los paquetes
 * estén instalados. Útil antes de subir o borrar archivos en el servidor.
 *
 * Uso (desde frontend/):   node scripts/verificar-imports.cjs
 */
const fs = require("fs");
const path = require("path");
const { parse } = require("@babel/parser");

const ROOT = path.resolve(__dirname, "..");
const ENTRY = path.join(ROOT, "src", "main.jsx");
const EXTENSIONS = ["", ".jsx", ".js", ".ts", ".tsx", "/index.jsx", "/index.js"];
const ASSET = /\.(css|svg|png|jpe?g|gif|webp|json)$/i;

const astCache = new Map();
function ast(file) {
  if (!astCache.has(file)) {
    astCache.set(file, parse(fs.readFileSync(file, "utf8"), { sourceType: "module", plugins: ["jsx"] }));
  }
  return astCache.get(file);
}

function resolveLocal(from, spec) {
  const base = path.resolve(path.dirname(from), spec);
  return EXTENSIONS.map((e) => base + e).find((f) => fs.existsSync(f) && fs.statSync(f).isFile());
}

function exportsOf(file) {
  const names = new Set();
  for (const node of ast(file).program.body) {
    if (node.type === "ExportDefaultDeclaration") names.add("default");
    if (node.type === "ExportNamedDeclaration") {
      const d = node.declaration;
      if (d?.id) names.add(d.id.name);
      (d?.declarations || []).forEach((x) => names.add(x.id.name));
      (node.specifiers || []).forEach((s) => names.add(s.exported.name));
    }
    if (node.type === "ExportAllDeclaration") names.add("*");
  }
  return names;
}

function packageName(spec) {
  const parts = spec.split("/");
  return spec.startsWith("@") ? parts.slice(0, 2).join("/") : parts[0];
}

const errors = [];
const seen = new Set();
const queue = [ENTRY];
while (queue.length) {
  const file = queue.pop();
  if (seen.has(file)) continue;
  seen.add(file);
  let tree;
  try {
    tree = ast(file);
  } catch (err) {
    errors.push(`${path.relative(ROOT, file)}: error de sintaxis: ${err.message}`);
    continue;
  }
  for (const node of tree.program.body) {
    if (!["ImportDeclaration", "ExportNamedDeclaration", "ExportAllDeclaration"].includes(node.type) || !node.source) continue;
    const spec = node.source.value;
    const where = `${path.relative(ROOT, file)}:${node.loc.start.line}`;
    if (spec.startsWith(".")) {
      if (ASSET.test(spec)) {
        if (!fs.existsSync(path.resolve(path.dirname(file), spec))) errors.push(`${where}: no existe ${spec}`);
        continue;
      }
      const target = resolveLocal(file, spec);
      if (!target) {
        errors.push(`${where}: no existe el archivo "${spec}"`);
        continue;
      }
      queue.push(target);
      if (node.type !== "ImportDeclaration") continue;
      const available = exportsOf(target);
      for (const s of node.specifiers) {
        const name = s.type === "ImportDefaultSpecifier" ? "default" : s.type === "ImportSpecifier" ? s.imported.name : null;
        if (name && !available.has(name) && !available.has("*")) {
          errors.push(`${where}: "${path.relative(ROOT, target)}" no exporta "${name}"`);
        }
      }
    } else if (!fs.existsSync(path.join(ROOT, "node_modules", packageName(spec)))) {
      errors.push(`${where}: paquete no instalado "${packageName(spec)}"`);
    }
  }
}

console.log(`Archivos revisados: ${seen.size}`);
if (errors.length) {
  console.log(`\n${errors.length} problema(s):`);
  errors.forEach((e) => console.log("  - " + e));
  process.exit(1);
}
console.log("Sin problemas de imports.");
