//! P3-02G: tightly scoped provisioning of schematic synthetic demo buildings.
//!
//! This route is disabled unless P3_02G_PROVISIONING_TOKEN is configured on
//! the API deployment. It does not use the placeholder AuthUser extractor.

use crate::{
    error::{AppError, Result},
    state::AppState,
};
use axum::{
    extract::State,
    http::{HeaderMap, StatusCode},
    routing::post,
    Json, Router,
};
use serde::{Deserialize, Serialize};
use sqlx::Row;
use uuid::Uuid;

const TOKEN_HEADER: &str = "x-p3-02g-provisioning-token";

#[derive(Debug, Deserialize)]
pub struct ProvisionSyntheticDemoRequest {
    pub run_id: Uuid,
    pub center_longitude: f64,
    pub center_latitude: f64,
    #[serde(default = "default_building_radius")]
    pub building_radius_m: f64,
}

fn default_building_radius() -> f64 {
    20.0
}

#[derive(Debug, Serialize)]
pub struct ProvisionedSyntheticBuilding {
    pub building_id: Uuid,
    pub external_id: String,
}

#[derive(Debug, Serialize)]
pub struct ProvisionSyntheticDemoResponse {
    pub run_id: Uuid,
    pub region_id: Uuid,
    pub buildings: Vec<ProvisionedSyntheticBuilding>,
    pub provenance: &'static str,
    pub geometry_kind: &'static str,
}

pub fn router() -> Router<AppState> {
    Router::new().route(
        "/api/v1/internal/p3-02g/synthetic-demo/provision",
        post(provision_synthetic_demo),
    )
}

fn token_matches(expected: &[u8], supplied: &[u8]) -> bool {
    let max_len = expected.len().max(supplied.len());
    let mut difference = expected.len() ^ supplied.len();
    for index in 0..max_len {
        let left = expected.get(index).copied().unwrap_or(0);
        let right = supplied.get(index).copied().unwrap_or(0);
        difference |= usize::from(left ^ right);
    }
    difference == 0
}

fn authorize(headers: &HeaderMap) -> Result<()> {
    let expected = std::env::var("P3_02G_PROVISIONING_TOKEN").unwrap_or_default();
    if expected.len() < 32 {
        // Disabled by default; do not reveal whether a token was configured.
        return Err(AppError::NotFound);
    }
    let supplied = headers
        .get(TOKEN_HEADER)
        .and_then(|value| value.to_str().ok())
        .unwrap_or_default();
    if !token_matches(expected.as_bytes(), supplied.as_bytes()) {
        return Err(AppError::NotFound);
    }
    Ok(())
}

fn validate_request(request: &ProvisionSyntheticDemoRequest) -> Result<()> {
    if !request.center_longitude.is_finite()
        || !(-180.0..=180.0).contains(&request.center_longitude)
    {
        return Err(AppError::BadRequest(
            "center_longitude must be finite and between -180 and 180".into(),
        ));
    }
    if !request.center_latitude.is_finite()
        || !(-85.0..=85.0).contains(&request.center_latitude)
    {
        return Err(AppError::BadRequest(
            "center_latitude must be finite and between -85 and 85".into(),
        ));
    }
    if !request.building_radius_m.is_finite()
        || !(5.0..=50.0).contains(&request.building_radius_m)
    {
        return Err(AppError::BadRequest(
            "building_radius_m must be between 5 and 50".into(),
        ));
    }
    Ok(())
}

