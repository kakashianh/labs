-- P3-02G: isolate synthetic demo buildings from real OSM identities.
-- Existing way/relation rows remain unchanged. Synthetic rows have no OSM IDs
-- and must be linked to one explicit demo run.

CREATE TABLE public.p3_02g_demo_runs (
    run_id UUID PRIMARY KEY,
    region_id UUID NOT NULL UNIQUE REFERENCES public.regions(id) ON DELETE RESTRICT,
    request_payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.buildings
    DROP CONSTRAINT buildings_osm_type_check,
    DROP CONSTRAINT buildings_osm_identifier_check,
    ADD COLUMN synthetic_demo_run_id UUID
        REFERENCES public.p3_02g_demo_runs(run_id) ON DELETE RESTRICT,
    ADD CONSTRAINT buildings_osm_type_check
        CHECK (osm_type IN ('way', 'relation', 'synthetic')),
    ADD CONSTRAINT buildings_osm_identifier_check
        CHECK (
            (osm_type = 'way' AND osm_way_id IS NOT NULL AND osm_id IS NULL
                AND synthetic_demo_run_id IS NULL)
            OR
            (osm_type = 'relation' AND osm_id IS NOT NULL AND osm_way_id IS NULL
                AND synthetic_demo_run_id IS NULL)
            OR
            (osm_type = 'synthetic' AND osm_id IS NULL AND osm_way_id IS NULL
                AND synthetic_demo_run_id IS NOT NULL)
        );

CREATE INDEX buildings_synthetic_demo_run_idx
    ON public.buildings (synthetic_demo_run_id)
    WHERE synthetic_demo_run_id IS NOT NULL;
