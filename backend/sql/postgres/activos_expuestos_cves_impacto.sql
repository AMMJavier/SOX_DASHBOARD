-- =====================================================================
--  Activos expuestos > CVEs - columna «Impacto»
--  Qué consigue un atacante si explota la vulnerabilidad (escalamiento de privilegios,
--  ejecución de comandos...). Idempotente: puede ejecutarse de nuevo. No modifica datos.
--      psql -h <host> -U <usuario> -d <base> -f activos_expuestos_cves_impacto.sql
-- =====================================================================

SET search_path TO public;

ALTER TABLE expuestos_cves ADD COLUMN IF NOT EXISTS impacto TEXT;
