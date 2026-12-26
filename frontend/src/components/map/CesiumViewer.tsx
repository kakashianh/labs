import { useCallback, useEffect, useRef, useState } from 'react'
import * as Cesium from 'cesium'
import 'cesium/Build/Cesium/Widgets/widgets.css'
import { fetchAllModelAssets } from '../../services/building-models'
import { lod3ModelMatrix } from '../../services/lod3-transform'
import BuildingInfoPanel from './BuildingInfoPanel'
import { fetchBuildingDetail, fetchAllBuildings, fetchRegions } from '../../services/gis-api'
import { buildingsToFeatureCollection, isSelectedEntityRemoved } from '../../services/gis-data'
import type { Building } from '../../types/gis'
import SpatialSimulationControls, { type SpatialColorMetric } from '../simulation/SpatialSimulationControls'
import FloorExplorerPanel from '../simulation/FloorExplorerPanel'
import { getBuildingDisplayRisk, type SimulationAdjacency, type SpatialSimulationFrame } from '../../services/spatial-simulation.ts'
import { ratioBucketStyle } from '../../services/risk-colors.ts'
import { TREE_LAYER_ANCHOR, TREE_LAYER_COUNTS, TREE_LAYER_URL } from '../../services/tree-layer.ts'
import {
  getFloorDemoColor,
  resolveFloorPick,
  type BuildingFloorStates,
} from '../../services/floor-results.ts'

type LoadState = 'loading' | 'ready' | 'empty' | 'error'

const DEFAULT_BUILDING_FILL = Cesium.Color.CORNFLOWERBLUE.withAlpha(0.35)
const SELECTED_BUILDING_FILL = Cesium.Color.ORANGE.withAlpha(0.75)
const UUID_PATTERN = /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

// P3-01D: tô màu risk/SIR lên LOD3 model ở lớp hiển thị (không sửa GLB gốc).
// tint = null → trả model về màu gốc. Model không có outline nên hotspot dùng
// tint vàng nhạt thay cho viền vàng của polygon.
const LOD3_TINT_BLEND = 0.65
const LOD3_HOTSPOT_TINT = Cesium.Color.fromCssColorString('#fde047')

function applyLod3ModelStyle(
  model: Cesium.Model,
  tint: Cesium.Color | null,
  hotspotHighlighted: boolean,
): void {
  if (model.isDestroyed()) return
  if (tint) {
    model.color = tint.withAlpha(1)
    model.colorBlendMode = Cesium.ColorBlendMode.MIX
    model.colorBlendAmount = LOD3_TINT_BLEND
    return
  }
  if (hotspotHighlighted) {
    model.color = LOD3_HOTSPOT_TINT
    model.colorBlendMode = Cesium.ColorBlendMode.MIX
    model.colorBlendAmount = 0.3
    return
  }
  model.color = Cesium.Color.WHITE
  model.colorBlendMode = Cesium.ColorBlendMode.HIGHLIGHT
  model.colorBlendAmount = 1
}

const BASEMAP_URL =
  'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
const BASEMAP_CREDIT =
  'Sources: Esri, DigitalGlobe, GeoEye, i-cubed, USDA FSA, USGS, AEX, Getmapping, Aerogrid, IGN, IGP, swisstopo, and the GIS User Community'
const FALLBACK_BASEMAP_URL = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'

