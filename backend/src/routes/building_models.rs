//! P3-01C: LOD model asset metadata endpoints for a building.
//!
//! Metadata only — binary assets are served from static storage under
//! `/assets/**` (tower-http ServeDir). URIs stored in
//! `building_model_assets.asset_uri` are constrained by a database CHECK to be
//! server-relative under `/assets/`, so the API can never hand out arbitrary
//! filesystem paths.

use crate::{error::{AppError, Result}, state::AppState};
use axum::{
    extract::{Path, Query, State},
    routing::get,
    Json, Router,
};
use serde::Serialize;
use uuid::Uuid;

#[derive(Debug, Serialize)]
pub struct ModelAssetItem {
    pub building_id: Uuid,
    pub id: Uuid,
    pub lod_level: i16,
    pub format: String,
    pub asset_uri: String,
    pub source_type: String,
    pub source_reference: String,
    pub source_crs: String,
    pub model_transform: Option<serde_json::Value>,
    pub version: i32,
    pub validation_status: String,
    pub license: String,
    pub attribution: String,
    pub known_limitations: Option<String>,
}

#[derive(Debug, Serialize)]
pub struct DataResponse<T> {
    pub data: T,
}

#[derive(Debug, Clone, Copy, serde::Deserialize)]
pub struct ModelsQuery {
    /// Optional upper bound on the returned LOD level (e.g. `max_lod=2`).
    pub max_lod: Option<i16>,
}

pub fn router() -> Router<AppState> {
    Router::new()
        .route(
            "/api/v1/buildings/:building_id/models",
            get(list_building_models),
        )
        // P3-01D: toàn bộ asset hiện có trong study area — frontend gọi một lần
        // thay vì N request per-building.
        .route("/api/v1/models", get(list_all_models))
}

pub async fn list_all_models(
    State(state): State<AppState>,
) -> Result<Json<DataResponse<Vec<ModelAssetItem>>>> {
    let rows: Vec<ModelAssetRow> = sqlx::query_as(
        r#"SELECT id, building_id, lod_level, format, asset_uri, source_type, source_reference,
                  source_crs, model_transform, version, validation_status, license,
                  attribution, known_limitations
           FROM public.building_model_assets
           ORDER BY created_at DESC"#,
    )
    .fetch_all(&state.db)
    .await?;

    let data = rows
        .into_iter()
        .map(|row| {
            if !is_safe_asset_uri(&row.asset_uri) {
                tracing::warn!(uri = %row.asset_uri, "unsafe asset_uri rejected");
                return Err(AppError::Internal(anyhow::anyhow!(
                    "stored asset_uri failed the safety guard"
                )));
            }
            Ok(ModelAssetItem {
                building_id: row.building_id,
                id: row.id,
                lod_level: row.lod_level,
                format: row.format,
                asset_uri: row.asset_uri,
                source_type: row.source_type,
                source_reference: row.source_reference,
                source_crs: row.source_crs,
                model_transform: row.model_transform,
                version: row.version,
                validation_status: row.validation_status,
                license: row.license,
                attribution: row.attribution,
                known_limitations: row.known_limitations,
            })
        })
        .collect::<Result<Vec<_>>>()?;

    Ok(Json(DataResponse { data }))
}

/// Reject anything that is not a server-relative `/assets/...` URI without
/// traversal segments. Defense in depth on top of the database CHECK.
fn is_safe_asset_uri(uri: &str) -> bool {
    uri.starts_with("/assets/")
        && !uri.contains("..")
        && !uri.contains('\\')
        && !uri.contains("//")
        && !uri.to_ascii_lowercase().contains("%2e%2e")
}

pub async fn list_building_models(
    State(state): State<AppState>,
    Path(building_id): Path<Uuid>,
    Query(query): Query<ModelsQuery>,
) -> Result<Json<DataResponse<Vec<ModelAssetItem>>>> {
    let exists: Option<Uuid> =
        sqlx::query_scalar("SELECT id FROM public.buildings WHERE id = $1")
            .bind(building_id)
            .fetch_optional(&state.db)
            .await?;
    if exists.is_none() {
        return Err(AppError::NotFound);
    }

    let max_lod = query.max_lod.unwrap_or(3);
    if !(1..=3).contains(&max_lod) {
        return Err(AppError::BadRequest(
            "max_lod must be between 1 and 3".into(),
        ));
    }

    // Runtime query (not the compile-time `query_as!` macro): the Docker builder
    // has no DATABASE_URL, and the codebase consistently uses runtime queries.
    let rows: Vec<ModelAssetRow> = sqlx::query_as(
        r#"SELECT id, lod_level, format, asset_uri, source_type, source_reference,
                  source_crs, model_transform, version, validation_status, license,
                  attribution, known_limitations
           FROM public.building_model_assets
           WHERE building_id = $1 AND lod_level <= $2
           ORDER BY lod_level DESC, version DESC, created_at DESC"#,
    )
    .bind(building_id)
    .bind(max_lod)
    .fetch_all(&state.db)
    .await?;

    let data = rows
        .into_iter()
        .map(|row| {
            if !is_safe_asset_uri(&row.asset_uri) {
                // A stored URI that fails the guard is never surfaced; it is a
                // data problem that must be fixed at the source.
                tracing::warn!(uri = %row.asset_uri, "unsafe asset_uri rejected");
                return Err(AppError::Internal(anyhow::anyhow!(
                    "stored asset_uri failed the safety guard"
                )));
            }
            Ok(ModelAssetItem {
                building_id,
                id: row.id,
                lod_level: row.lod_level,
                format: row.format,
                asset_uri: row.asset_uri,
                source_type: row.source_type,
                source_reference: row.source_reference,
                source_crs: row.source_crs,
                model_transform: row.model_transform,
                version: row.version,
                validation_status: row.validation_status,
                license: row.license,
                attribution: row.attribution,
                known_limitations: row.known_limitations,
            })
        })
        .collect::<Result<Vec<_>>>()?;

    Ok(Json(DataResponse { data }))
}

#[derive(Debug, sqlx::FromRow)]
struct ModelAssetRow {
    building_id: Uuid,
    id: Uuid,
    lod_level: i16,
    format: String,
    asset_uri: String,
    source_type: String,
    source_reference: String,
    source_crs: String,
    model_transform: Option<serde_json::Value>,
    version: i32,
    validation_status: String,
    license: String,
    attribution: String,
    known_limitations: Option<String>,
}

#[cfg(test)]
mod tests {
    use super::is_safe_asset_uri;

    #[test]
    fn safe_asset_uri_guard() {
        assert!(is_safe_asset_uri("/assets/lod3/model.glb"));
        assert!(!is_safe_asset_uri("/etc/passwd"));
        assert!(!is_safe_asset_uri("/assets/../secrets"));
        assert!(!is_safe_asset_uri("/assets/lod3/..%2F..%2Fetc"));
        assert!(!is_safe_asset_uri("/assets/lod3/a\\b.glb"));
        assert!(!is_safe_asset_uri("https://evil.example/model.glb"));
        assert!(!is_safe_asset_uri("/assets//etc/passwd"));
    }
}
