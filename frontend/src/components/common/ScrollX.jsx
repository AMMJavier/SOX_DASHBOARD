import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";

/**
 * Contenedor con desplazamiento horizontal cuya barra queda pegada al borde inferior de la
 * pantalla mientras la tabla está a la vista (no hace falta bajar hasta el final de la tabla).
 * La barra propia del contenedor se oculta; la barra fija mueve el contenido y viceversa.
 */
export default function ScrollX({ children, className = "" }) {
  const boxRef = useRef(null);
  const barRef = useRef(null);
  const [size, setSize] = useState({ scroll: 0, client: 0 });

  const measure = useCallback(() => {
    const box = boxRef.current;
    if (!box) return;
    setSize((prev) => (prev.scroll === box.scrollWidth && prev.client === box.clientWidth
      ? prev
      : { scroll: box.scrollWidth, client: box.clientWidth }));
  }, []);

  // Se mide en cada render (cambian filas o columnas) y cuando cambia el tamaño de la ventana.
  useLayoutEffect(measure);
  useEffect(() => {
    const box = boxRef.current;
    if (!box || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    if (box.firstElementChild) observer.observe(box.firstElementChild);
    return () => observer.disconnect();
  }, [measure]);

  const sync = (from, to) => {
    if (from.current && to.current && to.current.scrollLeft !== from.current.scrollLeft) {
      to.current.scrollLeft = from.current.scrollLeft;
    }
  };
  const desborda = size.scroll > size.client + 1;
  // Al aparecer, la barra fija toma la posición actual del contenido.
  useEffect(() => { if (desborda) sync(boxRef, barRef); }, [desborda]);

  return (
    <div className={className}>
      <div ref={boxRef} onScroll={() => sync(boxRef, barRef)}
        className="overflow-x-auto [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
        {children}
      </div>
      {desborda && (
        <div ref={barRef} onScroll={() => sync(barRef, boxRef)} aria-hidden="true"
          className="sticky bottom-0 z-20 overflow-x-auto border-t border-slate-200 bg-white/95">
          <div style={{ width: size.scroll, height: 1 }} />
        </div>
      )}
    </div>
  );
}
