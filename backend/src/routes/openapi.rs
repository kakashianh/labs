//! OpenAPI specification and interactive API documentation.

use crate::state::AppState;
use axum::{
    response::{Html, IntoResponse},
    routing::get,
    Router,
};

pub fn router() -> Router<AppState> {
    Router::new()
        .route("/api-docs/openapi.json", get(openapi_json))
        .route("/docs", get(swagger_ui))
}

async fn openapi_json() -> impl IntoResponse {
    (
        [("content-type", "application/json; charset=utf-8")],
        include_str!("../../openapi/openapi.json"),
    )
}

async fn swagger_ui() -> Html<&'static str> {
    Html(include_str!("../../openapi/swagger-ui.html"))
}

#[cfg(test)]
mod tests {
    #[test]
    fn openapi_spec_is_valid_and_documents_building_list() {
        let spec: serde_json::Value =
            serde_json::from_str(include_str!("../../openapi/openapi.json"))
                .expect("OpenAPI JSON must be valid");
        assert_eq!(spec["openapi"], "3.0.3");
        assert!(spec["paths"]["/api/v1/buildings"]["get"].is_object());
        assert!(spec["paths"]["/api/v1/regions"]["get"].is_object());
        assert!(spec["paths"]["/api/v1/regions/{region_id}"]["get"].is_object());
        assert!(spec["paths"]["/api/v1/buildings/{building_id}"]["get"].is_object());
        assert!(spec["paths"]["/api/v1/buildings/{building_id}/neighbors"]["get"].is_object());
        assert!(spec["components"]["schemas"]["BuildingNeighborsResponse"].is_object());
        let neighbor_parameters = spec["paths"]["/api/v1/buildings/{building_id}/neighbors"]["get"]
            ["parameters"]
            .as_array()
            .expect("neighbor query parameters");
        assert!(neighbor_parameters.iter().any(|parameter| {
            parameter["name"] == "radius_m" && parameter["required"].as_bool() == Some(true)
        }));
        assert!(neighbor_parameters.iter().any(|parameter| {
            parameter["name"] == "limit" && parameter["required"].as_bool() == Some(false)
        }));
        assert!(spec["paths"]["/api/v1/simulations/sir"]["post"].is_object());
        assert!(spec["paths"]["/api/v1/simulations/initialize"]["post"].is_object());
        let initialize_floor = &spec["paths"]["/api/v1/simulations/initialize-floor"]["post"];
        assert!(initialize_floor.is_object());
        assert!(spec["components"]["schemas"]["InitializeFloorSirRequest"].is_object());
        assert!(spec["components"]["schemas"]["InitializeFloorSirResponse"].is_object());
        assert!(spec["components"]["schemas"]["InitializedFloorBuilding"].is_object());
        assert!(spec["components"]["schemas"]["InitializedFloor"].is_object());
        assert_eq!(
            spec["components"]["schemas"]["FloorInitialInput"]["required"],
            serde_json::json!(["floor_id", "initial_infected"])
        );
        assert_eq!(
            spec["components"]["schemas"]["InitializeFloorSirRequest"]["additionalProperties"],
            false
        );
        assert_eq!(
            spec["components"]["schemas"]["FloorBuildingInitialInput"]["properties"]["population"]
                ["type"],
            "integer"
        );
        assert!(
            spec["components"]["schemas"]["FloorInitialInput"]["properties"]
                .get("initial_s")
                .is_none()
        );
        assert_eq!(
            spec["components"]["schemas"]["InitializeFloorSirResponse"]["properties"]
                ["simulation_mode"]["enum"],
            serde_json::json!(["floor"])
        );
        assert!(
            spec["paths"]["/api/v1/simulations/{simulation_id}/run"]["post"]["description"]
                .as_str()
                .unwrap()
                .contains("local-only")
        );
        assert!(spec["paths"]["/api/v1/simulations/{simulation_id}/results"]["get"].is_object());
        assert!(spec["paths"]["/api/v1/simulations/{simulation_id}/aggregate"]["get"].is_object());
        assert!(spec["components"]["schemas"]["SpatialResultsResponse"].is_object());
        assert!(spec["components"]["schemas"]["SpatialSirAggregate"].is_object());
        assert!(
            spec["paths"]["/api/v1/simulations/{simulation_id}/risk-classification"]["post"]
                .is_object()
        );
        assert!(
            spec["paths"]["/api/v1/simulations/{simulation_id}/risk-results"]["get"].is_object()
        );
        assert!(
            spec["paths"]["/api/v1/simulations/{simulation_id}/risk-aggregate"]["get"].is_object()
        );
        assert!(spec["paths"]["/api/v1/simulations/{simulation_id}/hotspots"]["get"].is_object());
        // P2-09: topology adjacency endpoint
        assert!(
            spec["paths"]["/api/v1/simulations/{simulation_id}/adjacency"]["get"].is_object()
        );
        assert!(spec["components"]["schemas"]["SimulationAdjacencyResponse"].is_object());
        assert!(spec["components"]["schemas"]["SimulationAdjacencyEdge"].is_object());
        assert!(spec["paths"]["/api/v1/simulations/{simulation_id}/floors"]["get"].is_object());
        assert!(spec["paths"]
            ["/api/v1/simulations/{simulation_id}/buildings/{building_id}/floor-states"]["get"]
            .is_object());
        assert!(spec["components"]["schemas"]["FloorResultItem"].is_object());
        assert!(spec["components"]["schemas"]["FloorPagination"].is_object());
        assert!(spec["components"]["schemas"]["FloorResultsResponse"].is_object());
        assert!(spec["components"]["schemas"]["BuildingFloorStatesResponse"].is_object());
        assert_eq!(
            spec["paths"]["/api/v1/simulations/{simulation_id}/floors"]["get"]["parameters"]
                .as_array()
                .unwrap()
                .iter()
                .filter(|p| p["name"] == "time_step" && p["required"] == true)
                .count(),
            1
        );
        assert!(spec["paths"]
            ["/api/v1/simulations/{simulation_id}/buildings/{building_id}/floor-states"]["get"]
            ["description"]
            .as_str()
            .unwrap()
            .contains("I_b / N_b"));
        assert!(spec["paths"]["/api/v1/buildings/{building_id}/floors"]["get"].is_object());
        assert!(spec["paths"]["/api/v1/buildings/{building_id}/floors"]["post"].is_object());
        assert!(
            spec["paths"]["/api/v1/buildings/{building_id}/floors/validate-population"]["post"]
                .is_object()
        );
        assert!(spec["paths"]["/api/v1/floors/{floor_id}/population"]["put"].is_object());
        assert!(
            spec["paths"]["/api/v1/floors/{floor_id}/population/{version}/verify"]["post"]
                .is_object()
        );
        assert!(spec["paths"]["/api/v1/floors/import"]["post"].is_object());
        assert!(spec["components"]["schemas"]["FloorItem"].is_object());
        assert!(spec["components"]["schemas"]["FloorReadinessResponse"].is_object());
        assert!(spec["components"]["schemas"]["FloorListResponse"].is_object());
        assert!(spec["components"]["schemas"]["FloorImportRequest"].is_object());
        assert!(spec["components"]["schemas"]["FloorImportResponse"].is_object());
        let floor_item = &spec["components"]["schemas"]["FloorItem"]["properties"];
        assert!(floor_item["population_source_type"].is_object());
        assert!(floor_item["population_source_reference"].is_object());
        assert!(floor_item["population_captured_at"].is_object());
        let summary_schema = &spec["components"]["schemas"]["SpatialSirRunSummaryResponse"];
        assert!(summary_schema["required"]
            .as_array()
            .unwrap()
            .contains(&serde_json::json!("simulation_mode")));
        assert_eq!(
            summary_schema["properties"]["simulation_mode"]["enum"],
            serde_json::json!(["building", "floor"])
        );
        assert_eq!(
            spec["paths"]["/api/v1/floors/import"]["post"]["responses"]["400"]["content"]
                ["application/json"]["schema"]["$ref"],
            "#/components/schemas/ErrorResponse"
        );
        assert!(spec["components"]["schemas"]["HotspotsResponse"].is_object());
        assert!(spec["components"]["schemas"]["Hotspot"].is_object());
        assert!(spec["components"]["schemas"]["RiskThresholds"].is_object());
        assert!(spec["components"]["schemas"]["BuildingRisk"].is_object());
        assert!(spec["components"]["schemas"]["RegionRiskSummary"].is_object());
        assert!(spec["components"]["schemas"]["InitializeSpatialSirRequest"].is_object());
        assert!(spec["components"]["schemas"]["SirSimulationRequest"].is_object());
        assert!(spec["components"]["schemas"]["SirSimulationResponse"].is_object());
        assert!(spec["components"]["schemas"]["SirSimulationPoint"].is_object());
        assert_eq!(
            spec["paths"]["/api/v1/regions/{region_id}"]["get"]["parameters"][0]["schema"]
                ["format"],
            "uuid"
        );
        assert!(spec["components"]["schemas"]["RegionDetail"].is_object());
        assert!(spec["components"]["schemas"]["BuildingDetail"].is_object());
        assert_eq!(
            spec["paths"]["/api/v1/buildings"]["get"]["parameters"][1]["schema"]["maximum"],
            500
        );
        assert_eq!(
            spec["components"]["schemas"]["MultiPolygon"]["properties"]["type"]["enum"][0],
            "MultiPolygon"
        );
    }
}
