\set ON_ERROR_STOP on

DO $p300_verify$
DECLARE
    v_region_id UUID;
    v_expected BIGINT;
    v_actual BIGINT;
BEGIN
    SELECT id INTO v_region_id
    FROM public.regions
    WHERE code = 'ing-aoi-demo-01';

    IF v_region_id IS NULL THEN
        RAISE EXCEPTION 'Imported region ing-aoi-demo-01 was not found.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.regions r
        CROSS JOIN public.p300_stage_regions s
        WHERE r.id = v_region_id
          AND (r.boundary IS NULL OR ST_IsEmpty(r.boundary)
               OR NOT ST_IsValid(r.boundary)
               OR ST_SRID(r.boundary) <> 4326
               OR GeometryType(r.boundary) <> 'MULTIPOLYGON'
               OR NOT ST_Equals(r.boundary, ST_Multi(s.geom)))
    ) THEN
        RAISE EXCEPTION 'Imported region boundary is invalid or differs from the staged source.';
    END IF;

    SELECT COUNT(*) INTO v_expected FROM public.p300_stage_buildings;
    SELECT COUNT(*) INTO v_actual
    FROM public.buildings
    WHERE region_id = v_region_id;

    IF v_actual <> v_expected THEN
        RAISE EXCEPTION 'Building count mismatch: expected %, found %.', v_expected, v_actual;
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.p300_stage_buildings s
        LEFT JOIN public.buildings b ON b.external_id = s.building_id::text
        WHERE b.id IS NULL
           OR b.region_id IS DISTINCT FROM v_region_id
           OR b.osm_type IS DISTINCT FROM s.osm_type::text
           OR b.osm_id IS DISTINCT FROM NULLIF(BTRIM(s.osm_id::text), '')::BIGINT
           OR b.osm_way_id IS DISTINCT FROM NULLIF(BTRIM(s.osm_way_id::text), '')::BIGINT
           OR b.name IS DISTINCT FROM NULLIF(s.name::text, '')
           OR b.building_type IS DISTINCT FROM NULLIF(s.building::text, '')
           OR NOT ST_Equals(b.footprint, ST_Multi(s.geom))
    ) THEN
        RAISE EXCEPTION 'Imported building attributes or geometry differ from the staged source.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.buildings b
        WHERE b.region_id = v_region_id
          AND (b.footprint IS NULL OR ST_IsEmpty(b.footprint)
               OR NOT ST_IsValid(b.footprint)
               OR ST_SRID(b.footprint) <> 4326
               OR GeometryType(b.footprint) <> 'MULTIPOLYGON')
    ) THEN
        RAISE EXCEPTION 'Invalid building geometry found after import.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.buildings b
        WHERE b.region_id = v_region_id
          AND NOT EXISTS (
              SELECT 1 FROM public.regions r
              WHERE r.id = b.region_id
          )
    ) THEN
        RAISE EXCEPTION 'Orphan building region_id found.';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.buildings b
        JOIN public.regions r ON r.id = b.region_id
        WHERE b.region_id = v_region_id
          AND NOT ST_Intersects(r.boundary, b.footprint)
    ) THEN
        RAISE EXCEPTION 'A building does not intersect its assigned region boundary.';
    END IF;
END;
$p300_verify$;

SELECT
    r.code,
    COUNT(b.id) AS building_count,
    COUNT(*) FILTER (WHERE b.name IS NULL) AS buildings_without_name,
    COUNT(*) FILTER (WHERE b.building_type IS NULL) AS buildings_without_type,
    COUNT(*) FILTER (WHERE NOT ST_IsValid(b.footprint)) AS invalid_footprints,
    COUNT(*) FILTER (WHERE ST_SRID(b.footprint) <> 4326) AS wrong_srid
FROM public.regions r
JOIN public.buildings b ON b.region_id = r.id
WHERE r.code = 'ing-aoi-demo-01'
GROUP BY r.code;

SELECT ST_Extent(boundary) AS region_extent
FROM public.regions
WHERE code = 'ing-aoi-demo-01';

EXPLAIN ANALYZE
SELECT b.id
FROM public.buildings b
JOIN public.regions r ON r.id = b.region_id
WHERE r.code = 'ing-aoi-demo-01'
  AND ST_Intersects(r.boundary, b.footprint);

-- P3-00: the new database must contain no Ben Thanh region/records.
DO $p300_no_ben_thanh$
BEGIN
    IF EXISTS (SELECT 1 FROM public.regions WHERE code = 'hcm-ben-thanh-1km2') THEN
        RAISE EXCEPTION 'Ben Thanh region found in the new database.';
    END IF;
END;
$p300_no_ben_thanh$;
