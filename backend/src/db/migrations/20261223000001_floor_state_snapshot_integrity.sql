-- P3-02B review follow-up: a floor state may only reference a population
-- snapshot that belongs to the same floor and carries the same copied
-- population value. This keeps the approved "copy the verified snapshot into
-- the floor run state" rule as a database invariant for P3-02C.
ALTER TABLE public.floor_population_snapshots
    ADD CONSTRAINT floor_population_snapshots_floor_id_id_population_unique
    UNIQUE (floor_id, id, population);

ALTER TABLE public.simulation_floor_states
    ADD CONSTRAINT simulation_floor_states_floor_snapshot_population_fkey
    FOREIGN KEY (floor_id, population_snapshot_id, population)
    REFERENCES public.floor_population_snapshots (floor_id, id, population)
    ON DELETE RESTRICT;
