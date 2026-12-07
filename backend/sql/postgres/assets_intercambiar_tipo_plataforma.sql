-- =====================================================================
--  Assets: intercambia los valores de TIPO y PLATAFORMA en
--  inventario_dispositivos (lo que hoy está en tipo pasa a plataforma
--  y viceversa).
--
--  - El trigger de auditoría registra cada cambio con origen
--    INTERCAMBIO_TIPO_PLATAFORMA.
--  - Protegido contra doble ejecución: si ese origen ya existe en el log,
--    no hace nada (ejecutarlo dos veces lo dejaría como estaba).
--
--  Ejecutar una sola vez:
--      psql -h <host> -U <usuario> -d <base> -f assets_intercambiar_tipo_plataforma.sql
--  Para ensayar sin guardar, cambia el COMMIT final por ROLLBACK.
-- =====================================================================

SET search_path TO public;

-- Vista previa: combinaciones actuales.
SELECT plataforma AS plataforma_actual, tipo AS tipo_actual, COUNT(*) AS cantidad
FROM inventario_dispositivos
GROUP BY plataforma, tipo
ORDER BY cantidad DESC, plataforma, tipo;

BEGIN;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'INTERCAMBIO_TIPO_PLATAFORMA', true);

DO $$
DECLARE
    v_filas INTEGER;
BEGIN
    IF EXISTS (SELECT 1 FROM inventario_dispositivos_log
               WHERE origen = 'INTERCAMBIO_TIPO_PLATAFORMA') THEN
        RAISE NOTICE 'El intercambio ya se aplicó antes: no se hace nada.';
        RETURN;
    END IF;

    -- Ambas expresiones leen el valor ANTERIOR de la fila.
    UPDATE inventario_dispositivos
    SET plataforma = tipo,
        tipo       = plataforma
    WHERE plataforma IS DISTINCT FROM tipo;

    GET DIAGNOSTICS v_filas = ROW_COUNT;
    RAISE NOTICE 'Filas intercambiadas: %', v_filas;
END;
$$;

-- Resultado: combinaciones después del intercambio.
SELECT plataforma, tipo, COUNT(*) AS cantidad
FROM inventario_dispositivos
GROUP BY plataforma, tipo
ORDER BY cantidad DESC, plataforma, tipo;

COMMIT;
