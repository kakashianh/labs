use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use backend::{db, router::router, state::AppState};
use serde_json::Value;
use sqlx::postgres::PgPoolOptions;
use testcontainers::{
    core::{IntoContainerPort, WaitFor},
    runners::AsyncRunner,
    GenericImage, ImageExt,
};
use tower::ServiceExt;
use uuid::Uuid;

async fn setup_pool() -> (sqlx::PgPool, Uuid) {
    let container = GenericImage::new("postgis/postgis", "17-3.5")
        .with_wait_for(WaitFor::message_on_stderr(
            "database system is ready to accept connections",
        ))
        .with_exposed_port(5432.tcp())
        .with_env_var("POSTGRES_USER", "gis_test")
        .with_env_var("POSTGRES_PASSWORD", "gis_test")
        .with_env_var("POSTGRES_DB", "gis_test")
        .start()
        .await
        .expect("start PostGIS container");
    let port = container
        .get_host_port_ipv4(5432)
        .await
        .expect("mapped port");
    let url = format!("postgres://gis_test:gis_test@127.0.0.1:{port}/gis_test");
    let pool = PgPoolOptions::new()
        .max_connections(5)
        .connect(&url)
        .await
        .expect("connect DB");
    db::run_migrations(&pool).await.expect("run migrations");

    let region_id: Uuid = sqlx::query_scalar(
        r#"INSERT INTO public.regions
           (code,name,boundary_method,boundary)
           VALUES ('MODELS-REGION','Models Region','fixture',
           ST_GeomFromText('MULTIPOLYGON(((106 10,107 10,107 11,106 11,106 10)))',4326))
           RETURNING id"#,
    )
    .fetch_one(&pool)
    .await
    .expect("insert region");
    (pool, region_id)
}

async fn insert_building(pool: &sqlx::PgPool, region_id: Uuid, external_id: &str) -> Uuid {
    sqlx::query_scalar(
        r#"INSERT INTO public.buildings
           (external_id, osm_type, osm_way_id, region_id, footprint)
           VALUES ($1, 'way', 1, $2,
           ST_GeomFromText('MULTIPOLYGON(((106.1 10.1,106.2 10.1,106.2 10.2,106.1 10.2,106.1 10.1)))',4326))
           RETURNING id"#,
    )
    .bind(external_id)
    .bind(region_id)
    .fetch_one(pool)
    .await
    .expect("insert building")
}

async fn insert_asset_sql(
    pool: &sqlx::PgPool,
    building_id: Uuid,
    lod: i16,
    uri: &str,
    status: &str,
) {
    sqlx::query(
        r#"INSERT INTO public.building_model_assets
           (building_id, lod_level, format, asset_uri, source_type, source_reference,
            source_crs, version, validation_status, license, attribution)
           VALUES ($1, $2, 'glb', $3, 'citygml_tum_lod3', 'https://example.invalid', 'EPSG:25832',
                   1, $4, 'CC BY-SA 4.0', 'test')"#,
    )
    .bind(building_id)
    .bind(lod)
    .bind(uri)
    .bind(status)
    .execute(pool)
    .await
    .expect("insert asset");
}

#[tokio::test]
async fn building_models_api_returns_assets_with_max_lod_filter() {
    let (pool, region_id) = setup_pool().await;
    let building_id = insert_building(&pool, region_id, "way/900000001").await;
    insert_asset_sql(&pool, building_id, 3, "/assets/lod3/a.glb", "pending").await;
    insert_asset_sql(&pool, building_id, 2, "/assets/lod2/b.glb", "validated").await;

    let app = router(AppState::new(pool.clone()));

    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .uri(format!("/api/v1/buildings/{building_id}/models"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .expect("request");
    assert_eq!(response.status(), StatusCode::OK);
    let body: Value = serde_json::from_slice(
        &axum::body::to_bytes(response.into_body(), usize::MAX)
            .await
            .unwrap(),
    )
    .unwrap();
    let items = body["data"].as_array().expect("data array");
    assert_eq!(items.len(), 2, "both LODs returned by default");
    assert_eq!(items[0]["lod_level"], 3, "highest LOD first");
    assert_eq!(items[0]["format"], "glb");
    assert_eq!(items[0]["asset_uri"], "/assets/lod3/a.glb");

    // max_lod filter
    let response = app
        .oneshot(
            Request::builder()
                .uri(format!("/api/v1/buildings/{building_id}/models?max_lod=2"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .expect("request");
    assert_eq!(response.status(), StatusCode::OK);
    let body: Value = serde_json::from_slice(
        &axum::body::to_bytes(response.into_body(), usize::MAX)
            .await
            .unwrap(),
    )
    .unwrap();
    let items = body["data"].as_array().expect("data array");
    assert_eq!(items.len(), 1, "only LOD <= 2 returned");
    assert_eq!(items[0]["validation_status"], "validated");
}

#[tokio::test]
async fn building_models_api_404_for_unknown_building_and_empty_for_missing_assets() {
    let (pool, region_id) = setup_pool().await;
    let building_id = insert_building(&pool, region_id, "way/900000002").await;
    let app = router(AppState::new(pool.clone()));

    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .uri(format!("/api/v1/buildings/{building_id}/models"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .expect("request");
    assert_eq!(response.status(), StatusCode::OK);
    let body: Value = serde_json::from_slice(
        &axum::body::to_bytes(response.into_body(), usize::MAX)
            .await
            .unwrap(),
    )
    .unwrap();
    assert!(body["data"].as_array().expect("empty list").is_empty());

    let unknown = Uuid::new_v4();
    let response = app
        .oneshot(
            Request::builder()
                .uri(format!("/api/v1/buildings/{unknown}/models"))
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .expect("request");
    assert_eq!(response.status(), StatusCode::NOT_FOUND);
}

#[tokio::test]
async fn building_models_api_serves_static_assets_directory() {
    let (pool, region_id) = setup_pool().await;
    let _ = insert_building(&pool, region_id, "way/900000003").await;
    let app = router(AppState::new(pool.clone()));

    // The pilot asset is committed under backend/assets/lod3/ and served by
    // ServeDir with ASSETS_DIR defaulting to `assets`.
    let response = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/assets/lod3/lod3_building_4018212.glb")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .expect("request");
    assert_eq!(response.status(), StatusCode::OK);

    let response = app
        .oneshot(
            Request::builder()
                .uri("/assets/lod3/../Cargo.toml")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .expect("request");
    assert_ne!(response.status(), StatusCode::OK, "traversal must not pass");
}
