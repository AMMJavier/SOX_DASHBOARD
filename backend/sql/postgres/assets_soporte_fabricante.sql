-- =====================================================================
--  Assets: la columna SOPORTE pasa a llamarse SOPORTE_FABRICANTE.
--  Los datos no cambian (Vigente / No Vigente).
--
--  Ejecutar una sola vez, ANTES de reiniciar la API:
--      psql -h <host> -U <usuario> -d <base> -f assets_soporte_fabricante.sql
--  Es idempotente: si la columna ya fue renombrada no hace nada.
-- =====================================================================

SET search_path TO public;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns
               WHERE table_schema = current_schema()
                 AND table_name = 'inventario_dispositivos'
                 AND column_name = 'soporte')
       AND NOT EXISTS (SELECT 1 FROM information_schema.columns
                       WHERE table_schema = current_schema()
                         AND table_name = 'inventario_dispositivos'
                         AND column_name = 'soporte_fabricante')
    THEN
        ALTER TABLE inventario_dispositivos RENAME COLUMN soporte TO soporte_fabricante;
    END IF;
END $$;

-- Comprobación: debe listar soporte_fabricante.
SELECT column_name, data_type, character_maximum_length
FROM information_schema.columns
WHERE table_schema = current_schema()
  AND table_name = 'inventario_dispositivos'
  AND column_name LIKE 'soporte%';

-- OPCIONAL: el historial ya registrado guarda el campo como 'soporte'.
-- Para que el filtro "Campo" del Historial lo encuentre como SOPORTE FABRICANTE,
-- quita los guiones de la siguiente línea. Solo cambia el nombre del campo,
-- no los valores anteriores/nuevos.
-- UPDATE inventario_dispositivos_log SET campo_modificado = 'soporte_fabricante' WHERE campo_modificado = 'soporte';
