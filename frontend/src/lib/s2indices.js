// The twelve Sentinel-2 vegetation indices: shared by lib/sentinel2.js (a view read in the browser) and the time series
// of components/IndexSeries.jsx (scripts/s2_index_series.py computes the same formulas on Earth Engine).
// key, short name, what it shows, Sentinel-2 bands, the range the map colours span, and the colour ramp
export const INDICES = [
  { key: 'ndvi',  name: 'NDVI',  purpose: 'General vegetation health (greenness)',         bands: 'NIR (B8), red (B4)',                range: [0, 1],      ramp: 'veg' },
  { key: 'evi',   name: 'EVI',   purpose: 'Greenness of dense vegetation',                 bands: 'NIR, red, blue (B2)',               range: [0, 1],      ramp: 'veg' },
  { key: 'savi',  name: 'SAVI',  purpose: 'Greenness where soil shows through',            bands: 'NIR, red',                          range: [0, 1],      ramp: 'veg' },
  { key: 'msavi', name: 'MSAVI', purpose: 'Greenness of sparse or young crops',            bands: 'NIR, red',                          range: [0, 1],      ramp: 'veg' },
  { key: 'gndvi', name: 'GNDVI', purpose: 'Chlorophyll (leaf colour)',                     bands: 'NIR, green (B3)',                   range: [0, 1],      ramp: 'veg' },
  { key: 'ndre',  name: 'NDRE',  purpose: 'Chlorophyll and crop stress',                   bands: 'NIR, red edge (B5)',                range: [0, 0.6],    ramp: 'veg' },
  { key: 'arvi',  name: 'ARVI',  purpose: 'Greenness, less affected by haze',              bands: 'NIR, red, blue',                    range: [0, 1],      ramp: 'veg' },
  { key: 'vari',  name: 'VARI',  purpose: 'Greenness from visible colours only',           bands: 'green, red, blue',                  range: [-0.2, 0.4], ramp: 'veg' },
  { key: 'ndmi',  name: 'NDWI',  purpose: 'Water in the leaves (also called NDMI)',        bands: 'NIR, SWIR (B11)',                   range: [-0.4, 0.6], ramp: 'water' },
  { key: 'nbr',   name: 'NBR',   purpose: 'Burned areas (low after a fire)',               bands: 'NIR, SWIR2 (B12)',                  range: [-0.3, 0.8], ramp: 'veg' },
  { key: 'nirv',  name: 'NIRv',  purpose: 'Vegetation productivity',                       bands: 'NIR, NDVI',                         range: [0, 0.4],    ramp: 'veg' },
  { key: 'mtvi2', name: 'MTVI2', purpose: 'Canopy cover and leaf area (LAI)',              bands: 'NIR, red, green',                   range: [0, 1],      ramp: 'veg' },
]
