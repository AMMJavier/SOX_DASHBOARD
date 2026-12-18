-- =====================================================================
--  Assets: columnas SOPORTE_EXTENDIDO (SI / NO) y FECHA_SOPORTE_EXTENDIDO.
--
--  - soporte_extendido: 'SI' o 'NO'. Los equipos existentes quedan en 'NO'.
--  - fecha_soporte_extendido: solo tiene valor cuando soporte_extendido = 'SI'
--    (con 'SI' la fecha es obligatoria; con 'NO' queda vacía).
--
--  Ejecutar una sola vez, ANTES de reiniciar la API:
--      psql -h <host> -U <usuario> -d <base> -f assets_soporte_extendido.sql
--  Es idempotente: puede volver a ejecutarse sin perder datos.
--  Agregar las columnas no genera filas en el historial (no es un UPDATE).
-- =====================================================================

SET search_path TO public;

ALTER TABLE inventario_dispositivos
    ADD COLUMN IF NOT EXISTS soporte_extendido VARCHAR(2) NOT NULL DEFAULT 'NO';
ALTER TABLE inventario_dispositivos
    ADD COLUMN IF NOT EXISTS fecha_soporte_extendido DATE;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inv_disp_soporte_extendido') THEN
        ALTER TABLE inventario_dispositivos
            ADD CONSTRAINT ck_inv_disp_soporte_extendido
            CHECK (soporte_extendido IN ('SI', 'NO'));
    END IF;
    -- SI exige fecha; NO no admite fecha.
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inv_disp_fecha_soporte_extendido') THEN
        ALTER TABLE inventario_dispositivos
            ADD CONSTRAINT ck_inv_disp_fecha_soporte_extendido
            CHECK ((soporte_extendido = 'SI' AND fecha_soporte_extendido IS NOT NULL)
                OR (soporte_extendido = 'NO' AND fecha_soporte_extendido IS NULL));
    END IF;
END $$;

-- Comprobación: debe listar las dos columnas nuevas.
SELECT column_name, data_type, character_maximum_length, column_default, is_nullable
FROM information_schema.columns
WHERE table_schema = current_schema()
  AND table_name = 'inventario_dispositivos'
  AND column_name IN ('soporte_extendido', 'fecha_soporte_extendido');
