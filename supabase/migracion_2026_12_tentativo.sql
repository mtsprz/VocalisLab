-- Turnos «Tentativo»: se guarda el horario mientras se confirma con el paciente.
-- Solo amplía la lista de estados permitidos: no cambia ni borra ningún turno.
ALTER TABLE turnos DROP CONSTRAINT IF EXISTS turnos_estado_check;
ALTER TABLE turnos ADD CONSTRAINT turnos_estado_check
    CHECK (estado IN ('programado', 'confirmado', 'tentativo', 'completado', 'cancelado', 'no_asistio'));
