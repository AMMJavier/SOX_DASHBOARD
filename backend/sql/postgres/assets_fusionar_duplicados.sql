-- =====================================================================
--  Assets: fusiona equipos duplicados de inventario_dispositivos.
--
--  Se usan los mismos criterios que la carga (upload.py, find_existing_device):
--    1. Fabricante + Serial
--    2. MAC (sin separadores, mayúsculas)
--    3. Nombre del dispositivo
--  En cada grupo:
--    - se conserva el ID más pequeño;
--    - cada campo toma el último valor informado (el de la copia más reciente
--      que lo trae); los vacíos, '-' y EOS 2099-12-31 no pisan datos;
--    - las copias se eliminan.
--  No se fusiona un grupo si sus equipos tienen seriales o MACs distintos:
--  son equipos diferentes con el mismo nombre.
--  Al final el contador de ID continúa desde el ID más alto que quede.
--  El trigger de auditoría registra todo con origen FUSION_DUPLICADOS.
--
--  1) Ejecuta primero solo la VISTA PREVIA (sección 1) para revisar.
--  2) Ejecuta el script completo:
--        psql -h <host> -U <usuario> -d <base> -f assets_fusionar_duplicados.sql
--     Para probar sin guardar, cambia el COMMIT final por ROLLBACK.
--  Es idempotente: si ya no hay duplicados no cambia nada.
-- =====================================================================

SET search_path TO public;

-- ---------------------------------------------------------------------
-- 1. VISTA PREVIA: nombres de dispositivo repetidos.
-- ---------------------------------------------------------------------
SELECT UPPER(TRIM(dispositivo)) AS dispositivo,
       COUNT(*)                 AS copias,
       MIN(id)                  AS id_que_queda,
       STRING_AGG(id::TEXT, ', ' ORDER BY id) AS ids
FROM inventario_dispositivos
WHERE NULLIF(TRIM(dispositivo), '') IS NOT NULL
GROUP BY UPPER(TRIM(dispositivo))
HAVING COUNT(*) > 1
ORDER BY copias DESC, dispositivo;

-- ---------------------------------------------------------------------
-- 2. FUSIÓN
-- ---------------------------------------------------------------------
BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'FUSION_DUPLICADOS', true);

-- p_clave: expresión que agrupa; p_filtro: filas con esa clave confiable.
CREATE OR REPLACE FUNCTION pg_temp.fusionar_duplicados(p_paso TEXT, p_clave TEXT, p_filtro TEXT)
RETURNS TEXT
LANGUAGE plpgsql
AS $$
DECLARE
    v_invalidos CONSTANT TEXT := $i$('', '-', 'N/A', 'NA', 'S/N', 'SIN SERIAL', 'UNKNOWN', '0', 'NULL')$i$;
    v_mac       CONSTANT TEXT := $m$REGEXP_REPLACE(UPPER(COALESCE(d.mac, '')), '[^0-9A-F]', '', 'g')$m$;
    v_sets      TEXT;
    v_grupos    INTEGER;
    v_borrados  INTEGER;
