-- =====================================================================
--  Assets: nueva columna SOPORTE y separación de ESTADO.
--
--  Antes:  estado = 'Activo/Vigente', 'Inactivo/No Vigente', 'Obsoluto/No Vigente'...
--  Ahora:  estado  = palabra antes de la barra: Activo, Inactivo, Obsoleto, Retirado
--          soporte = Vigente | No Vigente
--
--  - 'Obsoluto(s)' y 'Obsoletos' pasan a 'Obsoleto'.
--  - Si lo que va después de la barra no es Vigente/No Vigente (Dañado, Rma,
--    Obsoleto...), el soporte queda vacío y el valor original se añade al
--    comentario como "Estado anterior: Inactivo/Dañado" para no perderlo.
--  - El trigger de auditoría registra cada cambio con origen MIGRACION_SOPORTE.
--
--  Ejecutar una sola vez:
--      psql -h <host> -U <usuario> -d <base> -f assets_soporte.sql
--  Es idempotente: si se vuelve a ejecutar no cambia nada.
-- =====================================================================

SET search_path TO public;

BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'MIGRACION_SOPORTE', true);

ALTER TABLE inventario_dispositivos ADD COLUMN IF NOT EXISTS soporte VARCHAR(20);

-- Vista previa: valores actuales que se van a transformar.
SELECT estado, COUNT(*) AS cantidad
FROM inventario_dispositivos
WHERE POSITION('/' IN estado) > 0
   OR LOWER(TRIM(estado)) IN ('obsoletos', 'obsoluto', 'obsolutos')
GROUP BY estado
ORDER BY estado;

-- Todas las expresiones del SET leen el valor ANTERIOR de estado.
UPDATE inventario_dispositivos
SET
    soporte = CASE LOWER(TRIM(SPLIT_PART(estado, '/', 2)))
                  WHEN 'vigente' THEN 'Vigente'
                  WHEN 'no vigente' THEN 'No Vigente'
                  ELSE soporte
              END,
    comentario = CASE
                  WHEN POSITION('/' IN estado) > 0
                   AND LOWER(TRIM(SPLIT_PART(estado, '/', 2))) NOT IN ('vigente', 'no vigente', '')
                  THEN LEFT(CONCAT_WS(' | ', NULLIF(TRIM(comentario), ''), 'Estado anterior: ' || TRIM(estado)), 500)
                  ELSE comentario
              END,
    estado = CASE LOWER(TRIM(SPLIT_PART(estado, '/', 1)))
                  WHEN 'activo' THEN 'Activo'
                  WHEN 'activos' THEN 'Activo'
                  WHEN 'inactivo' THEN 'Inactivo'
                  WHEN 'inactivos' THEN 'Inactivo'
                  WHEN 'obsoleto' THEN 'Obsoleto'
                  WHEN 'obsoletos' THEN 'Obsoleto'
                  WHEN 'obsoluto' THEN 'Obsoleto'
                  WHEN 'obsolutos' THEN 'Obsoleto'
                  WHEN 'retirado' THEN 'Retirado'
                  WHEN 'retirados' THEN 'Retirado'
                  ELSE INITCAP(TRIM(SPLIT_PART(estado, '/', 1)))
              END
WHERE POSITION('/' IN estado) > 0
   OR LOWER(TRIM(estado)) IN ('obsoletos', 'obsoluto', 'obsolutos');

-- Resultado: estado + soporte después de la migración.
SELECT estado, COALESCE(soporte, '(vacío)') AS soporte, COUNT(*) AS cantidad
FROM inventario_dispositivos
GROUP BY estado, soporte
ORDER BY estado, soporte;

COMMIT;