export default function CesiumViewer() {
  const [loadState, setLoadState] = useState<LoadState>('loading')
  const [regionCount, setRegionCount] = useState(0)
  const [buildingCount, setBuildingCount] = useState(0)
  const [skippedCount, setSkippedCount] = useState(0)
  const [errorMessage, setErrorMessage] = useState<string | null>(null)
  const [basemapWarning, setBasemapWarning] = useState<string | null>(null)
  const [selectedBuildingId, setSelectedBuildingId] = useState<string | null>(null)
  const [selectedFloorId, setSelectedFloorId] = useState<string | null>(null)
  const [floorStates, setFloorStates] = useState<BuildingFloorStates | null>(null)
  const [buildingDetail, setBuildingDetail] = useState<Building | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [detailError, setDetailError] = useState<string | null>(null)
  const [spatialFrame, setSpatialFrame] = useState<SpatialSimulationFrame | null>(null)
  const [spatialMetric, setSpatialMetric] = useState<SpatialColorMetric>('risk_level')
  const [buildingLayerVisible, setBuildingLayerVisible] = useState(false)
  const [hotspotLayerVisible, setHotspotLayerVisible] = useState(false)
  // P2-09: topology layer (adjacency edges) cho run building-mode.
  const [topologyLayerVisible, setTopologyLayerVisible] = useState(false)
  const [simulationAdjacency, setSimulationAdjacency] = useState<SimulationAdjacency | null>(null)
  const [selectedHotspotId, setSelectedHotspotId] = useState<string | null>(null)
  const [simulationSelectionMode, setSimulationSelectionMode] = useState(false)
  const [simulationSelectedBuildingIds, setSimulationSelectedBuildingIds] = useState<string[]>([])
  const viewerRef = useRef<Cesium.Viewer | null>(null)
  const buildingDataSourceRef = useRef<Cesium.GeoJsonDataSource | null>(null)
  // P3-01D: LOD3 model primitives và trạng thái tải asset (fallback = giữ footprint).
  const lodModelsRef = useRef<Cesium.Model[]>([])
  const [lodModelCount, setLodModelCount] = useState(0)
  const [lodModelLoading, setLodModelLoading] = useState(false)
  const [lodModelError, setLodModelError] = useState<string | null>(null)
  // Lớp cây xanh 3D (một model low-poly gộp sẵn, bật/tắt bằng checkbox).
  const treeModelRef = useRef<Cesium.Model | null>(null)
  const treeLayerVisibleRef = useRef(true)
  const [treeLayerVisible, setTreeLayerVisible] = useState(true)
  const [treeLayerError, setTreeLayerError] = useState<string | null>(null)
  const hotspotDataSourceRef = useRef<Cesium.GeoJsonDataSource | null>(null)
  const hotspotLoadVersionRef = useRef(0)
  // P3-02E: overlay nhãn tầng đang chọn, gắn tại centroid footprint của building.
  const floorOverlayEntityRef = useRef<Cesium.Entity | null>(null)
  const floorStackEntitiesRef = useRef<Cesium.Entity[]>([])
  const clearSelectionRef = useRef<(() => void) | null>(null)
  const selectedBuildingIdRef = useRef<string | null>(null)
  const selectionModeRef = useRef(false)
  const simulationSelectionRef = useRef<string[]>([])

  useEffect(() => {
    if (!selectedBuildingId) {
      setBuildingDetail(null)
      setDetailLoading(false)
      setDetailError(null)
      return
    }

    const controller = new AbortController()
    const requestedId = selectedBuildingId
    setBuildingDetail(null)
    setDetailLoading(true)
    setDetailError(null)

    void fetchBuildingDetail(requestedId, controller.signal)
      .then((detail) => {
        if (
          !controller.signal.aborted &&
          selectedBuildingIdRef.current === requestedId &&
          detail.id === requestedId
        ) {
          setBuildingDetail(detail)
        }
      })
      .catch((error: unknown) => {
        if (
          controller.signal.aborted ||
          selectedBuildingIdRef.current !== requestedId
        ) return
        if (error instanceof Error && error.name === 'AbortError') return
        setDetailError(
          error instanceof Error ? error.message : 'Không thể tải thông tin công trình.',
        )
      })
      .finally(() => {
        if (!controller.signal.aborted && selectedBuildingIdRef.current === requestedId) {
          setDetailLoading(false)
        }
      })

    return () => controller.abort()
  }, [selectedBuildingId])

  useEffect(() => {
    const container = document.querySelector<HTMLDivElement>('[data-testid="cesium-viewer"]')
    if (!container) return

    const controller = new AbortController()
    const ionToken = import.meta.env.VITE_CESIUM_ION_TOKEN as string | undefined

    if (ionToken) Cesium.Ion.defaultAccessToken = ionToken

    let viewer: Cesium.Viewer
    try {
      viewer = new Cesium.Viewer(container, {
        animation: false,
        timeline: false,
        geocoder: false,
        baseLayerPicker: false,
        homeButton: false,
        sceneModePicker: false,
        navigationHelpButton: false,
        fullscreenButton: false,
        infoBox: false,
        selectionIndicator: false,
        // Add imagery after the Viewer is ready so a failed tile service can be
        // replaced without taking down the globe or the building data source.
        baseLayer: false,
      })
    } catch (error) {
      setLoadState('error')
      setErrorMessage(
        error instanceof Error
          ? `Không thể khởi tạo Cesium/WebGL: ${error.message}`
          : 'Không thể khởi tạo Cesium/WebGL trong trình duyệt này.',
      )
      return
    }

    viewerRef.current = viewer
    // Dev-only hook cho kiểm chứng tự động (không có ở production build).
    if (import.meta.env?.DEV) {
      ;(window as unknown as { __cesiumViewer?: Cesium.Viewer }).__cesiumViewer = viewer
    }
    viewer.scene.globe.show = true
    viewer.scene.globe.baseColor = Cesium.Color.fromCssColorString('#dbeafe')
    viewer.scene.backgroundColor = Cesium.Color.fromCssColorString('#0b1220')

    // Surface renderer failures in the map status instead of leaving users with
    // an unexplained black canvas. Preserve the globe/data layers when imagery
    // or WebGL reports a recoverable problem.
    const handleRenderError = (_scene: Cesium.Scene, error: unknown) => {
      const message = error instanceof Error ? error.message : String(error)
      setBasemapWarning(`Cesium gặp lỗi khi render: ${message}`)
    }
    const handleWebglContextLost = (event: Event) => {
      event.preventDefault()
      setBasemapWarning('WebGL context bị mất; bản đồ đang chờ trình duyệt khôi phục đồ họa.')
    }
    const handleWebglContextRestored = () => {
      setBasemapWarning(null)
      if (!viewer.isDestroyed()) viewer.scene.requestRender()
    }
    viewer.scene.renderError.addEventListener(handleRenderError)
    viewer.scene.canvas.addEventListener('webglcontextlost', handleWebglContextLost)
    viewer.scene.canvas.addEventListener('webglcontextrestored', handleWebglContextRestored)

    const primaryImageryProvider = new Cesium.UrlTemplateImageryProvider({
      url: BASEMAP_URL,
      credit: new Cesium.Credit(BASEMAP_CREDIT),
    })
    const primaryImageryLayer = viewer.imageryLayers.addImageryProvider(primaryImageryProvider)
    let fallbackImageryActivated = false
    const removeImageryErrorListener = primaryImageryProvider.errorEvent.addEventListener((tileError) => {
      if (fallbackImageryActivated || viewer.isDestroyed()) return

      // Cesium only retries a failed imagery request when the error listener
      // explicitly opts in. Retry transient failures twice, then switch source.
      if (tileError.timesRetried < 2) {
        tileError.retry = true
        return
      }

      fallbackImageryActivated = true
      viewer.imageryLayers.remove(primaryImageryLayer, true)
      viewer.imageryLayers.addImageryProvider(new Cesium.UrlTemplateImageryProvider({
        url: FALLBACK_BASEMAP_URL,
        credit: new Cesium.Credit('© OpenStreetMap contributors'),
      }))
      setBasemapWarning('Không tải được ảnh nền vệ tinh; đã chuyển sang OpenStreetMap.')
      viewer.scene.requestRender()
    })

    // P3-00: mặc định nhìn vào AOI demo Ingolstadt (phố cổ, trong cửa sổ TUM LOD3).
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(11.4205, 48.7625, 3000),
      orientation: {
        heading: 0,
        pitch: Cesium.Math.toRadians(-55),
        roll: 0,
      },
    })

    const clickHandler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas)
    let selectedEntity: Cesium.Entity | undefined
    let selectedOriginalMaterial: Cesium.MaterialProperty | undefined
    let cleanupDataSourceListeners: (() => void) | null = null

    const restoreSelectedStyle = () => {
      if (selectedEntity?.polygon) {
        selectedEntity.polygon.material =
          selectedOriginalMaterial ?? new Cesium.ColorMaterialProperty(DEFAULT_BUILDING_FILL)
      }
      selectedEntity = undefined
      selectedOriginalMaterial = undefined
    }

    const clearSelection = () => {
      restoreSelectedStyle()
      selectedBuildingIdRef.current = null
      setSelectedBuildingId(null)
      setSelectedFloorId(null)
    }
    clearSelectionRef.current = clearSelection

    async function loadBuildingData() {
      try {
        const [regionsResponse, buildings] = await Promise.all([
          fetchRegions(controller.signal),
          fetchAllBuildings(undefined, controller.signal),
        ])

        if (controller.signal.aborted || viewer.isDestroyed()) return

        setRegionCount(regionsResponse.data.length)
        setBuildingCount(buildings.length)

        const { featureCollection, skippedCount: invalidGeometryCount } =
          buildingsToFeatureCollection(buildings)
        setSkippedCount(invalidGeometryCount)

        if (featureCollection.features.length === 0) {
          setLoadState('empty')
          return
        }

        const dataSource = await Cesium.GeoJsonDataSource.load(
          featureCollection as Parameters<typeof Cesium.GeoJsonDataSource.load>[0],
          {
            clampToGround: true,
            stroke: Cesium.Color.STEELBLUE,
            strokeWidth: 1.5,
            fill: DEFAULT_BUILDING_FILL,
          },
        )

        if (controller.signal.aborted || viewer.isDestroyed()) return

        await viewer.dataSources.add(dataSource)
        buildingDataSourceRef.current = dataSource
        if (controller.signal.aborted || viewer.isDestroyed()) return

        // Keep React selection state in sync if a selected Cesium entity or its
        // entire data source is removed while the viewer remains mounted.
        const handleEntitiesChanged = (
          _collection: Cesium.EntityCollection,
          _added: Cesium.Entity[],
          removed: Cesium.Entity[],
        ) => {
          if (isSelectedEntityRemoved(selectedEntity, removed)) clearSelection()
        }
        const handleDataSourceRemoved = (
          _collection: Cesium.DataSourceCollection,
          removedDataSource: Cesium.DataSource,
        ) => {
          if (removedDataSource === dataSource) clearSelection()
        }

        dataSource.entities.collectionChanged.addEventListener(handleEntitiesChanged)
        viewer.dataSources.dataSourceRemoved.addEventListener(handleDataSourceRemoved)
        cleanupDataSourceListeners = () => {
          dataSource.entities.collectionChanged.removeEventListener(handleEntitiesChanged)
          viewer.dataSources.dataSourceRemoved.removeEventListener(handleDataSourceRemoved)
        }

        clickHandler.setInputAction((movement: Cesium.ScreenSpaceEventHandler.PositionedEvent) => {
          const picked = viewer.scene.pick(movement.position)
          const entity =
            picked?.id instanceof Cesium.Entity ? (picked.id as Cesium.Entity) : undefined

          // P3-01D: click vào LOD3 model → picked.primitive là Cesium.Model với
          // id = building id (string, không phải Entity). Xử lý trước nhánh
          // "empty space" vì model không có entity đi kèm.
          const primitive = (picked as { primitive?: unknown } | undefined)?.primitive
          if (!entity && primitive instanceof Cesium.Model) {
            const modelBuildingId = typeof primitive.id === 'string' ? primitive.id : null
            if (modelBuildingId && UUID_PATTERN.test(modelBuildingId)) {
              if (selectionModeRef.current) {
                const current = new Set(simulationSelectionRef.current)
                if (current.has(modelBuildingId)) current.delete(modelBuildingId)
                else current.add(modelBuildingId)
                const next = [...current].sort()
                simulationSelectionRef.current = next
                setSimulationSelectedBuildingIds(next)
                return
              }
              if (selectedBuildingIdRef.current !== modelBuildingId) setSelectedFloorId(null)
              selectedBuildingIdRef.current = modelBuildingId
              setSelectedBuildingId(modelBuildingId)
              return
            }
            return
          }

          // Empty globe/map space clears the active selection. A non-building
          // entity is ignored so it cannot accidentally replace the panel state.
          if (!entity) {
            clearSelection()
            setSelectedHotspotId(null)
            return
          }

          const clusterId = entity.properties?.clusterId?.getValue(Cesium.JulianDate.now())
          if (typeof clusterId === 'string') {
            setSelectedHotspotId(clusterId)
            clearSelection()
            return
          }
          // P3-02E: overlay tầng mang cả building_id và floor_id; picking phải
          // trả đúng cặp này trước khi kiểm tra polygon.
          const pickedFloor = resolveFloorPick({
            buildingId: entity.properties?.buildingId?.getValue(Cesium.JulianDate.now()),
            floorId: entity.properties?.floorId?.getValue(Cesium.JulianDate.now()),
          })
          if (pickedFloor) {
            setSelectedHotspotId(null)
            if (selectedBuildingIdRef.current !== pickedFloor.buildingId) {
              restoreSelectedStyle()
              selectedBuildingIdRef.current = pickedFloor.buildingId
              setSelectedBuildingId(pickedFloor.buildingId)
            }
            setSelectedFloorId(pickedFloor.floorId)
            return
          }
          if (!entity.polygon) return
          setSelectedHotspotId(null)

          const propertyId = entity.properties?.buildingId?.getValue(Cesium.JulianDate.now())
          if (typeof propertyId !== 'string' || !UUID_PATTERN.test(propertyId)) return
          if (selectedBuildingIdRef.current !== propertyId) setSelectedFloorId(null)

          if (selectionModeRef.current) {
            const current = new Set(simulationSelectionRef.current)
            if (current.has(propertyId)) current.delete(propertyId)
            else current.add(propertyId)
            const next = [...current].sort()
            simulationSelectionRef.current = next
            setSimulationSelectedBuildingIds(next)
            return
          }

          if (selectedEntity !== entity) {
            restoreSelectedStyle()
            selectedEntity = entity
            selectedOriginalMaterial = entity.polygon.material
            entity.polygon.material = new Cesium.ColorMaterialProperty(SELECTED_BUILDING_FILL)
          }
          selectedBuildingIdRef.current = propertyId
          setSelectedBuildingId(propertyId)
        }, Cesium.ScreenSpaceEventType.LEFT_CLICK)

        setLoadState('ready')
        void loadLod3Models()
        void loadTreeLayer()
        void viewer.flyTo(dataSource).catch(() => {
          // A camera flight failure should not hide successfully loaded features.
        })
      } catch (error) {
        if (controller.signal.aborted) return
        setLoadState('error')
        setErrorMessage(
          error instanceof Error ? error.message : 'Không thể tải dữ liệu GIS từ Backend.',
        )
      }
    }

    // P3-01D: nạp LOD3 model asset (metadata từ /api/v1/models + GLB tĩnh).
    // Lớp độc lập với footprint: lỗi model không ảnh hưởng dữ liệu 2D.
    // Fallback theo từng asset: asset lỗi bị bỏ qua (giữ footprint của building
    // đó), gom warning, các asset còn lại vẫn tiếp tục tải.
    async function loadLod3Models() {
      setLodModelLoading(true)
      try {
        const assets = await fetchAllModelAssets(controller.signal)
        if (controller.signal.aborted || viewer.isDestroyed()) return
        let loaded = 0
        const failed: string[] = []
        for (const asset of assets) {
          if (controller.signal.aborted || viewer.isDestroyed()) return
          if (asset.format !== 'glb') continue
          const anchor = asset.model_transform?.anchor
          if (!anchor) {
            failed.push(`${asset.asset_uri}: thiếu model_transform.anchor`)
            continue
          }
          try {
            // P3-01E: phép toán dựng modelMatrix nằm ở module thuần
            // services/lod3-transform.ts (có test node). GLB giữ toạ độ tuyệt đối
            // EPSG:25832; ENU tại anchor + Q⁻¹ + dời về gốc (hạ nền về ellipsoid 0
            // cho globe phẳng demo) cho ra ECEF đúng anchor WGS84.
            const modelMatrix = Cesium.Matrix4.fromColumnMajorArray(lod3ModelMatrix(anchor))

            const model = await Cesium.Model.fromGltfAsync({
              url: asset.asset_uri,
              modelMatrix,
              id: asset.building_id,
              show: true,
            })
            if (controller.signal.aborted || viewer.isDestroyed()) {
              model.destroy()
              return
            }
            viewer.scene.primitives.add(model)
            lodModelsRef.current.push(model)
            loaded += 1

            // Ẩn polygon của building có model để tránh z-fighting; picking đi
            // qua model (model.id = building id).
            const dataSource = buildingDataSourceRef.current
            const hidden = dataSource?.entities.values.find(
              (entity) =>
                entity.properties?.buildingId?.getValue(Cesium.JulianDate.now()) === asset.building_id,
            )
            if (hidden?.polygon) hidden.polygon.show = new Cesium.ConstantProperty(false)
          } catch (error) {
            const reason = error instanceof Error ? error.message : String(error)
            failed.push(`${asset.asset_uri}: ${reason}`)
          }
        }
        if (controller.signal.aborted || viewer.isDestroyed()) return
        setLodModelCount(loaded)
        if (failed.length > 0) {
          setLodModelError(
            (previous) =>
              previous ?? `Không tải được ${failed.length} asset LOD3 — ${failed.join('; ')}.`,
          )
        }
      } catch (error) {
        if (controller.signal.aborted) return
        // Fallback: footprint 2D vẫn hiển thị, chỉ báo warning.
        setLodModelError(
          (previous) =>
            previous ?? (error instanceof Error ? error.message : 'Không tải được model LOD3.'),
        )
      } finally {
        if (!controller.signal.aborted) setLodModelLoading(false)
      }
    }

    // Lớp cây xanh 3D: một GLB low-poly gộp sẵn (scripts/generate-trees-glb.mjs)
    // đặt tại anchor ENU của AOI. Lỗi tải model chỉ là warning, không ảnh hưởng
    // footprint/simulation.
    async function loadTreeLayer() {
      try {
        const model = await Cesium.Model.fromGltfAsync({
          url: TREE_LAYER_URL,
          modelMatrix: Cesium.Transforms.eastNorthUpToFixedFrame(
            Cesium.Cartesian3.fromDegrees(TREE_LAYER_ANCHOR.lon, TREE_LAYER_ANCHOR.lat, 0),
          ),
          id: 'tree-layer',
          show: treeLayerVisibleRef.current,
        })
        if (controller.signal.aborted || viewer.isDestroyed()) {
          model.destroy()
          return
        }
        viewer.scene.primitives.add(model)
        treeModelRef.current = model
      } catch (error) {
        if (controller.signal.aborted) return
        setTreeLayerError(error instanceof Error ? error.message : 'Không tải được lớp cây xanh 3D.')
      }
    }

    void loadBuildingData()

    return () => {
      controller.abort()
      removeImageryErrorListener()
      viewer.scene.renderError.removeEventListener(handleRenderError)
      viewer.scene.canvas.removeEventListener('webglcontextlost', handleWebglContextLost)
      viewer.scene.canvas.removeEventListener('webglcontextrestored', handleWebglContextRestored)
      cleanupDataSourceListeners?.()
      clearSelectionRef.current = null
      // P3-01D: giải phóng model primitives trước khi huỷ viewer.
      for (const model of lodModelsRef.current) {
        if (!model.isDestroyed()) model.destroy()
      }
      lodModelsRef.current = []
      if (treeModelRef.current && !treeModelRef.current.isDestroyed()) {
        treeModelRef.current.destroy()
      }
      treeModelRef.current = null
      setLodModelCount(0)
      setLodModelLoading(false)
      buildingDataSourceRef.current = null
      hotspotDataSourceRef.current = null
      floorOverlayEntityRef.current = null
      viewerRef.current = null
      hotspotLoadVersionRef.current += 1
      clickHandler.destroy()
      if (!viewer.isDestroyed()) viewer.destroy()
    }
  }, [])


  useEffect(() => {
    const viewer = viewerRef.current
    const dataSource = buildingDataSourceRef.current
    if (!viewer || viewer.isDestroyed() || !dataSource) return

    const byBuildingId = new Map(
      (spatialFrame?.buildings ?? []).map((item) => [item.building_id, item]),
    )
    const launchSelectedIds = new Set(simulationSelectedBuildingIds)
    const selectedHotspot = spatialFrame?.hotspots.find(
      (item) => item.cluster_id === selectedHotspotId,
    )
    const highlightedIds = new Set(selectedHotspot?.building_ids ?? [])

    const riskFillFor = (
      item: SpatialSimulationFrame['buildings'][number] | undefined,
    ): Cesium.Color | null => {
      if (!spatialFrame || !buildingLayerVisible) return null
      const riskLevel = item ? getBuildingDisplayRisk(item) : 'unclassified'
      if (!item || riskLevel === 'unclassified') {
        return Cesium.Color.fromCssColorString('#94a3b8').withAlpha(0.55)
      }
      if (spatialMetric === 'risk_level') {
        switch (riskLevel) {
          case 'low': return Cesium.Color.fromCssColorString('#22c55e').withAlpha(0.72)
          case 'medium': return Cesium.Color.fromCssColorString('#f59e0b').withAlpha(0.78)
          case 'high': return Cesium.Color.fromCssColorString('#ef4444').withAlpha(0.82)
          default: return Cesium.Color.fromCssColorString('#94a3b8').withAlpha(0.55)
        }
      }
      // P3-02H fix: discrete buckets instead of a continuous HSL gradient —
      // Cesium 1.147 hue-shifts the continuous colors (teal → sky-blue in the
      // framebuffer), which read as "uncolored"; these palette hues survive.
      if (item.risk.infection_ratio !== null) {
        const style = ratioBucketStyle(item.risk.infection_ratio, spatialFrame.thresholds)
        return Cesium.Color.fromCssColorString(style.cssColor).withAlpha(style.alpha)
      }
      return null
    }

    for (const entity of dataSource.entities.values) {
      if (!entity || !entity.polygon) continue
      const propertyId = entity.properties?.buildingId?.getValue(Cesium.JulianDate.now())
      const buildingId = typeof propertyId === 'string' ? propertyId : entity.id
      const item = byBuildingId.get(buildingId)
      let fill = riskFillFor(item) ?? DEFAULT_BUILDING_FILL

      if (launchSelectedIds.has(buildingId)) fill = Cesium.Color.fromCssColorString('#a78bfa').withAlpha(0.82)
      if (buildingId === selectedBuildingId) fill = SELECTED_BUILDING_FILL
      entity.polygon.material = new Cesium.ColorMaterialProperty(fill)
      entity.polygon.outline = new Cesium.ConstantProperty(highlightedIds.has(buildingId) || launchSelectedIds.has(buildingId))
      entity.polygon.outlineColor = new Cesium.ConstantProperty(launchSelectedIds.has(buildingId) ? Cesium.Color.VIOLET : Cesium.Color.YELLOW)
    }

    // P3-01D: áp cùng logic màu (risk/SIR, launch-selected, đang chọn, hotspot)
    // lên LOD3 model. Model nạp xong sau effect này sẽ được tô nhờ dep
    // lodModelCount.
    for (const model of lodModelsRef.current) {
      if (!model || model.isDestroyed()) continue
      const buildingId = typeof model.id === 'string' ? model.id : null
      if (!buildingId) continue
      const item = byBuildingId.get(buildingId)
      let tint = riskFillFor(item)
      if (launchSelectedIds.has(buildingId)) tint = Cesium.Color.fromCssColorString('#a78bfa')
      if (buildingId === selectedBuildingId) tint = SELECTED_BUILDING_FILL
      applyLod3ModelStyle(model, tint, highlightedIds.has(buildingId))
    }
  }, [spatialFrame, spatialMetric, buildingLayerVisible, selectedHotspotId, selectedBuildingId, simulationSelectedBuildingIds, loadState, lodModelCount])

  // P2-09: vẽ đường nối (topology) giữa tâm footprint của từng cạnh adjacency.
  // Entity không mang buildingId nên click vào đường nối không làm đổi selection.
  useEffect(() => {
    const viewer = viewerRef.current
    const dataSource = buildingDataSourceRef.current
    if (!viewer || viewer.isDestroyed() || !dataSource) return
    const entities: Cesium.Entity[] = []

    if (simulationAdjacency && topologyLayerVisible) {
      const now = Cesium.JulianDate.now()
      const centroidById = new Map<string, Cesium.Cartesian3>()
      for (const entity of dataSource.entities.values) {
        if (!entity?.polygon) continue
        const propertyId = entity.properties?.buildingId?.getValue(now)
        const buildingId = typeof propertyId === 'string' ? propertyId : entity.id
        const positions = entity.polygon.hierarchy?.getValue(now)?.positions
        if (!positions || positions.length === 0) continue
        centroidById.set(buildingId, Cesium.BoundingSphere.fromPoints(positions).center)
      }

      const LINE_HEIGHT_M = 4
      const lift = (center: Cesium.Cartesian3): Cesium.Cartesian3 => {
        const cartographic = Cesium.Cartographic.fromCartesian(center)
        return Cesium.Cartesian3.fromRadians(
          cartographic.longitude,
          cartographic.latitude,
          LINE_HEIGHT_M,
        )
      }
      const baseColor = Cesium.Color.fromCssColorString('#f8fafc').withAlpha(0.45)
      const highlightColor = Cesium.Color.fromCssColorString('#22d3ee').withAlpha(0.95)
      const MAX_DRAWN_EDGES = 5000

      for (const edge of simulationAdjacency.edges.slice(0, MAX_DRAWN_EDGES)) {
        const a = centroidById.get(edge.building_a_id)
        const b = centroidById.get(edge.building_b_id)
        if (!a || !b) continue
        const highlighted =
          selectedBuildingId !== null &&
          (edge.building_a_id === selectedBuildingId || edge.building_b_id === selectedBuildingId)
        const line = viewer.entities.add({
          id: `topology-edge:${edge.building_a_id}:${edge.building_b_id}`,
          properties: new Cesium.PropertyBag({ topologyEdge: true, distanceM: edge.distance_m }),
          polyline: {
            positions: [lift(a), lift(b)],
            width: highlighted ? 3.5 : 1.6,
            material: highlighted ? highlightColor : baseColor,
          },
        })
        entities.push(line)
      }
      viewer.scene.requestRender()
    }

    return () => {
      if (viewer.isDestroyed()) return
      for (const entity of entities) viewer.entities.remove(entity)
      if (entities.length > 0) viewer.scene.requestRender()
    }
  }, [simulationAdjacency, topologyLayerVisible, selectedBuildingId, loadState])

  useEffect(() => {
    const viewer = viewerRef.current
    if (!viewer || viewer.isDestroyed()) return
    const version = ++hotspotLoadVersionRef.current
    const previous = hotspotDataSourceRef.current
    hotspotDataSourceRef.current = null
    if (previous) void viewer.dataSources.remove(previous, true)

    if (!spatialFrame || !hotspotLayerVisible || spatialFrame.hotspots.length === 0) return

    const featureCollection = {
      type: 'FeatureCollection' as const,
      features: spatialFrame.hotspots.map((hotspot) => ({
        type: 'Feature' as const,
        id: hotspot.cluster_id,
        geometry: hotspot.geometry,
        properties: {
          clusterId: hotspot.cluster_id,
          memberCount: hotspot.member_count,
          populationTotal: hotspot.population_total,
          infectedTotal: hotspot.infected_total,
          infectionRatio: hotspot.infection_ratio,
          riskLevel: hotspot.risk_level,
          buildingIds: hotspot.building_ids.join(','),
        },
      })),
    }

    void Cesium.GeoJsonDataSource.load(featureCollection, {
      clampToGround: true,
      stroke: Cesium.Color.WHITE,
      strokeWidth: 3,
      fill: Cesium.Color.fromCssColorString('#a855f7').withAlpha(0.28),
    }).then(async (dataSource) => {
      if (version !== hotspotLoadVersionRef.current || viewer.isDestroyed()) {
        dataSource.entities.removeAll()
        return
      }
      await viewer.dataSources.add(dataSource)
      if (version !== hotspotLoadVersionRef.current || viewer.isDestroyed()) {
        if (!viewer.isDestroyed()) void viewer.dataSources.remove(dataSource, true)
        return
      }
      hotspotDataSourceRef.current = dataSource
    }).catch((error: unknown) => {
      if (version === hotspotLoadVersionRef.current) {
        setErrorMessage(error instanceof Error ? error.message : 'Không thể hiển thị hotspot.')
      }
    })

    return () => {
      hotspotLoadVersionRef.current += 1
    }
  }, [spatialFrame, hotspotLayerVisible, loadState])

  // P3-02E: overlay floor đang chọn. Neo vào centroid footprint có sẵn (polygon
  // hoặc extrusion), không phụ thuộc LOD3; nhãn mang buildingId + floorId để
  // click trả đúng cặp đang chọn.
  useEffect(() => {
    const viewer = viewerRef.current
    if (!viewer || viewer.isDestroyed()) return
    const previous = floorOverlayEntityRef.current
    if (previous) {
      viewer.entities.remove(previous)
      floorOverlayEntityRef.current = null
    }
    if (!floorStates || !selectedFloorId) return
    const floor = floorStates.data.find((item) => item.floor_id === selectedFloorId)
    if (!floor) return
    const dataSource = buildingDataSourceRef.current
    const buildingEntity = dataSource?.entities.values.find(
      (entity) =>
        entity.properties?.buildingId?.getValue(Cesium.JulianDate.now()) === floor.building_id,
    )
    const hierarchy = buildingEntity?.polygon?.hierarchy?.getValue(Cesium.JulianDate.now())
    const positions = hierarchy?.positions
    if (!positions || positions.length === 0) return
    const center = Cesium.BoundingSphere.fromPoints(positions).center
    const cartographic = Cesium.Cartographic.fromCartesian(center)
    if (!cartographic) return

    const text = [
      `Tầng ${floor.label} (#${floor.floor_number})`,
      `N ${floor.population} · S ${floor.susceptible} · I ${floor.infected} · R ${floor.recovered}`,
      `Risk ${floor.risk_level}${floor.infection_ratio === null ? '' : ` (${(floor.infection_ratio * 100).toFixed(2)}%)`}`,
    ].join('\n')
    const overlay = viewer.entities.add({
      position: Cesium.Cartesian3.fromRadians(cartographic.longitude, cartographic.latitude, 25),
      properties: new Cesium.PropertyBag({
        buildingId: floor.building_id,
        floorId: floor.floor_id,
      }),
      label: {
        text,
        font: '12px system-ui, sans-serif',
        fillColor: Cesium.Color.WHITE,
        outlineColor: Cesium.Color.BLACK,
        outlineWidth: 3,
        style: Cesium.LabelStyle.FILL_AND_OUTLINE,
        showBackground: true,
        backgroundColor: Cesium.Color.fromCssColorString('#0f172a').withAlpha(0.9),
        backgroundPadding: new Cesium.Cartesian2(8, 6),
        verticalOrigin: Cesium.VerticalOrigin.BOTTOM,
        horizontalOrigin: Cesium.HorizontalOrigin.CENTER,
        disableDepthTestDistance: Number.POSITIVE_INFINITY,
      },
    })
    floorOverlayEntityRef.current = overlay
    viewer.scene.requestRender()
  }, [floorStates, selectedFloorId, loadState])

  // P3-02G: schematic 3D floor stack. Each band is a Cesium polygon extrusion
  // over the selected building footprint; 3 m is a display-only estimate.
  // The fill is recomputed from I_f/N_f whenever the selected time step changes.
  useEffect(() => {
    const viewer = viewerRef.current
    if (!viewer || viewer.isDestroyed()) return

    for (const entity of floorStackEntitiesRef.current) viewer.entities.remove(entity)
    floorStackEntitiesRef.current = []

    if (!floorStates || !selectedBuildingId) return
    const dataSource = buildingDataSourceRef.current
    const buildingEntity = dataSource?.entities.values.find(
      (entity) =>
        entity.properties?.buildingId?.getValue(Cesium.JulianDate.now()) === selectedBuildingId,
    )
    const hierarchy = buildingEntity?.polygon?.hierarchy?.getValue(Cesium.JulianDate.now())
    const positions = hierarchy?.positions
    if (!positions || positions.length < 3) return

    const colorForFloor = (floor: BuildingFloorStates['data'][number]): Cesium.Color => {
      switch (getFloorDemoColor(floor)) {
        case 'green': return Cesium.Color.fromCssColorString('#22c55e').withAlpha(0.78)
        case 'yellow': return Cesium.Color.fromCssColorString('#fde68a').withAlpha(0.82)
        case 'orange': return Cesium.Color.fromCssColorString('#f97316').withAlpha(0.84)
        case 'red': return Cesium.Color.fromCssColorString('#ef4444').withAlpha(0.86)
        default: return Cesium.Color.fromCssColorString('#94a3b8').withAlpha(0.72)
      }
    }

    const floorHeightMeters = 3
    const ordered = [...floorStates.data].sort(
      (left, right) => left.floor_number - right.floor_number || left.floor_id.localeCompare(right.floor_id),
    )
    for (const [stackIndex, floor] of ordered.entries()) {
      // Use ordinal stack positions rather than floor_number * 3 so mezzanine
      // levels (for example 0.5) never overlap adjacent schematic bands.
      const baseHeight = stackIndex * floorHeightMeters
      const topHeight = (stackIndex + 1) * floorHeightMeters
      const selected = floor.floor_id === selectedFloorId
      const entity = viewer.entities.add({
        id: `floor-stack:${floor.floor_id}`,
        name: `Schematic floor ${floor.label}`,
        properties: new Cesium.PropertyBag({
          buildingId: floor.building_id,
          floorId: floor.floor_id,
          simulationId: floorStates.simulation_id,
          timeStep: floorStates.time_step,
          visualEstimate: true,
        }),
        polygon: {
          hierarchy: new Cesium.PolygonHierarchy(positions),
          height: baseHeight,
          extrudedHeight: topHeight,
          material: colorForFloor(floor),
          outline: true,
          outlineColor: selected ? Cesium.Color.WHITE : Cesium.Color.fromCssColorString('#0f172a'),
          outlineWidth: selected ? 3 : 1,
          closeTop: true,
          closeBottom: true,
        },
      })
      floorStackEntitiesRef.current.push(entity)
    }
    viewer.scene.requestRender()

    return () => {
      if (viewer.isDestroyed()) return
      for (const entity of floorStackEntitiesRef.current) viewer.entities.remove(entity)
      floorStackEntitiesRef.current = []
    }
  }, [floorStates, selectedBuildingId, selectedFloorId, loadState])

  useEffect(() => {
    selectionModeRef.current = simulationSelectionMode
  }, [simulationSelectionMode])

  const clearSimulationSelection = () => {
    simulationSelectionRef.current = []
    setSimulationSelectedBuildingIds([])
  }

  const handleSelectionModeChange = (enabled: boolean) => {
    if (enabled) clearSelectionRef.current?.()
    setSimulationSelectionMode(enabled)
  }

  const closeBuildingPanel = () => clearSelectionRef.current?.()

  const handleFloorStatesChange = useCallback(
    (states: BuildingFloorStates | null) => setFloorStates(states),
    [],
  )

  const handleFloorBuildingSelect = useCallback((buildingId: string) => {
    if (selectedBuildingIdRef.current !== buildingId) {
      selectedBuildingIdRef.current = buildingId
      setSelectedBuildingId(buildingId)
      setSelectedFloorId(null)
    }
  }, [])

  const handleFloorSelect = useCallback((buildingId: string, floorId: string) => {
    if (selectedBuildingIdRef.current !== buildingId) {
      selectedBuildingIdRef.current = buildingId
      setSelectedBuildingId(buildingId)
    }
    setSelectedFloorId(floorId)
  }, [])

  return (
    <div className={`map-shell${spatialFrame ? ' has-floor-explorer' : ''}`}>
      <div
        className="cesium-map-container"
        data-testid="cesium-viewer"
        aria-label="Bản đồ 3D công trình"
      />
      <section className="map-status" aria-live="polite">
        {loadState === 'loading' && <p>Đang tải khu vực và dữ liệu công trình…</p>}
        {loadState === 'ready' && (
          <>
            <p>
              {regionCount} khu vực · {buildingCount - skippedCount} công trình hiển thị
              {lodModelCount > 0 ? ` · ${lodModelCount} model LOD3` : ''}
              {lodModelLoading ? ' · đang tải model LOD3…' : ''}
            </p>
            {lodModelError && <p className="map-status-warning">LOD3: {lodModelError}</p>}
            <label className="map-layer-toggle">
              <input
                type="checkbox"
                checked={treeLayerVisible}
                onChange={(event) => {
                  const next = event.target.checked
                  treeLayerVisibleRef.current = next
                  setTreeLayerVisible(next)
                  const model = treeModelRef.current
                  if (model && !model.isDestroyed()) model.show = next
                }}
              />
              {' '}Cây xanh 3D ({TREE_LAYER_COUNTS.total})
            </label>
            {treeLayerError && <p className="map-status-warning">Cây xanh 3D: {treeLayerError}</p>}
            {basemapWarning && <p className="map-status-warning">{basemapWarning}</p>}
            {skippedCount > 0 && (
              <p className="map-status-warning">
                Bỏ qua {skippedCount} công trình có geometry không hợp lệ.
              </p>
            )}
          </>
        )}
        {loadState === 'empty' && (
          <p>
            Không có công trình hợp lệ để hiển thị
            {buildingCount > 0 ? ` (đã bỏ qua ${skippedCount} geometry lỗi)` : ''}.
          </p>
        )}
        {loadState === 'error' && (
          <p className="map-status-error">
            Không thể tải dữ liệu GIS: {errorMessage}
            <br />
            Kiểm tra Backend và VITE_API_BASE_URL.
          </p>
        )}
      </section>
      <SpatialSimulationControls
        selectedBuildingIds={simulationSelectedBuildingIds}
        selectionMode={simulationSelectionMode}
        onSelectionModeChange={handleSelectionModeChange}
        onClearSelection={clearSimulationSelection}
        onFrameChange={(frame) => { setSpatialFrame(frame); setSelectedHotspotId(null) }}
        onMetricChange={setSpatialMetric}
        onAdjacencyChange={setSimulationAdjacency}
        onLayerVisibilityChange={(buildings, hotspots, topology) => {
          setBuildingLayerVisible(buildings)
          setHotspotLayerVisible(hotspots)
          setTopologyLayerVisible(topology)
        }}
      />
      {selectedHotspotId && spatialFrame && (() => {
        const hotspot = spatialFrame.hotspots.find((item) => item.cluster_id === selectedHotspotId)
        return hotspot ? (
          <aside className="spatial-hotspot-detail" aria-label="Thông tin hotspot">
            <button type="button" onClick={() => setSelectedHotspotId(null)} aria-label="Đóng hotspot">×</button>
            <h3>Hotspot · {hotspot.risk_level.toUpperCase()}</h3>
            <dl>
              <div><dt>Cluster ID</dt><dd>{hotspot.cluster_id}</dd></div>
              <div><dt>Buildings</dt><dd>{hotspot.member_count}</dd></div>
              <div><dt>Population</dt><dd>{hotspot.population_total}</dd></div>
              <div><dt>Infected</dt><dd>{hotspot.infected_total}</dd></div>
              <div><dt>Infection ratio</dt><dd>{(hotspot.infection_ratio * 100).toFixed(2)}%</dd></div>
              <div><dt>Members</dt><dd>{hotspot.building_ids.join(', ')}</dd></div>
            </dl>
          </aside>
        ) : null
      })()}
      {spatialFrame && (
        <FloorExplorerPanel
          simulation={{
            simulationId: spatialFrame.summary.simulation_id,
            timeStep: spatialFrame.time_step,
            time: spatialFrame.time,
            simulationMode: spatialFrame.summary.simulation_mode,
          }}
          selectedBuildingId={selectedBuildingId}
          selectedFloorId={selectedFloorId}
          onSelectBuilding={handleFloorBuildingSelect}
          onSelectFloor={handleFloorSelect}
          onFloorStatesChange={handleFloorStatesChange}
        />
      )}
      {selectedBuildingId && (
        <BuildingInfoPanel
          building={buildingDetail}
          loading={detailLoading}
          error={detailError}
          selectedBuildingId={selectedBuildingId}
          onClose={closeBuildingPanel}
          spatialData={spatialFrame?.buildings.find((item) => item.building_id === selectedBuildingId) ?? null}
          simulationTime={spatialFrame ? { simulationId: spatialFrame.summary.simulation_id, timeStep: spatialFrame.time_step, time: spatialFrame.time } : null}
        />
      )}
    </div>
  )
}
