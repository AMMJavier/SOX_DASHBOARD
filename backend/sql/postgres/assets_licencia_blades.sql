-- =====================================================================
--  Inventario (tabla inventario_dispositivos): columnas nuevas, una por dato.
--
--    fecha_vencimiento_licencia  DATE      fecha en que vence la licencia
--    vence_blade                 DATE      fecha en que vencen los blades
--    num_blades                  SMALLINT  número de blades
--    cpu                         SMALLINT  uso de CPU en % (0 a 100)
--
--  El Estado Licencia (Vigente / Vencida) NO es una columna guardada: el
--  backend lo calcula en cada consulta con fecha_vencimiento_licencia y la
--  fecha de hoy, así cambia solo el día que vence.
--
--  Son independientes: no modifican licencia, EOS ni los campos de soporte.
--  No toca las tablas del módulo Casos TAC Checkpoint.
--
--  También amplía infraestructura a 50 caracteres (igual que plataforma),
--  necesario para assets_mover_columnas.sql.
--
--  Ejecutar ANTES de reiniciar la API:
--      psql -h <host> -U <usuario> -d <base> -f assets_licencia_blades.sql
--  Es idempotente. Los equipos existentes quedan con las columnas vacías.
-- =====================================================================
SET search_path TO public;

BEGIN;

ALTER TABLE inventario_dispositivos ADD COLUMN IF NOT EXISTS fecha_vencimiento_licencia DATE;
ALTER TABLE inventario_dispositivos ADD COLUMN IF NOT EXISTS vence_blade DATE;
ALTER TABLE inventario_dispositivos ADD COLUMN IF NOT EXISTS num_blades SMALLINT;
ALTER TABLE inventario_dispositivos ADD COLUMN IF NOT EXISTS cpu SMALLINT;
ALTER TABLE inventario_dispositivos ALTER COLUMN infraestructura TYPE VARCHAR(50);

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inv_disp_num_blades') THEN
        ALTER TABLE inventario_dispositivos
            ADD CONSTRAINT ck_inv_disp_num_blades CHECK (num_blades BETWEEN 0 AND 999);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'ck_inv_disp_cpu') THEN
        ALTER TABLE inventario_dispositivos
            ADD CONSTRAINT ck_inv_disp_cpu CHECK (cpu BETWEEN 0 AND 100);
    END IF;
END $$;

COMMIT;

-- Comprobación: debe listar 5 filas (las 4 nuevas e infraestructura con 50).
SELECT column_name, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'inventario_dispositivos'
  AND column_name IN ('fecha_vencimiento_licencia', 'vence_blade', 'num_blades', 'cpu', 'infraestructura')
ORDER BY column_name;
