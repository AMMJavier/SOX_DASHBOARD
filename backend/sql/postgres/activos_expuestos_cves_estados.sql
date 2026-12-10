-- =====================================================================
--  Activos expuestos > CVEs - cambio al semáforo de 4 estados
--      Mitigado (verde) · Mitigado temporalmente (amarillo)
--      Pendiente (rojo) · En validación (naranja)
--  Ejecutar UNA vez en la base donde ya existe expuestos_cves:
--      psql -h <host> -U <usuario> -d <base> -f activos_expuestos_cves_estados.sql
--  Todo va en una transacción: si algo falla no se cambia nada.
--  Cada fila que cambia de estado queda en expuestos_cve_auditoria (evento MIGRACION_ESTADO).
--  Las reglas son las mismas que estado_desde_texto() en
--  backend/services/activos_expuestos/cves.py.
-- =====================================================================

SET search_path TO public;

BEGIN;

ALTER TABLE expuestos_cves DROP CONSTRAINT IF EXISTS expuestos_cves_estado_chk;

WITH antes AS (
    SELECT id, estado,
           regexp_replace(translate(lower(trim(COALESCE(estado_reportado, ''))), 'áéíóúü', 'aeiouu'), '\s+', ' ', 'g') AS t,
           aplicabilidad, correlacion_estado, COALESCE(TRIM(accion_preventiva), '') AS accion
    FROM expuestos_cves
),
nuevo AS (
    SELECT id, estado AS anterior,
           CASE
               WHEN t ~ '(^|[^a-z0-9_])(no|sin) mitig|pendiente|abierto|en riesgo|sin atender' THEN 'PENDIENTE'
               WHEN t LIKE '%temporal%' THEN 'MITIGADO_TEMPORAL'
               WHEN t ~ 'mitigad|remediad|corregid|cerrad|resuelt|parchad' THEN 'MITIGADO'
               WHEN t ~ 'valid|revis|verific|analisis|evaluac|proceso' THEN 'EN_VALIDACION'
               WHEN aplicabilidad = 'APLICABLE' AND correlacion_estado = 'CONFIRMADA' AND accion = '' THEN 'PENDIENTE'
               ELSE 'EN_VALIDACION'
           END AS estado
    FROM antes
),
cambio AS (
    UPDATE expuestos_cves c SET estado = n.estado, actualizado_en = NOW()
    FROM nuevo n
    WHERE c.id = n.id AND c.estado IS DISTINCT FROM n.estado
    RETURNING c.id, n.anterior, n.estado
)
INSERT INTO expuestos_cve_auditoria (cve_id, usuario, evento, anterior, nuevo, comentario)
SELECT id, 'sistema', 'MIGRACION_ESTADO', jsonb_build_object('estado', anterior), jsonb_build_object('estado', estado),
       'Cambio al semáforo de 4 estados (Mitigado, Mitigado temporalmente, Pendiente, En validación)'
FROM cambio;

ALTER TABLE expuestos_cves ALTER COLUMN estado SET DEFAULT 'EN_VALIDACION';
ALTER TABLE expuestos_cves ADD CONSTRAINT expuestos_cves_estado_chk
    CHECK (estado IN ('PENDIENTE', 'EN_VALIDACION', 'MITIGADO_TEMPORAL', 'MITIGADO'));

COMMIT;

-- Resultado:
SELECT estado, COUNT(*) AS filas FROM expuestos_cves GROUP BY estado ORDER BY estado;
