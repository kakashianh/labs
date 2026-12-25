# 3D tree layer data — Ingolstadt AOI

**Nguồn:** OpenStreetMap contributors, license **ODbL 1.0** — API map call
`https://api.openstreetmap.org/api/0.6/map?bbox=11.421,48.758,11.426,48.764`
(tải ngày 2026-12-25, cùng bbox AOI của P3-01).

## `ingolstadt-trees.json`

| Thành phần | Số lượng | Nguồn / tính chất |
| --- | --- | --- |
| `trees` | 36 | **Thật** — node OSM `natural=tree` trong AOI (không có tag `height` nên chiều cao lấy deterministic 5.5–9 m) |
| `grass_polygons` | 13 | Way OSM `landuse=grass` / `leisure=park` — chỉ dùng làm vùng rải cây bổ sung |

## Synthetic fillers (được đánh dấu rõ, KHÔNG phải dữ liệu OSM)

`scripts/generate-trees-glb.mjs` rải thêm **205 cây low-poly tổng hợp** (tổng 241 cây) bên trong các polygon
grass/park, PRNG seed cố định `20261225`, khoảng cách tối thiểu 5.5 m, không đè lên cây OSM.
Đây là trang trí demo — không dùng cho phân tích.

## Sinh lại model

```bash
node scripts/generate-trees-glb.mjs
# → frontend/public/models/trees-ingolstadt.glb  (241 cây, 8 676 tam giác, ~343 KB)
```

Anchor/modelMatrix: `frontend/src/services/tree-layer.ts` (`TREE_LAYER_ANCHOR`, phải khớp `ANCHOR`
trong script). Đổi dữ liệu JSON hoặc anchor thì chạy lại script và cập nhật constants.
