import { useEffect, useRef, useState } from "react";
import maplibregl from "maplibre-gl";

// Centre of the State of São Paulo.
const START = { center: [-48.6, -22.3], zoom: 6 };
// Points of interest are loaded by bounding box, only when zoomed in enough.
const POINT_MIN_ZOOM = 11;
// Outline width per polygon layer: larger regions get thicker lines so they stay readable on top.
const LINE_WIDTH = { drs: 2.6, rras: 2, regioes_saude: 1.2, municipios: 0.5 };

async function getJson(url) {
  const res = await fetch(url);
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || `${res.status} ${res.statusText}`);
  }
  return res.json();
}

function bboxParam(map) {
  const b = map.getBounds();
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  return [
    clamp(b.getWest(), -180, 180),
    clamp(b.getSouth(), -90, 90),
    clamp(b.getEast(), -180, 180),
    clamp(b.getNorth(), -90, 90),
  ]
    .map((v) => v.toFixed(5))
    .join(",");
}

function addLayerToMap(map, layer, data) {
  const id = `obm-${layer.id}`;
  const src = map.getSource(id);
  if (src) {
    src.setData(data);
    return;
  }
  map.addSource(id, { type: "geojson", data });
  if (layer.kind === "polygon") {
    map.addLayer({
      id: `${id}-fill`,
      type: "fill",
      source: id,
      paint: { "fill-color": layer.color, "fill-opacity": 0.12 },
    });
    map.addLayer({
      id: `${id}-line`,
      type: "line",
      source: id,
      paint: { "line-color": layer.color, "line-width": LINE_WIDTH[layer.id] ?? 1.2 },
    });
  } else {
    map.addLayer({
      id: `${id}-circle`,
      type: "circle",
      source: id,
      paint: {
        "circle-radius": 5,
        "circle-color": layer.color,
        "circle-stroke-color": "#ffffff",
        "circle-stroke-width": 1,
      },
    });
  }
}

function setVisible(map, layer, visible) {
  const id = `obm-${layer.id}`;
  for (const suffix of ["-fill", "-line", "-circle"]) {
    if (map.getLayer(id + suffix)) {
      map.setLayoutProperty(id + suffix, "visibility", visible ? "visible" : "none");
    }
  }
}

function popupHtml(layer, props) {
  const esc = (v) =>
    String(v ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const rows = Object.entries(props)
    .filter(([, v]) => v !== null && v !== "")
    .map(([k, v]) => `<tr><th>${esc(k)}</th><td>${esc(v)}</td></tr>`)
    .join("");
  return `<strong>${esc(layer.title)}</strong><table>${rows}</table>`;
}

export default function App() {
  const mapDiv = useRef(null);
  const mapRef = useRef(null);
  const [config, setConfig] = useState(null);
  const [layers, setLayers] = useState([]);
  const [on, setOn] = useState({ regioes_saude: true });
  const [status, setStatus] = useState({});
  const [zoom, setZoom] = useState(START.zoom);
  const [error, setError] = useState(null);
  const [ready, setReady] = useState(false);

  useEffect(() => {
    Promise.all([getJson("/api/config"), getJson("/api/layers")])
      .then(([cfg, lys]) => {
        setConfig(cfg);
        setLayers(lys);
      })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    if (!config || mapRef.current) return;
    const map = new maplibregl.Map({
      container: mapDiv.current,
      ...START,
      style: {
        version: 8,
        sources: {
          base: {
            type: "raster",
            tiles: [config.basemap_url],
            tileSize: 256,
            attribution: config.basemap_attribution,
            maxzoom: 19,
          },
        },
        layers: [{ id: "base", type: "raster", source: "base" }],
      },
    });
    map.addControl(new maplibregl.NavigationControl(), "top-right");
    map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
    map.on("zoomend", () => setZoom(map.getZoom()));
    map.on("load", () => {
      mapRef.current = map;
      setZoom(map.getZoom());
      setReady(true);
    });
    return () => map.remove();
  }, [config]);

  // Load (or reload by bbox) every active layer.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || layers.length === 0) return;

    const load = (layer) => {
      const isPoint = layer.by_bbox;
      if (isPoint && map.getZoom() < POINT_MIN_ZOOM) {
        setStatus((s) => ({ ...s, [layer.id]: "aproxime o mapa para ver" }));
        setVisible(map, layer, false);
        return;
      }
      const url =
        `/api/layers/${layer.id}/features` + (isPoint ? `?bbox=${bboxParam(map)}` : "");
      setStatus((s) => ({ ...s, [layer.id]: "carregando…" }));
      getJson(url)
        .then((data) => {
          addLayerToMap(map, layer, data);
          setVisible(map, layer, true);
          const n = data.features.length;
          setStatus((s) => ({ ...s, [layer.id]: `${n.toLocaleString("pt-BR")} feições` }));
        })
        .catch((e) => setStatus((s) => ({ ...s, [layer.id]: `erro: ${e.message}` })));
    };

    for (const layer of layers) {
      if (on[layer.id]) load(layer);
      else setVisible(map, layer, false);
    }

    const onMove = () => layers.filter((l) => l.by_bbox && on[l.id]).forEach(load);
    map.on("moveend", onMove);
    return () => map.off("moveend", onMove);
  }, [layers, on, zoom >= POINT_MIN_ZOOM, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  // Popups.
  useEffect(() => {
    const map = mapRef.current;
    if (!map || layers.length === 0) return;
    const onClick = (e) => {
      const ids = layers.flatMap((l) =>
        ["-circle", "-fill"].map((s) => `obm-${l.id}${s}`).filter((id) => map.getLayer(id)),
      );
      if (ids.length === 0) return;
      const hit = map.queryRenderedFeatures(e.point, { layers: ids })[0];
      if (!hit) return;
      const layer = layers.find((l) => hit.layer.id.startsWith(`obm-${l.id}-`));
      new maplibregl.Popup({ maxWidth: "320px" })
        .setLngLat(e.lngLat)
        .setHTML(popupHtml(layer, hit.properties))
        .addTo(map);
    };
    map.on("click", onClick);
    return () => map.off("click", onClick);
  }, [layers, ready]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div className="app">
      <aside className="panel">
        <header>
          <h1>OPEN BRICKS MAP</h1>
          <p className="muted">
            {config?.user ? `Conectado como ${config.user}` : "Visualizador de camadas"}
            {config?.mode === "local" ? " · modo local" : ""}
          </p>
        </header>
        {error && <p className="error">Não foi possível carregar: {error}</p>}
        <h2>Camadas</h2>
        <ul className="layers">
          {layers.map((layer) => (
            <li key={layer.id}>
              <label>
                <input
                  type="checkbox"
                  checked={!!on[layer.id]}
                  onChange={(e) => setOn((s) => ({ ...s, [layer.id]: e.target.checked }))}
                />
                <span className="swatch" style={{ background: layer.color }} />
                {layer.title}
              </label>
              {on[layer.id] && status[layer.id] && (
                <div className="muted small">{status[layer.id]}</div>
              )}
            </li>
          ))}
        </ul>
        <footer className="muted small">
          Dados: SES-SP e © colaboradores do OpenStreetMap (ODbL). Código Apache 2.0.
        </footer>
      </aside>
      <div ref={mapDiv} className="map" />
    </div>
  );
}
