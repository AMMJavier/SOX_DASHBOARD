-- =====================================================================
--  Assets: REVIERTE el intercambio de TIPO y PLATAFORMA
--  (assets_intercambiar_tipo_plataforma.sql).
--
--  No vuelve a intercambiar a ciegas: restaura cada equipo con el valor
--  ANTERIOR guardado en inventario_dispositivos_log (origen
--  INTERCAMBIO_TIPO_PLATAFORMA). Así:
--    - solo se tocan los equipos que cambió el intercambio;
--    - los equipos cargados o creados después no se tocan;
--    - si un campo se editó después del intercambio, NO se pisa y se
--      lista al final para revisarlo a mano.
--  El trigger registra la reversión con origen REVERSION_TIPO_PLATAFORMA.
--  Protegido contra doble ejecución.
--
--  Ejecutar una sola vez:
--      psql -h <host> -U <usuario> -d <base> -f assets_revertir_tipo_plataforma.sql
--  Para ensayar sin guardar, cambia el COMMIT final por ROLLBACK.
-- =====================================================================

SET search_path TO public;

BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'REVERSION_TIPO_PLATAFORMA', true);

-- Valores antes y después del intercambio, por equipo.
CREATE TEMP TABLE cambios ON COMMIT DROP AS
SELECT dispositivo_id,
       BOOL_OR(campo_modificado = 'tipo')                              AS cambio_tipo,
       MAX(valor_anterior) FILTER (WHERE campo_modificado = 'tipo')       AS tipo_antes,
       MAX(valor_nuevo)    FILTER (WHERE campo_modificado = 'tipo')       AS tipo_despues,
       BOOL_OR(campo_modificado = 'plataforma')                        AS cambio_plataforma,
       MAX(valor_anterior) FILTER (WHERE campo_modificado = 'plataforma') AS plataforma_antes,
       MAX(valor_nuevo)    FILTER (WHERE campo_modificado = 'plataforma') AS plataforma_despues
FROM inventario_dispositivos_log
WHERE origen = 'INTERCAMBIO_TIPO_PLATAFORMA'
  AND operacion = 'UPDATE'
  AND campo_modificado IN ('tipo', 'plataforma')
GROUP BY dispositivo_id;

-- Vista previa: equipos que se restauran.
SELECT COUNT(*) AS equipos_del_intercambio FROM cambios;

DO $$
DECLARE
    v_filas INTEGER;
BEGIN
    IF EXISTS (SELECT 1 FROM inventario_dispositivos_log
               WHERE origen = 'REVERSION_TIPO_PLATAFORMA') THEN
        RAISE NOTICE 'La reversión ya se aplicó antes: no se hace nada.';
        RETURN;
    END IF;

    -- Cada campo vuelve a su valor anterior solo si sigue con el valor
    -- que dejó el intercambio (no se pisan ediciones posteriores).
    UPDATE inventario_dispositivos d
    SET tipo = CASE WHEN c.cambio_tipo AND d.tipo IS NOT DISTINCT FROM c.tipo_despues
                    THEN c.tipo_antes ELSE d.tipo END,
        plataforma = CASE WHEN c.cambio_plataforma AND d.plataforma IS NOT DISTINCT FROM c.plataforma_despues
                          THEN c.plataforma_antes ELSE d.plataforma END
    FROM cambios c
    WHERE d.id = c.dispositivo_id;

    GET DIAGNOSTICS v_filas = ROW_COUNT;
    RAISE NOTICE 'Equipos revisados: %', v_filas;
END;
$$;

-- Campos editados después del intercambio: no se tocaron, revisar a mano.
SELECT d.id, d.dispositivo,
       d.tipo AS tipo_actual, c.tipo_antes AS tipo_antes_del_intercambio,
       d.plataforma AS plataforma_actual, c.plataforma_antes AS plataforma_antes_del_intercambio
FROM cambios c
JOIN inventario_dispositivos d ON d.id = c.dispositivo_id
WHERE (c.cambio_tipo AND d.tipo IS DISTINCT FROM c.tipo_antes)
   OR (c.cambio_plataforma AND d.plataforma IS DISTINCT FROM c.plataforma_antes)
ORDER BY d.id;

-- Resultado: combinaciones después de la reversión.
SELECT plataforma, tipo, COUNT(*) AS cantidad
FROM inventario_dispositivos
GROUP BY plataforma, tipo
ORDER BY cantidad DESC, plataforma, tipo;

COMMIT;