BEGIN
    DROP TABLE IF EXISTS pg_temp.grupo;
    EXECUTE format(
        'CREATE TEMP TABLE grupo AS
         SELECT id, MIN(id) OVER (PARTITION BY clave) AS keep_id
         FROM (SELECT d.id, %s AS clave FROM inventario_dispositivos d WHERE %s) x',
        p_clave, p_filtro);

    -- Grupos de un solo equipo: nada que fusionar.
    DELETE FROM grupo WHERE keep_id IN (
        SELECT keep_id FROM grupo GROUP BY keep_id HAVING COUNT(*) = 1);

    -- Seriales o MACs distintos dentro del grupo: son equipos diferentes.
    EXECUTE format(
        'DELETE FROM grupo WHERE keep_id IN (
             SELECT g.keep_id
             FROM grupo g JOIN inventario_dispositivos d ON d.id = g.id
             GROUP BY g.keep_id
             HAVING COUNT(DISTINCT CASE
                        WHEN UPPER(TRIM(COALESCE(d.serial, ''''))) NOT IN %1$s
                         AND UPPER(TRIM(COALESCE(d.fabricante, ''''))) NOT IN %1$s
                        THEN UPPER(TRIM(d.fabricante)) || ''|'' || UPPER(TRIM(d.serial)) END) > 1
                 OR COUNT(DISTINCT CASE WHEN LENGTH(%2$s) = 12 THEN %2$s END) > 1)',
        v_invalidos, v_mac);

    SELECT COUNT(DISTINCT keep_id) INTO v_grupos FROM grupo;
    IF v_grupos = 0 THEN
        RETURN p_paso || ': sin duplicados';
    END IF;

    -- Cada columna toma el valor de la copia más reciente que lo informa.
    SELECT STRING_AGG(format(
               '%1$I = COALESCE((SELECT d.%1$I FROM inventario_dispositivos d
                                 JOIN grupo g ON g.id = d.id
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
            ' WHERE t.id IN (SELECT DISTINCT keep_id FROM grupo)';

    DELETE FROM inventario_dispositivos
    WHERE id IN (SELECT id FROM grupo WHERE id <> keep_id);
    GET DIAGNOSTICS v_borrados = ROW_COUNT;

    RETURN format('%s: %s grupos fusionados, %s copias eliminadas', p_paso, v_grupos, v_borrados);
END;
$$;

-- Paso 1: Fabricante + Serial.
SELECT pg_temp.fusionar_duplicados(
    'Fabricante + Serial',
    $$UPPER(TRIM(d.fabricante)) || '|' || UPPER(TRIM(d.serial))$$,
    $$UPPER(TRIM(COALESCE(d.serial, ''))) NOT IN ('', '-', 'N/A', 'NA', 'S/N', 'SIN SERIAL', 'UNKNOWN', '0', 'NULL')
      AND UPPER(TRIM(COALESCE(d.fabricante, ''))) NOT IN ('', '-', 'N/A', 'NA', 'S/N', 'SIN SERIAL', 'UNKNOWN', '0', 'NULL')$$
);

-- Paso 2: MAC.
SELECT pg_temp.fusionar_duplicados(
    'MAC',
    $$REGEXP_REPLACE(UPPER(COALESCE(d.mac, '')), '[^0-9A-F]', '', 'g')$$,
    $$LENGTH(REGEXP_REPLACE(UPPER(COALESCE(d.mac, '')), '[^0-9A-F]', '', 'g')) = 12
      AND REGEXP_REPLACE(UPPER(COALESCE(d.mac, '')), '[^0-9A-F]', '', 'g') !~ '^0+$'$$
);

-- Paso 3: nombre del dispositivo.
SELECT pg_temp.fusionar_duplicados(
    'Dispositivo',
    $$UPPER(TRIM(d.dispositivo))$$,
    $$UPPER(TRIM(COALESCE(d.dispositivo, ''))) NOT IN ('', '-', 'N/A', 'NA', 'S/N', 'SIN SERIAL', 'UNKNOWN', '0', 'NULL')$$
);

-- El próximo equipo nuevo toma el ID siguiente al más alto que quedó.
SELECT setval(pg_get_serial_sequence('inventario_dispositivos', 'id'),
              COALESCE((SELECT MAX(id) FROM inventario_dispositivos), 1)) AS siguiente_id_menos_uno;

-- Resultado: no debería quedar ningún nombre repetido salvo equipos distintos.
SELECT UPPER(TRIM(dispositivo)) AS dispositivo, COUNT(*) AS copias,
       STRING_AGG(id::TEXT, ', ' ORDER BY id) AS ids
FROM inventario_dispositivos
WHERE NULLIF(TRIM(dispositivo), '') IS NOT NULL
GROUP BY UPPER(TRIM(dispositivo))
HAVING COUNT(*) > 1
ORDER BY copias DESC, dispositivo;

COMMIT;
