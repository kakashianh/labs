-- P3-02B: floor domain for floor-level population and later floor-mode SIR.
-- Approved P3-02A decisions (2026-12-23): floor_number NUMERIC(6,1) with .5
-- reserved for mezzanine; append-only population snapshots with provenance;
-- floor population is an integer >= 0; building population stays per-run input;
-- no floor-mode exclusions or inter-floor coupling in this migration.

CREATE TABLE public.floors (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    building_id UUID NOT NULL REFERENCES public.buildings(id) ON DELETE RESTRICT,
    floor_number NUMERIC(6,1) NOT NULL,
    kind VARCHAR(16) NOT NULL,
    label TEXT NOT NULL,
    elevation_m DOUBLE PRECISION,
    floor_area_m2 DOUBLE PRECISION,
    source_type VARCHAR(32) NOT NULL,
    source_reference TEXT NOT NULL,
    captured_at TIMESTAMPTZ,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT floors_kind_check CHECK (kind IN ('basement', 'ground', 'upper', 'mezzanine')),
    CONSTRAINT floors_source_type_check CHECK (source_type IN ('manual_entry', 'survey', 'bim', 'cad', 'owner_record', 'other')),
    CONSTRAINT floors_label_not_blank CHECK (length(btrim(label)) > 0),
    CONSTRAINT floors_source_reference_not_blank CHECK (length(btrim(source_reference)) > 0),
    CONSTRAINT floors_elevation_finite CHECK (
        elevation_m IS NULL
        OR (elevation_m = elevation_m AND elevation_m < 'Infinity'::float8 AND elevation_m > '-Infinity'::float8)
    ),
    CONSTRAINT floors_area_check CHECK (
        floor_area_m2 IS NULL
        OR (floor_area_m2 > 0 AND floor_area_m2 < 'Infinity'::float8)
    ),
    -- ground = 0; upper/basement = non-zero integers; mezzanine = .5 above an integer level.
    CONSTRAINT floors_convention_check CHECK (
        (kind = 'ground' AND floor_number = 0)
        OR (kind = 'basement' AND floor_number < 0 AND floor_number = trunc(floor_number))
        OR (kind = 'upper' AND floor_number > 0 AND floor_number = trunc(floor_number))
        OR (kind = 'mezzanine' AND floor_number >= 0 AND floor_number = trunc(floor_number) + 0.5)
    ),
    CONSTRAINT floors_building_number_unique UNIQUE (building_id, floor_number),
    CONSTRAINT floors_building_label_unique UNIQUE (building_id, label),
    CONSTRAINT floors_id_building_unique UNIQUE (id, building_id)
);

CREATE INDEX floors_building_id_idx ON public.floors (building_id);

CREATE TABLE public.floor_population_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    floor_id UUID NOT NULL REFERENCES public.floors(id) ON DELETE RESTRICT,
    version INTEGER NOT NULL,
    population INTEGER NOT NULL,
    verification_status VARCHAR(16) NOT NULL DEFAULT 'unverified',
    source_type VARCHAR(32) NOT NULL,
    source_reference TEXT NOT NULL,
    captured_at TIMESTAMPTZ,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT floor_population_snapshots_version_check CHECK (version >= 1),
    CONSTRAINT floor_population_snapshots_population_check CHECK (population >= 0),
    CONSTRAINT floor_population_snapshots_status_check CHECK (verification_status IN ('unverified', 'verified', 'rejected')),
    CONSTRAINT floor_population_snapshots_source_type_check CHECK (source_type IN ('manual_entry', 'survey', 'owner_record', 'other')),
    CONSTRAINT floor_population_snapshots_source_reference_not_blank CHECK (length(btrim(source_reference)) > 0),
    CONSTRAINT floor_population_snapshots_unique_version UNIQUE (floor_id, version)
);

CREATE INDEX floor_population_snapshots_floor_idx ON public.floor_population_snapshots (floor_id, version DESC);

CREATE TABLE public.simulation_floor_states (
    simulation_id UUID NOT NULL REFERENCES public.simulation_runs(id) ON DELETE CASCADE,
    floor_id UUID NOT NULL REFERENCES public.floors(id) ON DELETE RESTRICT,
    population_snapshot_id UUID NOT NULL REFERENCES public.floor_population_snapshots(id) ON DELETE RESTRICT,
    population INTEGER NOT NULL,
    initial_s DOUBLE PRECISION NOT NULL,
    initial_i DOUBLE PRECISION NOT NULL,
    initial_r DOUBLE PRECISION NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (simulation_id, floor_id),
    CONSTRAINT simulation_floor_states_population_check CHECK (population >= 0),
    CONSTRAINT simulation_floor_states_initial_s_check CHECK (initial_s >= 0 AND initial_s < 'Infinity'::float8),
    CONSTRAINT simulation_floor_states_initial_i_check CHECK (initial_i >= 0 AND initial_i < 'Infinity'::float8),
    CONSTRAINT simulation_floor_states_initial_r_check CHECK (initial_r >= 0 AND initial_r < 'Infinity'::float8),
    CONSTRAINT simulation_floor_states_conservation_check
        CHECK (abs((initial_s + initial_i + initial_r) - population) <= 1e-9 + 1e-9 * population)
);

CREATE INDEX simulation_floor_states_floor_idx ON public.simulation_floor_states (floor_id, simulation_id);

CREATE TABLE public.simulation_floor_results (
    simulation_id UUID NOT NULL REFERENCES public.simulation_runs(id) ON DELETE CASCADE,
    floor_id UUID NOT NULL REFERENCES public.floors(id) ON DELETE RESTRICT,
    time_step INTEGER NOT NULL,
    time DOUBLE PRECISION NOT NULL,
    susceptible DOUBLE PRECISION NOT NULL,
    infected DOUBLE PRECISION NOT NULL,
    recovered DOUBLE PRECISION NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (simulation_id, floor_id, time_step),
    CONSTRAINT simulation_floor_results_time_step_check CHECK (time_step >= 0),
    CONSTRAINT simulation_floor_results_time_check CHECK (time >= 0 AND time < 'Infinity'::float8),
    CONSTRAINT simulation_floor_results_susceptible_check CHECK (susceptible >= 0 AND susceptible < 'Infinity'::float8),
    CONSTRAINT simulation_floor_results_infected_check CHECK (infected >= 0 AND infected < 'Infinity'::float8),
    CONSTRAINT simulation_floor_results_recovered_check CHECK (recovered >= 0 AND recovered < 'Infinity'::float8)
);

CREATE INDEX simulation_floor_results_time_idx ON public.simulation_floor_results (simulation_id, time_step, floor_id);
CREATE INDEX simulation_floor_results_floor_idx ON public.simulation_floor_results (floor_id, simulation_id);

-- Existing runs become building-level runs via the default; no backfill needed.
ALTER TABLE public.simulation_runs
    ADD COLUMN simulation_mode VARCHAR(24) NOT NULL DEFAULT 'building',
    ADD CONSTRAINT simulation_runs_mode_check CHECK (simulation_mode IN ('building', 'floor'));
