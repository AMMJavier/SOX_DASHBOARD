-- =====================================================================
--  Assets: fusiona equipos duplicados por SERIAL + IP + MÁSCARA + MAC.
--
--  Caso: una carga trajo el mismo equipo con otro fabricante, plataforma,
--  tipo u hostname (p. ej. "Hpe Aruba Networking" -> "Hpe Aruba Central
--  Networking") y se creó como equipo nuevo.
--
--  Son el mismo equipo si tienen IGUALES los cuatro datos:
--    serial (sin espacios, sin importar mayúsculas), IP, máscara y MAC
--    (MAC sin separadores: dc:b7:ac = DC-B7-AC = DCB7AC).
--  El fabricante, la plataforma, el tipo y el hostname NO se comparan.
--
--  En cada grupo:
--    - se conserva el ID más pequeño (el registro original);
--    - cada campo toma el valor de la copia más reciente que lo trae
--      (los vacíos, '-' y EOS 2099-12-31 no pisan datos);
--    - las copias se eliminan.
--  El trigger de auditoría registra todo en el historial con origen
--  FUSION_SERIAL_RED.
--
--  1) Ejecuta primero solo la VISTA PREVIA (sección 1) y revísala.
--  2) Ejecuta el script completo. Para probar sin guardar, cambia el
--     COMMIT final por ROLLBACK.
--  Se puede ejecutar varias veces: si ya no hay duplicados no cambia nada.
-- =====================================================================

SET search_path TO public;

-- ---------------------------------------------------------------------
-- 1. VISTA PREVIA: grupos que se van a unir.
-- ---------------------------------------------------------------------
WITH base AS (
    SELECT d.*,
           REGEXP_REPLACE(UPPER(COALESCE(serial, '')), '[[:space:]]', '', 'g') || '|' ||
           UPPER(TRIM(COALESCE(ip, ''))) || '|' || TRIM(COALESCE(mask, '')) || '|' ||
           REGEXP_REPLACE(UPPER(COALESCE(mac, '')), '[^0-9A-F]', '', 'g') AS clave
      FROM inventario_dispositivos d
     WHERE UPPER(TRIM(COALESCE(serial, ''))) NOT IN ('', '-', 'N/A', 'NA', 'S/N', 'SIN SERIAL', 'UNKNOWN', '0', 'NULL')
)
SELECT MIN(serial)                                        AS serial,
       MIN(ip)                                            AS ip,
       MIN(mask)                                          AS mascara,
       MIN(mac)                                           AS mac,
       COUNT(*)                                           AS copias,
       MIN(id)                                            AS id_que_queda,
       STRING_AGG(id::TEXT, ', ' ORDER BY id)             AS ids,
       STRING_AGG(DISTINCT fabricante, ' / ')             AS fabricantes,
       STRING_AGG(DISTINCT plataforma, ' / ')             AS plataformas,
       STRING_AGG(DISTINCT tipo, ' / ')                   AS tipos,
       STRING_AGG(DISTINCT dispositivo, ' / ')            AS hostnames
  FROM base
 GROUP BY clave
HAVING COUNT(*) > 1
 ORDER BY MIN(dispositivo), MIN(id);

-- ---------------------------------------------------------------------
-- 2. FUSIÓN
-- ---------------------------------------------------------------------
BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'FUSION_SERIAL_RED', true);

DROP TABLE IF EXISTS pg_temp.grupo_red;
CREATE TEMP TABLE grupo_red AS
SELECT id, MIN(id) OVER (PARTITION BY clave) AS keep_id, COUNT(*) OVER (PARTITION BY clave) AS copias
  FROM (
    SELECT id,
           REGEXP_REPLACE(UPPER(COALESCE(serial, '')), '[[:space:]]', '', 'g') || '|' ||
           UPPER(TRIM(COALESCE(ip, ''))) || '|' || TRIM(COALESCE(mask, '')) || '|' ||
           REGEXP_REPLACE(UPPER(COALESCE(mac, '')), '[^0-9A-F]', '', 'g') AS clave
      FROM inventario_dispositivos
     WHERE UPPER(TRIM(COALESCE(serial, ''))) NOT IN ('', '-', 'N/A', 'NA', 'S/N', 'SIN SERIAL', 'UNKNOWN', '0', 'NULL')
  ) x;
DELETE FROM grupo_red WHERE copias = 1;

DO $$
DECLARE
    v_sets     TEXT;
    v_grupos   INTEGER;
    v_borrados INTEGER;
BEGIN
    SELECT COUNT(DISTINCT keep_id) INTO v_grupos FROM grupo_red;
    IF v_grupos = 0 THEN
        RAISE NOTICE 'Serial + red: sin duplicados';
        RETURN;
    END IF;

    -- Cada columna toma el valor de la copia más reciente que lo informa.
    SELECT STRING_AGG(format(
               '%1$I = COALESCE((SELECT d.%1$I FROM inventario_dispositivos d
                                 JOIN grupo_red g ON g.id = d.id
                                 WHERE g.keep_id = t.id AND %2$s
                                 ORDER BY d.id DESC LIMIT 1), t.%1$I)',
               column_name,
               CASE WHEN data_type = 'date'
                    THEN format('d.%I <> DATE ''2099-12-31''', column_name)
                    ELSE format('NULLIF(TRIM(d.%1$I::TEXT), '''') IS NOT NULL AND TRIM(d.%1$I::TEXT) <> ''-''', column_name)
               END), ', ' ORDER BY ordinal_position)
      INTO v_sets
      FROM information_schema.columns
     WHERE table_schema = current_schema()
       AND table_name = 'inventario_dispositivos'
       AND column_name <> 'id';

    EXECUTE 'UPDATE inventario_dispositivos t SET ' || v_sets ||
            ' WHERE t.id IN (SELECT DISTINCT keep_id FROM grupo_red)';

    DELETE FROM inventario_dispositivos
     WHERE id IN (SELECT id FROM grupo_red WHERE id <> keep_id);
    GET DIAGNOSTICS v_borrados = ROW_COUNT;

    RAISE NOTICE 'Serial + red: % grupos fusionados, % copias eliminadas', v_grupos, v_borrados;
END;
$$;

-- Resultado: cómo quedaron los equipos que se unieron.
SELECT d.id, d.fabricante, d.serial, d.ip, d.mask, d.mac, d.plataforma, d.tipo, d.dispositivo
  FROM inventario_dispositivos d
 WHERE d.id IN (SELECT DISTINCT keep_id FROM grupo_red)
 ORDER BY d.dispositivo, d.id;

COMMIT;
