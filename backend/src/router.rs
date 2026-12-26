//! Top-level router.

use crate::{middleware::logging::tracing_layer, routes, state::AppState};
use axum::Router;
use tower_http::services::ServeDir;

/// Build the full Axum router with shared state and layers.
pub fn router(state: AppState) -> Router {
    let health_routes = routes::health::router().with_state(state.clone());
    let building_routes = routes::buildings::router().with_state(state.clone());
    let building_detail_routes = routes::building_detail::router().with_state(state.clone());
    let building_neighbor_routes = routes::building_neighbors::router().with_state(state.clone());
    let building_model_routes = routes::building_models::router().with_state(state.clone());
    let floor_routes = routes::floors::router().with_state(state.clone());
    let synthetic_demo_routes = routes::synthetic_demo::router().with_state(state.clone());
    let floor_results_routes = routes::floor_results::router().with_state(state.clone());
    let floor_simulation_init_routes =
        routes::floor_simulation_init::router().with_state(state.clone());
    let region_routes = routes::regions::router().with_state(state.clone());
    let openapi_routes = routes::openapi::router().with_state(state.clone());
    let simulation_routes = routes::simulations::router().with_state(state.clone());
    let spatial_simulation_init_routes =
        routes::spatial_simulation_init::router().with_state(state.clone());
    let spatial_simulation_results_routes =
        routes::spatial_simulation_results::router().with_state(state.clone());
    let spatial_simulation_adjacency_routes =
        routes::spatial_simulation_adjacency::router().with_state(state.clone());
    let spatial_hotspot_routes = routes::spatial_hotspots::router().with_state(state.clone());
    let spatial_risk_routes = routes::spatial_risk::router().with_state(state.clone());
    let spatial_simulation_run_routes =
        routes::spatial_simulation_run::router().with_state(state.clone());
    // P3-01C: static LOD model assets. The directory is configured via
    // ASSETS_DIR (default `assets` relative to the working directory) and only
    // serves files that were baked or mounted at deploy time.
    let assets_dir = std::env::var("ASSETS_DIR").unwrap_or_else(|_| "assets".to_string());
    let asset_files = Router::new().nest_service("/assets", ServeDir::new(assets_dir));
    Router::new()
        .merge(asset_files)
        .merge(health_routes)
        .merge(building_routes)
        .merge(building_detail_routes)
        .merge(building_neighbor_routes)
        .merge(building_model_routes)
        .merge(floor_routes)
        .merge(synthetic_demo_routes)
        .merge(floor_results_routes)
        .merge(floor_simulation_init_routes)
        .merge(region_routes)
        .merge(openapi_routes)
        .merge(simulation_routes)
        .merge(spatial_simulation_init_routes)
        .merge(spatial_simulation_results_routes)
        .merge(spatial_simulation_adjacency_routes)
        .merge(spatial_risk_routes)
        .merge(spatial_hotspot_routes)
        .merge(spatial_simulation_run_routes)
        .with_state(state)
        .layer(tower_http::cors::CorsLayer::permissive())
        .layer(tracing_layer())
}
