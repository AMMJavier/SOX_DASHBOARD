-- Control 7: nueva decisión del gerente "Cesante" (el usuario ya no trabaja en la empresa).
-- Se confirma igual que Eliminar. "No pertenece" vuelve a usarse con el texto "No pertenece a mi área"
-- (en la base se sigue guardando 'no pertenece').
-- Ejecutar UNA vez en AUTOM antes de subir el código nuevo.

-- 1) VPN internas: permitir 'cesante' en ESTADO.
ALTER TABLE AUTOM.SOX_C7_VPN_INTERNAS DROP CONSTRAINT SOX_C7_INT_EST_CK;
ALTER TABLE AUTOM.SOX_C7_VPN_INTERNAS ADD CONSTRAINT SOX_C7_INT_EST_CK
    CHECK (ESTADO IN ('mantener', 'eliminar', 'cesante', 'no pertenece', 'otro'));

-- 2) VPN externas: revisar que CHECKPOINT_TRANSFORM.ESTADO no tenga un CHECK que impida 'Cesante'
--    (si esta consulta no devuelve filas, no hay nada que cambiar).
SELECT CONSTRAINT_NAME, SEARCH_CONDITION_VC
  FROM ALL_CONSTRAINTS
 WHERE OWNER = 'AUTOM' AND TABLE_NAME = 'CHECKPOINT_TRANSFORM' AND CONSTRAINT_TYPE = 'C'
   AND UPPER(SEARCH_CONDITION_VC) LIKE '%ESTADO%';
