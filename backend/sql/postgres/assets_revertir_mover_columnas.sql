-- =====================================================================
--  Inventario: REVIERTE assets_mover_columnas.sql.
--
--  SOLO si hay que deshacer el movimiento; no forma parte de la instalación.
--  Restaura el valor ANTERIOR guardado en inventario_dispositivos_log:
--    - no toca equipos creados después del movimiento;
--    - un campo editado después NO se pisa: se lista al final para revisarlo.
--  Protegido contra doble ejecución. Origen REVERSION_MOVER_COLUMNAS.
--
--  Las tarjetas Físico/Virtual/Suscripciones leen TIPO desde este cambio: al
--  revertir hay que volver también al inventory.py anterior.
--
--      psql -h <host> -U <usuario> -d <base> -f assets_revertir_mover_columnas.sql
--  Para ensayar sin guardar, cambia el COMMIT final por ROLLBACK.
-- =====================================================================
SET search_path TO public;

BEGIN;

LOCK TABLE inventario_dispositivos IN SHARE ROW EXCLUSIVE MODE;

SELECT set_config('app.usuario', 'migracion', true),
       set_config('app.origen', 'REVERSION_MOVER_COLUMNAS', true);

CREATE TEMP TABLE movidos ON COMMIT DROP AS
SELECT dispositivo_id, campo_modificado AS campo, valor_anterior AS antes, valor_nuevo AS despues
FROM inventario_dispositivos_log
WHERE origen = 'MOVER_COLUMNAS_INVENTARIO'
  AND operacion = 'UPDATE'
  -- Solo el último movimiento: los anteriores ya se revirtieron.
  AND log_id > (SELECT COALESCE(MAX(log_id), 0) FROM inventario_dispositivos_log WHERE origen = 'REVERSION_MOVER_COLUMNAS')
  AND campo_modificado IN ('plataforma', 'tipo', 'infraestructura');

DO $$
DECLARE
    v_filas INTEGER;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM movidos) THEN
        RAISE NOTICE 'No hay ningún movimiento por revertir: no se hace nada.';
        RETURN;
    END IF;

    UPDATE inventario_dispositivos d
    SET plataforma      = CASE WHEN p.dispositivo_id IS NOT NULL AND d.plataforma IS NOT DISTINCT FROM p.despues
                               THEN p.antes ELSE d.plataforma END,
        tipo            = CASE WHEN t.dispositivo_id IS NOT NULL AND d.tipo IS NOT DISTINCT FROM t.despues
                               THEN t.antes ELSE d.tipo END,
        infraestructura = CASE WHEN i.dispositivo_id IS NOT NULL AND d.infraestructura IS NOT DISTINCT FROM i.despues
                               THEN i.antes ELSE d.infraestructura END
    FROM (SELECT DISTINCT dispositivo_id FROM movidos) m
    LEFT JOIN movidos p ON p.dispositivo_id = m.dispositivo_id AND p.campo = 'plataforma'
    LEFT JOIN movidos t ON t.dispositivo_id = m.dispositivo_id AND t.campo = 'tipo'
    LEFT JOIN movidos i ON i.dispositivo_id = m.dispositivo_id AND i.campo = 'infraestructura'
    WHERE d.id = m.dispositivo_id;

    GET DIAGNOSTICS v_filas = ROW_COUNT;
    RAISE NOTICE 'Equipos restaurados: %', v_filas;
END;
$$;

-- Campos editados después del movimiento: no se tocaron, revisar a mano.
SELECT d.id, d.dispositivo, m.campo, m.antes AS valor_antes_del_movimiento,
       to_jsonb(d) ->> m.campo AS valor_actual
FROM movidos m
JOIN inventario_dispositivos d ON d.id = m.dispositivo_id
WHERE (to_jsonb(d) ->> m.campo) IS DISTINCT FROM m.antes
ORDER BY d.id, m.campo;

COMMIT;
