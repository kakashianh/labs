-- P3-01C: metadata for LOD3 architectural model assets, linked to buildings.
-- Only metadata lives in the database; binary assets are served from static storage.
CREATE TABLE building_model_assets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    building_id UUID NOT NULL REFERENCES buildings(id) ON DELETE CASCADE,
    lod_level SMALLINT NOT NULL,
    format VARCHAR(16) NOT NULL,
    asset_uri VARCHAR(512) NOT NULL,
    source_type VARCHAR(64) NOT NULL,
    source_reference VARCHAR(512) NOT NULL,
    source_crs VARCHAR(32) NOT NULL,
    model_transform JSONB,
    version INTEGER NOT NULL DEFAULT 1,
    validation_status VARCHAR(24) NOT NULL DEFAULT 'pending',
    license VARCHAR(128) NOT NULL,
    attribution VARCHAR(512) NOT NULL,
    known_limitations TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT building_model_assets_lod_check CHECK (lod_level IN (1, 2, 3)),
    CONSTRAINT building_model_assets_format_check CHECK (format IN ('glb', 'gltf', 'cityjson')),
    -- Server-relative URIs under /assets only; keeps handlers from exposing arbitrary files.
    CONSTRAINT building_model_assets_uri_relative_check CHECK (asset_uri LIKE '/assets/%'),
    CONSTRAINT building_model_assets_status_check CHECK (validation_status IN ('pending', 'validated', 'rejected')),
    CONSTRAINT building_model_assets_version_positive CHECK (version >= 1),
    CONSTRAINT building_model_assets_unique_repr UNIQUE (building_id, lod_level, version)
);

CREATE INDEX building_model_assets_building_id_idx ON building_model_assets (building_id);
