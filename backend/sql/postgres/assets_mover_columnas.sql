-- =====================================================================
--  Inventario (tabla inventario_dispositivos): mueve los datos entre
--  columnas en TODOS los equipos.
--
--      infraestructura -> tipo
--      plataforma      -> infraestructura
--      tipo            -> plataforma
--
--  Ejemplo:  plataforma Acceso, tipo Switch,  infraestructura Fisica
--        ->  plataforma Switch, tipo Fisica,  infraestructura Acceso
--
--  Requiere assets_licencia_blades.sql (amplía infraestructura a 50).
--  - El trigger registra cada cambio con origen MOVER_COLUMNAS_INVENTARIO.
--  - Protegido contra doble ejecución: si ya está aplicado, no hace nada.
--    Si se revirtió, se puede volver a ejecutar.
--  - Se cancela solo si infraestructura no tiene los valores esperados
--    (Fisica / Virtual / Cloud), es decir, si los datos ya están movidos.
--  - Para deshacerlo: assets_revertir_mover_columnas.sql.
--
--      psql -h <host> -U <usuario> -d <base> -f assets_mover_columnas.sql
--  Para ensayar sin guardar, cambia el COMMIT final por ROLLBACK.
-- =====================================================================
SET search_path TO public;

BEGIN;

-- Nadie modifica el inventario mientras se mueven los datos (sí se puede consultar).
LOCK TABLE inventario_dispositivos IN SHARE ROW EXCLUSIVE MODE;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'MOVER_COLUMNAS_INVENTARIO', true);

-- Antes.
SELECT plataforma, tipo, infraestructura, COUNT(*) AS cantidad
FROM inventario_dispositivos
GROUP BY plataforma, tipo, infraestructura
ORDER BY cantidad DESC, plataforma, tipo;

DO $$
DECLARE
    v_filas     INTEGER;
    v_total     INTEGER;
    v_esperados INTEGER;
BEGIN
    -- Aplicado = el último movimiento es posterior a la última reversión (si la hubo).
    IF (SELECT COALESCE(MAX(log_id), 0) FROM inventario_dispositivos_log WHERE origen = 'MOVER_COLUMNAS_INVENTARIO')
       > (SELECT COALESCE(MAX(log_id), 0) FROM inventario_dispositivos_log WHERE origen = 'REVERSION_MOVER_COLUMNAS') THEN
        RAISE NOTICE 'El movimiento de columnas ya se aplicó antes: no se hace nada.';
        RETURN;
    END IF;

    SELECT COUNT(*),
           COUNT(*) FILTER (WHERE UPPER(TRIM(infraestructura)) LIKE 'F_SIC%'
                               OR UPPER(TRIM(infraestructura)) IN ('VIRTUAL', 'CLOUD'))
      INTO v_total, v_esperados
      FROM inventario_dispositivos;
    IF v_esperados < v_total * 0.9 THEN
        RAISE EXCEPTION 'Solo % de % equipos tienen Fisica/Virtual/Cloud en infraestructura. No se movió nada: revisar los datos.',
            v_esperados, v_total;
    END IF;

    -- Las expresiones de la derecha leen los valores ANTERIORES de la fila.
    UPDATE inventario_dispositivos
    SET tipo            = infraestructura,
        infraestructura = plataforma,
        plataforma      = tipo;

    GET DIAGNOSTICS v_filas = ROW_COUNT;
    RAISE NOTICE 'Equipos procesados: %', v_filas;
END;
$$;

-- Después.
SELECT plataforma, tipo, infraestructura, COUNT(*) AS cantidad
FROM inventario_dispositivos
GROUP BY plataforma, tipo, infraestructura
ORDER BY cantidad DESC, plataforma, tipo;

COMMIT;
