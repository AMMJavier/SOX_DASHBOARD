-- =====================================================================
-- Activos expuestos · CVEs: historial que sobrevive a la eliminación de un CVE.
--
-- expuestos_cve_auditoria se borra en cascada con el CVE. Antes de eliminar un CVE, su
-- historial se copia aquí junto con un evento ELIMINACION que guarda la fila completa, sus
-- equipos relacionados y sus fuentes. El historial de CVEs (Historial de cambios › CVEs) lee
-- de ambas tablas. Sin esta tabla no se puede eliminar un CVE (el backend lo rechaza).
--
-- Ejecutar una vez:  psql -h <host> -U <usuario> -d <base> -f activos_expuestos_cves_eliminacion.sql
-- No modifica tablas existentes.
-- =====================================================================

CREATE TABLE IF NOT EXISTS expuestos_cve_auditoria_archivo (
    id             BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    auditoria_id   BIGINT,                 -- id original en expuestos_cve_auditoria (NULL en ELIMINACION)
    cve_id         BIGINT NOT NULL,        -- id que tenía el CVE (ya no existe en expuestos_cves)
    id_origen      VARCHAR(50),            -- CVE-001, CVE-002...
    cve_codigo     VARCHAR(50),
    nombre_alerta  TEXT,
    usuario        VARCHAR(100),
    evento         VARCHAR(40) NOT NULL,
    anterior       JSONB,
    nuevo          JSONB,
    comentario     TEXT,
    fecha          TIMESTAMPTZ NOT NULL,
    archivado_en   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS expuestos_cve_auditoria_archivo_cve_idx
    ON expuestos_cve_auditoria_archivo (cve_id, fecha DESC);
CREATE INDEX IF NOT EXISTS expuestos_cve_auditoria_archivo_fecha_idx
    ON expuestos_cve_auditoria_archivo (fecha DESC);
