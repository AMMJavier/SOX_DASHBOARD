-- =====================================================================
--  Activos expuestos - columna Comentario y equipos dados de baja
--
--      psql -h <host> -U <usuario> -d <base> -f activos_expuestos_comentario.sql
--  Es idempotente: puede volver a ejecutarse sin perder ni cambiar datos.
-- =====================================================================

SET search_path TO public;

BEGIN;

-- 1. La columna. Si ya existe, PostgreSQL avisa y no la toca.
ALTER TABLE aplicaciones_expuestas_activos
    ADD COLUMN IF NOT EXISTS comentario VARCHAR(1000);

COMMENT ON COLUMN aplicaciones_expuestas_activos.comentario IS
    'Observación del equipo o de la aplicación. "DADO DE BAJA" en todas las filas = equipo dado de baja.';

-- 2. Los 7 equipos dados de baja. Solo llena los que no tienen comentario.
UPDATE aplicaciones_expuestas_activos
   SET comentario = 'DADO DE BAJA'
 WHERE LOWER(TRIM(equipo)) IN (
           'server_dgccias01', 'server_dgcoper', 'server_pgcccmias168', 'server_pgcccognosps',
           'server_pgdcportalfina', 'tagen.3party.claro.com.ec', 'taval.3party.claro.com.ec')
   AND TRIM(COALESCE(comentario, '')) = '';

COMMIT;

-- 3. Comprobación: deben salir los 7 equipos con su comentario.
SELECT equipo, ip_publica, ip_principal, comentario
  FROM aplicaciones_expuestas_activos
 WHERE comentario ~* 'dad[oa]s? de baja'
 ORDER BY LOWER(equipo);