pub async fn provision_synthetic_demo(
    State(state): State<AppState>,
    headers: HeaderMap,
    Json(request): Json<ProvisionSyntheticDemoRequest>,
) -> Result<(StatusCode, Json<ProvisionSyntheticDemoResponse>)> {
    authorize(&headers)?;
    validate_request(&request)?;

    let mut tx = state.db.begin().await?;
    // Serialize retries of the same idempotency key. Hash collisions only
    // serialize unrelated requests; they cannot mix their rows.
    sqlx::query("SELECT pg_advisory_xact_lock(hashtextextended($1, 0))")
        .bind(request.run_id.to_string())
        .execute(&mut *tx)
        .await?;

    if let Some(existing) = sqlx::query(
        r#"SELECT r.region_id, b.id AS building_id, b.external_id
           FROM public.p3_02g_demo_runs r
           JOIN public.buildings b ON b.synthetic_demo_run_id = r.run_id
           WHERE r.run_id = $1
           ORDER BY b.external_id"#,
    )
    .bind(request.run_id)
    .fetch_all(&mut *tx)
    .await?
    .first()
    .map(|row| row.try_get::<Uuid, _>("region_id"))
    .transpose()?
    {
        let rows = sqlx::query(
            r#"SELECT id AS building_id, external_id
               FROM public.buildings
               WHERE synthetic_demo_run_id = $1
               ORDER BY external_id"#,
        )
        .bind(request.run_id)
        .fetch_all(&mut *tx)
        .await?;
        if rows.len() != 2 {
            return Err(AppError::Conflict(
                "existing synthetic demo run is incomplete; refusing to repair it implicitly"
                    .into(),
            ));
        }
        let buildings = rows
            .into_iter()
            .map(|row| {
                Ok(ProvisionedSyntheticBuilding {
                    building_id: row.try_get("building_id")?,
                    external_id: row.try_get("external_id")?,
                })
            })
            .collect::<std::result::Result<Vec<_>, sqlx::Error>>()?;
        tx.commit().await?;
        return Ok((
            StatusCode::OK,
            Json(ProvisionSyntheticDemoResponse {
                run_id: request.run_id,
                region_id: existing,
                buildings,
                provenance: "SYNTHETIC:P3-02G",
                geometry_kind: "schematic_not_surveyed",
            }),
        ));
    }

    let source_reference = format!("SYNTHETIC:P3-02G:{}", request.run_id);
    let region_code = format!("synthetic:p3-02g:{}", request.run_id);
    let region_id: Uuid = sqlx::query_scalar(
        r#"INSERT INTO public.regions
           (code, name, description, boundary_method, source_reference, boundary)
           SELECT $1, 'P3-02G Synthetic Demo Region',
                  'Fictional schematic area; not a surveyed geographic boundary.',
                  'synthetic_demo',
                  $2,
                  ST_Multi(ST_Buffer(
                      ST_SetSRID(ST_MakePoint($3, $4), 4326)::geography,
                      $5
                  )::geometry)::geometry(MultiPolygon, 4326)
           RETURNING id"#,
    )
    .bind(&region_code)
    .bind(&source_reference)
    .bind(request.center_longitude)
    .bind(request.center_latitude)
    .bind(request.building_radius_m * 5.0 + 50.0)
    .fetch_one(&mut *tx)
    .await?;

    sqlx::query(
        "INSERT INTO public.p3_02g_demo_runs (run_id, region_id) VALUES ($1, $2)",
    )
    .bind(request.run_id)
    .bind(region_id)
    .execute(&mut *tx)
    .await?;

    let mut buildings = Vec::with_capacity(2);
    for (index, bearing) in [90.0_f64, 270.0_f64].into_iter().enumerate() {
        let external_id = format!(
            "synthetic:p3-02g:{}:building:{}",
            request.run_id,
            index + 1
        );
        let building_id: Uuid = sqlx::query_scalar(
            r#"WITH center AS (
                   SELECT ST_SetSRID(ST_MakePoint($5, $6), 4326)::geography AS point
               ),
               location AS (
                   SELECT ST_Project(point, $7, radians($8)) AS point FROM center
               )
               INSERT INTO public.buildings
                   (external_id, osm_type, osm_id, osm_way_id, region_id,
                    name, building_type, footprint, synthetic_demo_run_id)
               SELECT $1, 'synthetic', NULL, NULL, $2,
                      $3, 'demo_schematic',
                      ST_Multi(ST_Buffer(point, $4)::geometry)::geometry(MultiPolygon, 4326),
                      $9
               FROM location
               RETURNING id"#,
        )
        .bind(&external_id)
        .bind(region_id)
        .bind(format!("P3-02G Demo Building {}", index + 1))
        .bind(request.building_radius_m)
        .bind(request.center_longitude)
        .bind(request.center_latitude)
        .bind(request.building_radius_m * 2.5 + 10.0)
        .bind(bearing)
        .bind(request.run_id)
        .fetch_one(&mut *tx)
        .await?;

        buildings.push(ProvisionedSyntheticBuilding {
            building_id,
            external_id,
        });
    }

    tx.commit().await?;
    Ok((
        StatusCode::CREATED,
        Json(ProvisionSyntheticDemoResponse {
            run_id: request.run_id,
            region_id,
            buildings,
            provenance: "SYNTHETIC:P3-02G",
            geometry_kind: "schematic_not_surveyed",
        }),
    ))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn provisioning_token_comparison_requires_exact_match() {
        assert!(token_matches(
            b"0123456789abcdef0123456789abcdef",
            b"0123456789abcdef0123456789abcdef"
        ));
        assert!(!token_matches(
            b"0123456789abcdef0123456789abcdef",
            b"0123456789abcdef0123456789abcdeg"
        ));
        assert!(!token_matches(b"secret", b"secret-longer"));
        assert!(!token_matches(b"secret-longer", b"secret"));
    }

    #[test]
    fn provisioning_request_rejects_invalid_coordinates_and_radius() {
        let valid = ProvisionSyntheticDemoRequest {
            run_id: Uuid::new_v4(),
            center_longitude: 106.7,
            center_latitude: 10.8,
            building_radius_m: 20.0,
        };
        assert!(validate_request(&valid).is_ok());

        let invalid_longitude = ProvisionSyntheticDemoRequest {
            center_longitude: f64::NAN,
            ..valid
        };
        assert!(validate_request(&invalid_longitude).is_err());
    }
}
