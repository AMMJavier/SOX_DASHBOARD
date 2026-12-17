-- =====================================================================
--  Assets: aplica a los equipos YA REGISTRADOS la regla de EOS / soporte.
--
--  Misma regla que la carga y la edición web (upload.py):
--    - EOS fuera de rango (antes de 1990 o después de 2099-12-31)
--      -> queda 2099-12-31 ("EOS sin definir").
--    - Soporte Fabricante, calculado desde el EOS:
--        EOS 2099-12-31 (sin definir) -> Vigente
--        EOS hoy o futuro             -> Vigente
--        EOS ya pasado                -> No Vigente
--  El trigger de auditoría deja cada cambio en el historial con origen
--  REGLA_EOS_SOPORTE.
--
--  1) Ejecuta primero solo la VISTA PREVIA (sección 1).
--  2) Ejecuta el script completo. Para probar sin guardar, cambia el
--     COMMIT final por ROLLBACK.
--  Se puede ejecutar varias veces (por ejemplo, para pasar a No Vigente
--  los equipos cuyo EOS ya venció).
-- =====================================================================

SET search_path TO public;

-- ---------------------------------------------------------------------
-- 1. VISTA PREVIA: qué cambiaría.
-- ---------------------------------------------------------------------
WITH calc AS (
    SELECT id, dispositivo, serial, eos, soporte_fabricante,
           CASE WHEN eos IS NULL OR eos < DATE '1990-01-01' OR eos > DATE '2099-12-31'
                THEN DATE '2099-12-31' ELSE eos END AS eos_nuevo
      FROM inventario_dispositivos
)
SELECT id, dispositivo, serial,
       eos                AS eos_actual,
       eos_nuevo,
       soporte_fabricante AS soporte_actual,
       CASE WHEN eos_nuevo >= CURRENT_DATE THEN 'Vigente' ELSE 'No Vigente' END AS soporte_nuevo
  FROM calc
 WHERE eos IS DISTINCT FROM eos_nuevo
    OR COALESCE(soporte_fabricante, '') <>
       CASE WHEN eos_nuevo >= CURRENT_DATE THEN 'Vigente' ELSE 'No Vigente' END
 ORDER BY id;

-- ---------------------------------------------------------------------
-- 2. APLICAR
-- ---------------------------------------------------------------------
BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'REGLA_EOS_SOPORTE', true);

-- EOS fuera de rango -> EOS sin definir.
UPDATE inventario_dispositivos
   SET eos = DATE '2099-12-31'
 WHERE eos IS NULL OR eos < DATE '1990-01-01' OR eos > DATE '2099-12-31';

-- Soporte según el EOS (2099-12-31 también es >= hoy, por eso queda Vigente).
UPDATE inventario_dispositivos
   SET soporte_fabricante = CASE WHEN eos >= CURRENT_DATE THEN 'Vigente' ELSE 'No Vigente' END
 WHERE COALESCE(soporte_fabricante, '') <>
       CASE WHEN eos >= CURRENT_DATE THEN 'Vigente' ELSE 'No Vigente' END;

-- Resumen.
SELECT CASE WHEN eos = DATE '2099-12-31' THEN 'EOS sin definir'
            WHEN eos >= CURRENT_DATE THEN 'EOS vigente' ELSE 'EOS vencido' END AS eos,
       COALESCE(soporte_fabricante, '(vacío)') AS soporte_fabricante,
       COUNT(*) AS equipos
  FROM inventario_dispositivos
 GROUP BY 1, 2
 ORDER BY 1, 2;

COMMIT;
