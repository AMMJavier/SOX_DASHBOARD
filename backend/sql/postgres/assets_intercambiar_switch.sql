-- =====================================================================
--  Assets: solo para los equipos con TIPO = Switch, intercambia
--  TIPO y PLATAFORMA (Switch pasa a plataforma y la plataforma a tipo).
--  Ejemplo: plataforma Meraki, tipo Switch  ->  plataforma Switch, tipo Meraki.
--
--  - Ejecutar DESPUÉS de assets_revertir_tipo_plataforma.sql: si el
--    intercambio general sigue sin revertir, el script no hace nada.
--  - El trigger registra cada cambio con origen INTERCAMBIO_SWITCH.
--  - Protegido contra doble ejecución (si INTERCAMBIO_SWITCH ya está
--    en el log, no hace nada).
--
--  Ejecutar una sola vez:
--      psql -h <host> -U <usuario> -d <base> -f assets_intercambiar_switch.sql
--  Para ensayar sin guardar, cambia el COMMIT final por ROLLBACK.
-- =====================================================================

SET search_path TO public;

-- Vista previa: equipos tipo Switch que se van a intercambiar.
SELECT plataforma AS plataforma_actual, tipo AS tipo_actual, COUNT(*) AS cantidad
FROM inventario_dispositivos
WHERE UPPER(TRIM(tipo)) = 'SWITCH'
GROUP BY plataforma, tipo
ORDER BY cantidad DESC, plataforma;

BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'INTERCAMBIO_SWITCH', true);

DO $$
DECLARE
    v_filas INTEGER;
BEGIN
    IF EXISTS (SELECT 1 FROM inventario_dispositivos_log WHERE origen = 'INTERCAMBIO_TIPO_PLATAFORMA')
       AND NOT EXISTS (SELECT 1 FROM inventario_dispositivos_log WHERE origen = 'REVERSION_TIPO_PLATAFORMA') THEN
        RAISE NOTICE 'Primero ejecuta assets_revertir_tipo_plataforma.sql: no se hace nada.';
        RETURN;
    END IF;

    IF EXISTS (SELECT 1 FROM inventario_dispositivos_log WHERE origen = 'INTERCAMBIO_SWITCH') THEN
        RAISE NOTICE 'El intercambio de Switch ya se aplicó antes: no se hace nada.';
        RETURN;
    END IF;

    -- tipo = plataforma lee el valor ANTERIOR de la fila.
    -- 'switch', 'SWITCH ' y similares quedan uniformes como 'Switch'.
    UPDATE inventario_dispositivos
    SET plataforma = 'Switch',
        tipo       = plataforma
    WHERE UPPER(TRIM(tipo)) = 'SWITCH';

    GET DIAGNOSTICS v_filas = ROW_COUNT;
    RAISE NOTICE 'Equipos Switch intercambiados: %', v_filas;
END;
$$;

-- Resultado: equipos que ahora tienen Switch en plataforma.
SELECT plataforma, tipo, COUNT(*) AS cantidad
FROM inventario_dispositivos
WHERE UPPER(TRIM(plataforma)) = 'SWITCH'
GROUP BY plataforma, tipo
ORDER BY cantidad DESC, tipo;

COMMIT;
