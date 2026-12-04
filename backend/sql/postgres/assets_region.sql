-- =====================================================================
--  Assets: nueva columna REGION en inventario_dispositivos.
--  Se llama "region" sin tilde: con tilde habría que escribirla siempre
--  entre comillas ("región") en cada consulta.
--
--  Ejecutar una sola vez:
--      psql -h <host> -U <usuario> -d <base> -f assets_region.sql
--  Es idempotente: si la columna ya existe no hace nada.
-- =====================================================================

SET search_path TO public;

ALTER TABLE inventario_dispositivos ADD COLUMN IF NOT EXISTS region VARCHAR(50);

-- Comprobación: debe listar region.
SELECT column_name, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema = current_schema()
  AND table_name = 'inventario_dispositivos'
  AND column_name = 'region';
