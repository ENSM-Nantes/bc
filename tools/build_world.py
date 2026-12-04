#!/usr/bin/env python3
import argparse
import concurrent.futures
import http.client
import json
import math
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib

import numpy as np
from osgeo import gdal, ogr, osr
from PIL import Image, ImageDraw
from scipy import ndimage

gdal.UseExceptions()

WMS = "https://data.geopf.fr/wms-r/wms"
WFS = "https://data.geopf.fr/wfs/ows"
WCS_BATHY = "https://ows.emodnet-bathymetry.eu/wcs"
LAYER_DEM = "ELEVATION.ELEVATIONGRIDCOVERAGE.HIGHRES"
LAYER_ORTHO = "ORTHOIMAGERY.ORTHOPHOTOS"
LAYER_HYDRO = "BDTOPO_V3:surface_hydrographique"
NAVIGABLE = ("Ecoulement naturel", "Retenue-bassin portuaire")
USER_AGENT = "bc-world-builder"
OVERPASS = ("https://overpass-api.de/api/interpreter",
            "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter")
BUILDING_KEYS = ("building", "building:part")
ORIGIN_RE = re.compile(r"Coordinate origin \(0,0,0\): lat ([-\d.]+), lon ([-\d.]+)")
LAYER_BUILDINGS = "BDTOPO_V3:batiment"
LAYER_VEGETATION = "BDTOPO_V3:zone_de_vegetation"
PALETTE = ("#ebe7df", "#dedcd6", "#e8e0cf")
WALL_MATERIAL = {"1": "stone", "2": "stone", "3": "concrete", "4": "brick", "5": "plaster", "6": "wood"}
ROOF_MATERIAL = {"1": "roof_tiles", "2": "slate", "3": "metal", "4": "concrete"}
BUILDING_TYPE = {"Commercial et services": "commercial", "Industriel": "industrial", "Agricole": "farm_auxiliary",
                 "Annexe": "shed", "Religieux": "religious", "Sportif": "sports_hall"}
WITH_LEVELS = ("Résidentiel", "Commercial et services", "Indifférencié")
SHADE = (0.68, 0.82, 1.0, 0.9)
TERRACOTTA = "#b5653f"
TEXTURE_GAIN = {"RoofingTiles003": (2.0, 2.05, 2.2)}
TIDE_DAMP = 0.8
LANDMARKS = {"BATIMENT0000000307246144": "triple_gable", "BATIMENT0000000307244482": "streamline",
             "BATIMENT0000000307243971": "slab_tower", "BATIMENT0000000307243972": "slab_tower",
             "BATIMENT0000000307243973": "slab_tower"}
WHITE_TOWERS = {"BATIMENT0000000307243973"}
TREE_VARIANTS = (((92, 112, 58), "round"), ((74, 98, 52), "round"), ((108, 120, 70), "round"),
                 ((58, 80, 52), "conifer"))
CONIFER = 3
SEABED_SHALLOW = np.array([176.0, 160.0, 118.0])
SEABED_DEEP = np.array([38.0, 62.0, 72.0])


class Grid:
    def __init__(self, lon0, lat0, lon1, lat1, size):
        self.lon0, self.lat0, self.lon1, self.lat1, self.size = lon0, lat0, lon1, lat1, size
        self.dx = (lon1 - lon0) / (size - 1)
        self.dy = (lat1 - lat0) / (size - 1)

    def bounds(self):
        return (self.lon0 - self.dx / 2, self.lat0 - self.dy / 2,
                self.lon1 + self.dx / 2, self.lat1 + self.dy / 2)

    def geotransform(self):
        w, s, e, n = self.bounds()
        return (w, self.dx, 0.0, n, 0.0, -self.dy)


def fetch(url, path):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    print("  download", os.path.basename(path))
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=600) as r, open(path + ".part", "wb") as f:
                shutil.copyfileobj(r, f)
            os.replace(path + ".part", path)
            return path
        except (urllib.error.URLError, http.client.HTTPException, OSError):
            if attempt == 3:
                raise
            time.sleep(10 * (attempt + 1))


def wms_url(layer, s, w, n, e, width, height, fmt):
    return WMS + "?" + urllib.parse.urlencode({
        "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap",
        "LAYERS": layer, "STYLES": "", "CRS": "EPSG:4326",
        "BBOX": f"{s},{w},{n},{e}", "WIDTH": width, "HEIGHT": height, "FORMAT": fmt,
    })


def land_elevation(grid, cache, tag, surface_max):
    w, s, e, n = grid.bounds()
    path = fetch(wms_url(LAYER_DEM, s, w, n, e, grid.size, grid.size, "image/geotiff"),
                 os.path.join(cache, f"{tag}_dem.tif"))
    a = gdal.Open(path).ReadAsArray().astype(np.float64)
    valid = (a > -50) & (a < 5000)
    cells = max(1, int(round(20.0 / (grid.dy * 111320.0))))
    flat = local_std(np.where(valid, a, 0.0), cells) < 0.05
    candidate = flat & valid & (a < surface_max)
    labels, _ = ndimage.label(candidate)
    seed = ndimage.binary_dilation(~valid | (a < 0.0)) & candidate
    touching = np.unique(labels[seed])
    fill = np.isin(labels, touching[touching > 0])
    valid &= ~(fill | ((box_mean(fill.astype(np.float64), cells) > 0) & (a < 1.0)))
    return a, valid


def box_mean(a, r):
    p = np.pad(a, r, mode="edge")
    c = np.cumsum(np.cumsum(p, 0), 1)
    c = np.pad(c, ((1, 0), (1, 0)))
    k = 2 * r + 1
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def local_std(a, r):
    return np.sqrt(np.maximum(box_mean(a * a, r) - box_mean(a, r) ** 2, 0.0))


def bathymetry(grid, cache, tag):
    w, s, e, n = grid.bounds()
    m = 0.02
    url = WCS_BATHY + "?" + urllib.parse.urlencode([
        ("SERVICE", "WCS"), ("VERSION", "2.0.1"), ("REQUEST", "GetCoverage"),
        ("COVERAGEID", "emodnet__mean"),
        ("SUBSET", f"Lat({s - m},{n + m})"), ("SUBSET", f"Long({w - m},{e + m})"),
        ("FORMAT", "image/tiff"),
    ])
    path = fetch(url, os.path.join(cache, f"{tag}_bathy.tif"))
    ds = gdal.Warp("", path, format="MEM", dstSRS="EPSG:4326", outputBounds=grid.bounds(),
                   width=grid.size, height=grid.size, resampleAlg="bilinear",
                   srcNodata=0, dstNodata=float("nan"))
    band = ds.GetRasterBand(1)
    a = band.ReadAsArray()
    mask_ds = gdal.GetDriverByName("MEM").Create("", grid.size, grid.size, 1, gdal.GDT_Byte)
    mask_ds.GetRasterBand(1).WriteArray(np.isfinite(a).astype(np.uint8))
    band.WriteArray(np.where(np.isfinite(a), a, 0.0))
    gdal.FillNodata(band, mask_ds.GetRasterBand(1), maxSearchDist=grid.size, smoothingIterations=2)
    a = band.ReadAsArray().astype(np.float64)
    return np.where(np.isfinite(a), a, np.nan)


def water_polygons(grid, cache, tag, min_area):
    w, s, e, n = grid.bounds()
    features, start, page = [], 0, 1000
    while True:
        url = WFS + "?" + urllib.parse.urlencode({
            "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature",
            "TYPENAMES": LAYER_HYDRO, "SRSNAME": "EPSG:4326",
            "BBOX": f"{s},{w},{n},{e},urn:ogc:def:crs:EPSG::4326",
            "OUTPUTFORMAT": "application/json", "COUNT": page, "STARTINDEX": start,
        })
        with open(fetch(url, os.path.join(cache, f"{tag}_hydro_{start}.json"))) as f:
            batch = json.load(f)["features"]
        features += batch
        if len(batch) < page:
            break
        start += page
    m_per_deg2 = 111320.0 * 111320.0 * np.cos(np.radians((s + n) / 2))
    keep = []
    for feat in features:
        if feat["properties"].get("nature") not in NAVIGABLE:
            continue
        g = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))
        if g.GetArea() * m_per_deg2 >= min_area:
            keep.append((g, feat["properties"].get("nature") == "Retenue-bassin portuaire"))
    return keep


def rasterize(grid, geoms, all_touched=False):
    ds = gdal.GetDriverByName("MEM").Create("", grid.size, grid.size, 1, gdal.GDT_Byte)
    ds.SetGeoTransform(grid.geotransform())
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    ds.SetProjection(srs.ExportToWkt())
    src = ogr.GetDriverByName("Memory").CreateDataSource("")
    layer = src.CreateLayer("water", srs, ogr.wkbMultiPolygon)
    for g in geoms:
        f = ogr.Feature(layer.GetLayerDefn())
        f.SetGeometry(g)
        layer.CreateFeature(f)
    gdal.RasterizeLayer(ds, [1], layer, burn_values=[1], options=["ALL_TOUCHED=TRUE"] if all_touched else [])
    return ds.ReadAsArray().astype(bool)


def distance_m(grid, mask):
    drv = gdal.GetDriverByName("MEM")
    src = drv.Create("", grid.size, grid.size, 1, gdal.GDT_Byte)
    src.SetGeoTransform(grid.geotransform())
    src.GetRasterBand(1).WriteArray(mask.astype(np.uint8))
    dst = drv.Create("", grid.size, grid.size, 1, gdal.GDT_Float32)
    dst.SetGeoTransform(grid.geotransform())
    gdal.ComputeProximity(src.GetRasterBand(1), dst.GetRasterBand(1), ["VALUES=1", "DISTUNITS=PIXEL"])
    cell = (grid.dx * 111320.0 * math.cos(math.radians(grid.lat0)) + grid.dy * 111320.0) / 2.0
    return dst.ReadAsArray() * cell


def apply_port(grid, h, port, args):
    lines = []
    rings = []
    for quay in port["quays"]:
        g = ogr.Geometry(ogr.wkbLineString)
        for lon, lat, _ in quay["coords"]:
            g.AddPoint_2D(lon, lat)
        lines.append(g)
        if quay["closed"]:
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for lon, lat, _ in quay["coords"]:
                ring.AddPoint_2D(lon, lat)
            poly = ogr.Geometry(ogr.wkbPolygon)
            poly.AddGeometry(ring)
            rings.append(poly)
    near = distance_m(grid, rasterize(grid, lines, all_touched=True)) < args.wall_band
    solid = rasterize(grid, rings) if rings else np.zeros_like(near)
    locks = rasterize(grid, [ogr.CreateGeometryFromJson(json.dumps(g)) for g in port["locks"]])
    h[near | solid | locks] = -args.fill_depth


def ear_clip(pts):
    pts = [p for k, p in enumerate(pts) if math.hypot(p[0] - pts[k - 1][0], p[1] - pts[k - 1][1]) > 1e-6]
    if len(pts) < 3:
        return []
    area = sum(pts[k - 1][0] * pts[k][1] - pts[k][0] * pts[k - 1][1] for k in range(len(pts)))
    if area < 0:
        pts = pts[::-1]

    def cross(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    idx = list(range(len(pts)))
    tris = []
    while len(idx) > 3:
        for i in range(len(idx)):
            a, b, c = pts[idx[i - 1]], pts[idx[i]], pts[idx[(i + 1) % len(idx)]]
            if cross(a, b, c) <= 1e-9:
                continue
            if any(cross(a, b, pts[j]) >= 0 and cross(b, c, pts[j]) >= 0 and cross(c, a, pts[j]) >= 0
                   for j in idx if pts[j] not in (a, b, c)):
                continue
            tris.append((a, b, c))
            idx.pop(i)
            break
        else:
            break
    if len(idx) == 3:
        tris.append(tuple(pts[j] for j in idx))
    return tris


def polygons_of(geom):
    if geom is None or geom.IsEmpty():
        return []
    name = geom.GetGeometryName()
    if name == "POLYGON":
        return [geom]
    if name in ("MULTIPOLYGON", "GEOMETRYCOLLECTION"):
        out = []
        for k in range(geom.GetGeometryCount()):
            out += polygons_of(geom.GetGeometryRef(k))
        return out
    return []


def port_window_town(grid, town):
    r0 = max(0, int((grid.lat1 - town.lat1) / grid.dy))
    r1 = min(grid.size, int(math.ceil((grid.lat1 - town.lat0) / grid.dy)) + 1)
    c0 = max(0, int((town.lon0 - grid.lon0) / grid.dx))
    c1 = min(grid.size, int(math.ceil((town.lon1 - grid.lon0) / grid.dx)) + 1)
    return r0, r1, c0, c1


class TownGround:
    def __init__(self, port, args, step=1.0, blend=25.0):
        self.lon0, self.lat0, self.lon1, self.lat1 = args.town_bbox or args.port_bbox
        self.m_lat = 111320.0
        self.m_lon = 111320.0 * math.cos(math.radians((self.lat0 + self.lat1) / 2.0))
        self.width = (self.lon1 - self.lon0) * self.m_lon
        self.height = (self.lat1 - self.lat0) * self.m_lat
        self.blend = blend
        tide = (args.tide_line or 2.0) + 0.2
        nx, ny = int(self.width / step) + 1, int(self.height / step) + 1
        tag = f"town_{self.lon0}_{self.lat0}_{self.lon1}_{self.lat1}"
        path = fetch(wms_url(LAYER_DEM, self.lat0, self.lon0, self.lat1, self.lon1, nx, ny, "image/geotiff"),
                     os.path.join(args.cache, f"{tag}_dem.tif"))
        dem = gdal.Open(path).ReadAsArray().astype(np.float64)
        dem[(dem < -50) | (dem > 5000)] = 0.0
        self.dem = dem
        self.smooth = ndimage.gaussian_filter(dem, 3.0 / step)
        aoi = self.rect(0.0, 0.0, self.width, self.height)

        water = [self.to_m(g) for g, _ in water_polygons(Grid(*args.detail, args.detail_size), args.cache, "detail",
                                                          args.min_water_area)]
        water += [self.to_m(ogr.CreateGeometryFromJson(json.dumps(g))) for g in port["locks"]]
        water = self.union(water).Intersection(aoi.Buffer(50.0))

        drv = gdal.GetDriverByName("MEM")
        ds = drv.Create("", dem.shape[1], dem.shape[0], 1, gdal.GDT_Byte)
        ds.SetGeoTransform((0.0, self.width / dem.shape[1], 0.0, self.height, 0.0, -self.height / dem.shape[0]))
        mask = ndimage.binary_opening(dem > tide + 1.2, iterations=2)
        ds.GetRasterBand(1).WriteArray(mask.astype(np.uint8))
        src = ogr.GetDriverByName("Memory").CreateDataSource("")
        layer = src.CreateLayer("land", None, ogr.wkbPolygon)
        layer.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
        gdal.Polygonize(ds.GetRasterBand(1), ds.GetRasterBand(1), layer, 0)
        high_ground = self.union([f.GetGeometryRef().Clone() for f in layer if f.GetField("v") == 1]).Simplify(0.7)

        highs, lows, solids = [], [], []
        qx, qy, qz = [], [], []
        for quay in port["quays"]:
            pts = [self.xy(lon, lat) + (z,) for lon, lat, z in quay["coords"]]
            for x, y, z in pts:
                qx.append(x)
                qy.append(y)
                qz.append(z)
            if quay["closed"]:
                ring = ogr.Geometry(ogr.wkbLinearRing)
                for x, y, _ in pts:
                    ring.AddPoint_2D(x, y)
                ring.CloseRings()
                poly = ogr.Geometry(ogr.wkbPolygon)
                poly.AddGeometry(ring)
                solids.append(poly)
            for (ax, ay, _), (bx, by, _) in zip(pts[:-1], pts[1:]):
                length = math.hypot(bx - ax, by - ay)
                if length < 0.5:
                    continue
                nx_, ny_ = -(by - ay) / length, (bx - ax) / length
                mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
                low = []
                for sgn in (1.0, -1.0):
                    px, py = mx + sgn * 6.0 * nx_, my + sgn * 6.0 * ny_
                    wet = water.Contains(ogr.CreateGeometryFromWkt(f"POINT({px} {py})"))
                    low.append((wet, self.sample(self.dem, px, py)))
                if low[0][0] != low[1][0]:
                    sgn = 1.0 if low[0][0] else -1.0
                elif abs(low[0][1] - low[1][1]) > 1.0:
                    sgn = 1.0 if low[0][1] < low[1][1] else -1.0
                else:
                    continue
                high_side = low[1] if sgn > 0 else low[0]
                if high_side[0] or high_side[1] < tide + 1.2:
                    continue
                for strip, k in ((lows, sgn), (highs, -sgn)):
                    ox, oy = k * 8.0 * nx_, k * 8.0 * ny_
                    strip.append(self.poly([(ax, ay), (bx, by), (bx + ox, by + oy), (ax + ox, ay + oy)]))
        self.qx, self.qy, self.qz = np.array(qx), np.array(qy), np.array(qz)
        land = high_ground.Union(self.union(highs))
        for cut in (self.union(lows), water, self.union(solids)):
            if not cut.IsEmpty():
                land = land.Difference(cut)
        self.land = land.Intersection(aoi).Buffer(0)
        self.water = water
        print(f"[town] quay surface {self.land.GetArea():.0f} m2, {len(highs)} quay segments with a land side")

    def xy(self, lon, lat):
        return ((lon - self.lon0) * self.m_lon, (lat - self.lat0) * self.m_lat)

    def ll(self, x, y):
        return (self.lon0 + x / self.m_lon, self.lat0 + y / self.m_lat)

    def rect(self, x0, y0, x1, y1):
        return self.poly([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])

    @staticmethod
    def poly(pts):
        ring = ogr.Geometry(ogr.wkbLinearRing)
        for x, y in list(pts) + [pts[0]]:
            ring.AddPoint_2D(float(x), float(y))
        g = ogr.Geometry(ogr.wkbPolygon)
        g.AddGeometry(ring)
        return g

    @staticmethod
    def union(geoms):
        multi = ogr.Geometry(ogr.wkbMultiPolygon)
        for g in geoms:
            for p in polygons_of(g.Buffer(0)):
                multi.AddGeometry(p)
        return multi.UnionCascaded() if multi.GetGeometryCount() else multi

    def transform(self, geom, fn):
        j = json.loads(geom.ExportToJson())

        def tr(c):
            if isinstance(c[0], (int, float)):
                return list(fn(c[0], c[1]))
            return [tr(x) for x in c]

        j["coordinates"] = tr(j["coordinates"])
        return ogr.CreateGeometryFromJson(json.dumps(j))

    def to_m(self, geom):
        return self.transform(geom, self.xy)

    def to_ll(self, geom):
        return self.transform(geom, self.ll)

    def sample(self, a, x, y):
        col = np.asarray(x, dtype=float) / self.width * a.shape[1] - 0.5
        row = (self.height - np.asarray(y, dtype=float)) / self.height * a.shape[0] - 0.5
        return ndimage.map_coordinates(a, [np.atleast_1d(row), np.atleast_1d(col)], order=1, mode="nearest") \
            if np.ndim(x) else float(ndimage.map_coordinates(a, [[row], [col]], order=1, mode="nearest")[0])

    def quay_level(self, x, y):
        x, y = np.atleast_1d(x), np.atleast_1d(y)
        d2 = (x[:, None] - self.qx[None, :]) ** 2 + (y[:, None] - self.qy[None, :]) ** 2
        w = 1.0 / (d2 + 25.0) ** 2
        return (w * self.qz[None, :]).sum(axis=1) / w.sum(axis=1)

    def surface(self, x, y):
        x, y = np.atleast_1d(np.asarray(x, dtype=float)), np.atleast_1d(np.asarray(y, dtype=float))
        edge = np.minimum(np.minimum(x, self.width - x), np.minimum(y, self.height - y))
        w = np.clip(edge / self.blend, 0.0, 1.0)
        top = self.quay_level(x, y)
        return w * top + (1.0 - w) * self.sample(self.smooth, x, y)

    def lower(self, grid, h, args):
        cover = rasterize(grid, [self.to_ll(self.land.Buffer(3.0))], all_touched=True)
        lon0, lat0, lon1, lat1 = args.detail
        aoi = self.to_ll(self.rect(0.0, 0.0, self.width, self.height))
        features = bdtopo_features(lon0, lat0, lon1, lat1, args.cache, f"bdtopo_buildings_{lon0}_{lat0}_{lon1}_{lat1}")
        kiosks = {f["properties"]["cleabs"] for f in kiosk_features(features, self)}
        feet = [ogr.CreateGeometryFromJson(json.dumps(f["geometry"])) for f in features
                if f["properties"].get("cleabs") not in kiosks]
        feet = [g.Buffer(2.0 / self.m_lat) for g in feet if g.Intersects(aoi)]
        wet = rasterize(grid, [self.to_ll(self.water)], all_touched=True)
        dry = distance_m(grid, wet) >= 6.0
        under_buildings = rasterize(grid, feet, all_touched=True) & cover & dry if feet else np.zeros_like(cover)
        rows, cols = np.nonzero(under_buildings)
        if len(rows):
            x = (grid.lon0 + cols * grid.dx - self.lon0) * self.m_lon
            y = (grid.lat1 - rows * grid.dy - self.lat0) * self.m_lat
            h[rows, cols] = np.maximum(h[rows, cols], self.surface(x, y) - 0.4)
        tide = (args.tide_line or 2.0) + 0.2
        r0, r1, c0, c1 = port_window_town(grid, self)
        beach = np.zeros_like(cover)
        beach[r0:r1, c0:c1] = True
        beach &= ~cover & (h > 0) & (h < tide + 1.2)
        rows, cols = np.nonzero(beach)
        if len(rows):
            x = (grid.lon0 + cols * grid.dx - self.lon0) * self.m_lon
            y = (grid.lat1 - rows * grid.dy - self.lat0) * self.m_lat
            edge = np.minimum(np.minimum(x, self.width - x), np.minimum(y, self.height - y))
            w = np.clip(edge / self.blend, 0.0, 1.0)
            h[rows, cols] = h[rows, cols] * (1.0 - w) - 1.5 * w
        print(f"[town] {len(rows)} beach cells turned into water")
        rows, cols = np.nonzero(cover & (h > 0))
        lon = grid.lon0 + cols * grid.dx
        lat = grid.lat1 - rows * grid.dy
        x, y = (lon - self.lon0) * self.m_lon, (lat - self.lat0) * self.m_lat
        top = self.surface(x, y)
        cur = h[rows, cols]
        edge = np.minimum(np.minimum(x, self.width - x), np.minimum(y, self.height - y))
        under = (cur < top + 1.5) | (edge > self.blend)
        h[rows[under], cols[under]] = np.minimum(cur[under], top[under] - 0.4)
        print(f"[town] {int(under.sum())} terrain cells pushed under the quay surface")


TOWN_ROAD_WIDTH = {"motorway": 10.0, "trunk": 9.0, "primary": 8.0, "secondary": 7.0, "tertiary": 6.5,
                   "unclassified": 5.5, "residential": 5.5, "living_street": 5.0, "service": 4.0, "track": 3.0}
TOWN_PATHS = {"pedestrian": 4.0, "footway": 2.0, "path": 1.5, "cycleway": 2.0, "steps": 2.0}
TOWN_SIDEWALK = ("primary", "secondary", "tertiary", "unclassified", "residential", "living_street")


def town_map(tg, args):
    lon0, lat0, lon1, lat1 = args.port_bbox
    query = (f"[out:json][timeout:120][bbox:{lat0},{lon0},{lat1},{lon1}];"
             "(way[\"highway\"];way[\"amenity\"=\"parking\"];);out tags geom;")
    with open(fetch_overpass(query, os.path.join(args.cache, f"roads_{lon0}_{lat0}_{lon1}_{lat1}.json"),
                             b'"elements"')) as f:
        elements = json.load(f)["elements"]
    d0, d1, d2, d3 = args.detail
    veg = [tg.to_m(ogr.CreateGeometryFromJson(json.dumps(f["geometry"]))) for f in
           bdtopo_features(d0, d1, d2, d3, args.cache, f"vegetation_{d0}_{d1}_{d2}_{d3}", LAYER_VEGETATION)]
    aoi = tg.rect(-50.0, -50.0, tg.width + 50.0, tg.height + 50.0)
    layers = {"grass": [g for g in veg if g.Intersects(aoi)], "parking": [], "sidewalk": [], "path": [], "road": []}
    for e in elements:
        t = e.get("tags", {})
        geom = e.get("geometry") or []
        if e["type"] != "way" or len(geom) < 2 or t.get("tunnel", "no") != "no":
            continue
        pts = [tg.xy(p["lon"], p["lat"]) for p in geom]
        if not any(-50 < x < tg.width + 50 and -50 < y < tg.height + 50 for x, y in pts):
            continue
        kind = "parking" if t.get("amenity") == "parking" else t.get("highway")
        if kind == "parking" and len(pts) > 3:
            layers["parking"].append(("poly", pts, 0.0))
        elif kind in TOWN_ROAD_WIDTH:
            try:
                width = float(t.get("width", "").split()[0])
            except (ValueError, IndexError):
                width = TOWN_ROAD_WIDTH[kind]
            if kind in TOWN_SIDEWALK and t.get("sidewalk", "both") not in ("no", "none", "separate"):
                layers["sidewalk"].append(("line", pts, width + 3.6))
            layers["road"].append(("line", pts, width))
        elif kind in TOWN_PATHS:
            layers["path"].append(("line", pts, TOWN_PATHS[kind]))
    return layers


def town_texture(path, tg, layers, x0, y0, x1, y1, size):
    scale = size / (x1 - x0), size / (y1 - y0)

    def px(x, y):
        return ((x - x0) * scale[0], (y1 - y) * scale[1])

    rng = np.random.default_rng(int(x0 * 7 + y0))
    noise = ndimage.gaussian_filter(rng.standard_normal((size, size)), 3.0)
    noise = noise / max(float(noise.std()), 1e-6) * 4.0 + rng.standard_normal((size, size)) * 3.0
    colours = {"base": (152, 149, 143), "grass": (94, 112, 70), "parking": (112, 112, 114),
               "sidewalk": (170, 166, 158), "path": (176, 170, 160), "road": (66, 66, 70)}
    img = Image.new("RGB", (size, size), colours["base"])
    draw = ImageDraw.Draw(img)
    for poly in layers["grass"]:
        for p in polygons_of(poly):
            ring = p.GetGeometryRef(0)
            draw.polygon([px(ring.GetX(k), ring.GetY(k)) for k in range(ring.GetPointCount())], fill=colours["grass"])
    for name in ("parking", "sidewalk", "path", "road"):
        for kind, pts, width in layers[name]:
            xy = [px(x, y) for x, y in pts]
            if kind == "poly":
                draw.polygon(xy, fill=colours[name])
            else:
                w = max(1, int(round(width * scale[0])))
                draw.line(xy, fill=colours[name], width=w, joint="curve")
                r = w / 2.0
                for cx, cy in (xy[0], xy[-1]):
                    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colours[name])
    a = np.asarray(img).astype(np.float32) + noise[..., None]
    Image.fromarray(a.clip(0, 255).astype(np.uint8)).save(path, quality=92)
    return path


def build_kiosks(out, tg, args):
    land_dir = os.path.join(out, "models", "LandObject")
    tex_dir = os.path.join(land_dir, "osm_textures")
    for d in os.listdir(land_dir):
        if d.startswith("kiosk_"):
            shutil.rmtree(os.path.join(land_dir, d))
    textures = os.path.join(args.osm2world, "textures", "cc0textures")
    materials = {
        "render": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.56, 0.55, 0.53)),
        "roof": (os.path.join(textures, "Concrete034", "Concrete034_Color.jpg"), (0.17, 0.17, 0.18)),
        "glass": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.08, 0.09, 0.10)),
    }
    lon0, lat0, lon1, lat1 = args.detail
    features = bdtopo_features(lon0, lat0, lon1, lat1, args.cache, f"bdtopo_buildings_{lon0}_{lat0}_{lon1}_{lat1}")
    entries = []
    for i, feat in enumerate(kiosk_features(features, tg)):
        geom = feat["geometry"]
        ring = geom["coordinates"][0] if geom["type"] == "Polygon" else geom["coordinates"][0][0]
        ob = ObjBuilder(float(np.mean([c[1] for c in ring])), float(np.mean([c[0] for c in ring])))
        xy = [tg.xy(c[0], c[1]) for c in ring]
        ground = float(tg.surface([p[0] for p in xy], [p[1] for p in xy]).max())
        height = max(2.4, feat["properties"].get("hauteur") or 2.7)
        eave = ground + height
        footprint = ogr.Geometry(ogr.wkbPolygon)
        r = ogr.Geometry(ogr.wkbLinearRing)
        for c in ring:
            p = ob.local(c[0], c[1], 0.0)
            r.AddPoint_2D(float(p[0]), float(p[2]))
        r.CloseRings()
        footprint.AddGeometry(r)
        rounding = min(0.9, math.sqrt(max(footprint.GetArea(), 1.0)) * 0.18)
        shrunk = footprint.Buffer(-rounding)
        poly = shrunk.Buffer(rounding, 4) if not shrunk.IsEmpty() else footprint
        parts = polygons_of(poly)
        if not parts:
            continue
        outline = parts[0].GetGeometryRef(0)
        pts = [np.array([outline.GetX(k), 0.0, outline.GetY(k)]) for k in range(outline.GetPointCount())]
        area = sum(pts[k][0] * pts[k + 1][2] - pts[k + 1][0] * pts[k][2] for k in range(len(pts) - 1))
        sign = 1.0 if area > 0 else -1.0
        band0, band1 = ground + max(1.0, height - 1.5), eave - 0.3
        for a, b in zip(pts[:-1], pts[1:]):
            ob.wall(a, b, ground - 0.6, eave, eave, "render")
            length = float(math.hypot(b[0] - a[0], b[2] - a[2]))
            if length < 0.05:
                continue
            d = (b - a) / length
            o = np.array([d[2], 0.0, -d[0]]) * sign * 0.04
            ob.polygon([a + o + np.array([0, band0, 0]), b + o + np.array([0, band0, 0]),
                        b + o + np.array([0, band1, 0]), a + o + np.array([0, band1, 0])],
                       [(0, 0), (1, 0), (1, 1), (0, 1)], "glass")
        slab = poly.Buffer(0.25, 4)
        top = polygons_of(slab)
        for part in top:
            outer = part.GetGeometryRef(0)
            rim = [(outer.GetX(k), outer.GetY(k)) for k in range(outer.GetPointCount() - 1)]
            for k in range(len(rim)):
                (ax, az), (bx, bz) = rim[k], rim[(k + 1) % len(rim)]
                ob.wall(np.array([ax, 0.0, az]), np.array([bx, 0.0, bz]), eave, eave + 0.3, eave + 0.3, "roof")
            for tri in ear_clip(rim):
                ob.flat([(x, eave + 0.3, z) for x, z in tri], "roof")
        name = f"kiosk_{i}"
        if ob.save(os.path.join(land_dir, name), tex_dir, args.building_texture, materials):
            entries.append({"Type": name, "Lat": ob.lat0, "Long": ob.lon0, "HeightCorrection": 0,
                            "Rotation": 180, "Absolute": 1, "Collision": 1, "Radar": 1})
    print(f"[town] {len(entries)} small quay buildings")
    return entries


def build_town_ground(out, tg, args, tile=250.0, cell=6.0, tex=1024):
    land_dir = os.path.join(out, "models", "LandObject")
    tex_dir = os.path.join(land_dir, "osm_textures")
    for d in os.listdir(land_dir):
        if d.startswith("town_"):
            shutil.rmtree(os.path.join(land_dir, d))
    for f in os.listdir(tex_dir):
        if f.startswith("town_map_"):
            os.remove(os.path.join(tex_dir, f))
    entries, faces = [], 0
    layers = town_map(tg, args)
    for ty in range(int(math.ceil(tg.height / tile))):
        for tx in range(int(math.ceil(tg.width / tile))):
            x0, y0 = tx * tile, ty * tile
            x1, y1 = min(x0 + tile, tg.width), min(y0 + tile, tg.height)
            part = tg.land.Intersection(tg.rect(x0, y0, x1, y1))
            if part is None or part.IsEmpty() or part.GetArea() < 1.0:
                continue
            lon_a, lat_a = tg.ll(x0, y0)
            lon_b, lat_b = tg.ll(x1, y1)
            image = town_texture(os.path.join(args.cache, f"town_map_{lon_a:.5f}_{lat_a:.5f}_{tex}.jpg"),
                                 tg, layers, x0, y0, x1, y1, tex)
            lon_c, lat_c = tg.ll((x0 + x1) / 2.0, (y0 + y1) / 2.0)
            ob = ObjBuilder(lat_c, lon_c)
            material = f"ground_{tx}_{ty}"
            for gx in np.arange(x0, x1, cell):
                for gy in np.arange(y0, y1, cell):
                    gx1, gy1 = min(gx + cell, x1), min(gy + cell, y1)
                    piece = part.Intersection(tg.rect(gx, gy, gx1, gy1))
                    if piece is None or piece.IsEmpty():
                        continue
                    if piece.GetArea() >= (gx1 - gx) * (gy1 - gy) * 0.999:
                        cells = [[((gx, gy), (gx1, gy), (gx1, gy1)), ((gx, gy), (gx1, gy1), (gx, gy1))]]
                    else:
                        cells = []
                    for poly in ([] if cells else polygons_of(piece)):
                        ring = poly.GetGeometryRef(0)
                        pts = [(ring.GetX(k), ring.GetY(k)) for k in range(ring.GetPointCount() - 1)]
                        if poly.GetGeometryCount() > 1:
                            tris = []
                            dt = poly.DelaunayTriangulation()
                            for t in range(dt.GetGeometryCount()):
                                tri = dt.GetGeometryRef(t)
                                if poly.Contains(tri.Centroid()):
                                    r = tri.GetGeometryRef(0)
                                    tris.append(tuple((r.GetX(k), r.GetY(k)) for k in range(3)))
                        else:
                            tris = ear_clip(pts)
                        cells.append(tris)
                    for tris in cells:
                        for tri in tris:
                            zs = tg.surface([p[0] for p in tri], [p[1] for p in tri])
                            e1 = np.array([tri[1][0] - tri[0][0], tri[1][1] - tri[0][1], zs[1] - zs[0]])
                            e2 = np.array([tri[2][0] - tri[0][0], tri[2][1] - tri[0][1], zs[2] - zs[0]])
                            nrm = np.cross(e1, e2)
                            steep = abs(nrm[2]) < 0.55 * max(np.linalg.norm(nrm), 1e-9)
                            verts = [ob.local(*tg.ll(p[0], p[1]), float(z)) for p, z in zip(tri, zs)]
                            if steep:
                                uvs = [((p[0] + p[1]) / 3.0, float(z) / 3.0) for p, z in zip(tri, zs)]
                                ob.polygon(verts, uvs, "stone", two_sided=False)
                            else:
                                uvs = [((p[0] - x0) / (x1 - x0), (p[1] - y0) / (y1 - y0)) for p in tri]
                                ob.polygon(verts, uvs, material, two_sided=False)
            for poly in polygons_of(part):
                for k in range(poly.GetGeometryCount()):
                    ring = poly.GetGeometryRef(k)
                    pts = [(ring.GetX(j), ring.GetY(j)) for j in range(ring.GetPointCount())]
                    for (ax, ay), (bx, by) in zip(pts[:-1], pts[1:]):
                        length = math.hypot(bx - ax, by - ay)
                        if length < 0.05:
                            continue
                        mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
                        if min(mx, tg.width - mx, my, tg.height - my) < 1.0:
                            continue
                        nx_, ny_ = -(by - ay) / length, (bx - ax) / length
                        side = [tg.land.Contains(ogr.CreateGeometryFromWkt(f"POINT({mx + sg * 0.6 * nx_} {my + sg * 0.6 * ny_})"))
                                for sg in (1.0, -1.0)]
                        if side[0] == side[1]:
                            continue
                        sg = -1.0 if side[0] else 1.0
                        ix, iy = -sg * 0.15 * nx_, -sg * 0.15 * ny_
                        za, zb = tg.surface([ax, bx], [ay, by])
                        pa = ob.local(*tg.ll(ax + ix, ay + iy), 0.0)
                        pb = ob.local(*tg.ll(bx + ix, by + iy), 0.0)
                        ob.wall(pa, pb, -args.fill_depth, float(za), float(zb), "stone")
            name = f"town_{tx}_{ty}"
            stone = (os.path.join(args.osm2world, "textures", "cc0textures", "Bricks008", "Bricks008_Color.jpg"),
                     (0.57, 0.55, 0.50))
            n = ob.save(os.path.join(land_dir, name), tex_dir, tex, {material: (image, (0.5, 0.5, 0.5)), "stone": stone})
            if not n:
                shutil.rmtree(os.path.join(land_dir, name))
                continue
            faces += n
            entries.append({"Type": name, "Lat": ob.lat0, "Long": ob.lon0, "HeightCorrection": 0,
                            "Rotation": 180, "Absolute": 1})
    print(f"[town] {len(entries)} quay surface tiles, {faces} faces")
    return entries


def build_heights(grid, cache, tag, args, port=None):
    print(f"[{tag}] {grid.size}x{grid.size}, "
          f"{grid.dx * 111320 * np.cos(np.radians(grid.lat0)):.1f} m x {grid.dy * 111320:.1f} m per cell")
    land, valid = land_elevation(grid, cache, tag, args.water_surface_max)
    sea = bathymetry(grid, cache, tag) + args.bathy_offset
    sea = np.where(np.isnan(sea), -args.fill_depth, sea)
    polygons = water_polygons(grid, cache, tag, args.min_water_area)
    water = rasterize(grid, [g for g, _ in polygons])
    basin = rasterize(grid, [g for g, is_basin in polygons if is_basin])
    shelf = -np.minimum(0.5 + distance_m(grid, valid & (land > 0)) / 20.0, 2.0)
    h = np.where(valid, land, np.minimum(sea, shelf))
    underwater = valid & (land < 0)
    seam = np.clip(distance_m(grid, ~valid) / 100.0, 0.0, 1.0)
    h[underwater] = (land * seam + np.minimum(sea, shelf) * (1.0 - seam))[underwater]
    flooded = water & (~valid | (land >= 0))
    bank = -np.minimum(args.fill_depth, 1.0 + distance_m(grid, valid & (land > 0) & ~water) / 10.0)
    profile = np.where(basin, -args.fill_depth, bank)
    blend = np.clip(distance_m(grid, ~water & ~(valid & (land > 0))) / 300.0, 0.0, 1.0)
    blend = np.where(basin, 1.0, blend)
    deep = np.minimum(sea, profile)
    h[flooded] = (sea * (1.0 - blend) + deep * blend)[flooded]
    if args.min_depth > 0:
        h[h < 0] = np.minimum(h[h < 0], -args.min_depth)
    if args.exceptions:
        with open(args.exceptions) as f:
            for feat in json.load(f)["features"]:
                props = feat.get("properties") or {}
                mask = rasterize(grid, [ogr.CreateGeometryFromJson(json.dumps(feat["geometry"]))])
                if "depth" in props:
                    ledge = (distance_m(grid, mask) < 30.0) & (h < 2.0)
                    h[mask | ledge] = -float(props["depth"])
                elif "height" in props:
                    h[mask] = float(props["height"])
    if port:
        apply_port(grid, h, port, args)
        if args.town:
            port["town"] = TownGround(port, args)
            port["town"].lower(grid, h, args)
    h[np.abs(h) < 0.01] = np.where(h[np.abs(h) < 0.01] >= 0, 0.01, -0.01)
    print(f"[{tag}] land {100 * (h > 0).mean():.0f}%, masked water {100 * flooded.mean():.1f}%, "
          f"min {h.min():.1f} m, max {h.max():.1f} m")
    return h


def carve(coarse, cg, fine, fg):
    out = coarse.copy()
    half_c = cg.dx / fg.dx / 2
    half_r = cg.dy / fg.dy / 2
    for i in range(cg.size):
        lat = cg.lat1 - i * cg.dy
        if not (fg.lat0 + cg.dy <= lat <= fg.lat1 - cg.dy):
            continue
        r = (fg.lat1 - lat) / fg.dy
        for j in range(cg.size):
            lon = cg.lon0 + j * cg.dx
            if not (fg.lon0 + cg.dx <= lon <= fg.lon1 - cg.dx):
                continue
            c = (lon - fg.lon0) / fg.dx
            block = fine[int(max(r - half_r, 0)):int(r + half_r) + 1,
                         int(max(c - half_c, 0)):int(c + half_c) + 1]
            out[i, j] = min(out[i, j], block.min() - 0.5)
    return out


def texture(grid, size, cache, tag, out_path, h):
    path = fetch(wms_url(LAYER_ORTHO, grid.lat0, grid.lon0, grid.lat1, grid.lon1, size, size, "image/jpeg"),
                 os.path.join(cache, f"{tag}_ortho_{size}.jpg"))
    img = np.asarray(Image.open(path).convert("RGB")).astype(np.float32)
    depth = -np.asarray(Image.fromarray(h.astype(np.float32), mode="F").resize((size, size), Image.BILINEAR))
    w = np.clip((depth - 0.3) / 1.5, 0.0, 1.0)[..., None]
    t = np.clip(depth / 12.0, 0.0, 1.0)[..., None]
    seabed = SEABED_SHALLOW * (1.0 - t) + SEABED_DEEP * t
    lum = img.mean(axis=2, keepdims=True)
    seabed *= 0.85 + 0.15 * lum / max(float(lum.mean()), 1.0)
    out = img * (1.0 - w) + seabed * w
    Image.fromarray(out.clip(0, 255).astype(np.uint8)).save(out_path, quality=92)


def write_f32(h, path):
    np.flipud(h).astype("<f4").tofile(path)


def ini_block(i, grid, h, height_name, texture_name):
    return "\n".join([
        f"HeightMap({i})={height_name}",
        f"Texture({i})={texture_name}",
        f"TerrainLong({i})={grid.lon0!r}",
        f"TerrainLat({i})={grid.lat0!r}",
        f"TerrainLongExtent({i})={grid.lon1 - grid.lon0!r}",
        f"TerrainLatExtent({i})={grid.lat1 - grid.lat0!r}",
        f"TerrainHeightMapRows({i})={grid.size}",
        f"TerrainHeightMapColumns({i})={grid.size}",
        f"TerrainMaxHeight({i})={max(h.max(), 1.0):.3f}",
        f"SeaMaxDepth({i})={max(-h.min(), 1.0):.3f}",
    ]) + "\n"


def fetch_overpass(query, path, marker=b"<osm"):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    print("  download", os.path.basename(path))
    body = urllib.parse.urlencode({"data": query}).encode()
    for attempt in range(8):
        url = OVERPASS[attempt % len(OVERPASS)]
        try:
            req = urllib.request.Request(url, data=body, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=600) as r:
                data = r.read()
            if marker in data[:500]:
                with open(path, "wb") as f:
                    f.write(data)
                return path
        except (urllib.error.URLError, OSError):
            pass
        print(f"  overpass busy ({url}), retrying")
        time.sleep(10 * (attempt + 1))
    raise RuntimeError("Overpass download failed")


def bdtopo_features(lon0, lat0, lon1, lat1, cache, tag, layer=LAYER_BUILDINGS):
    features, start, page = [], 0, 5000
    while True:
        url = WFS + "?" + urllib.parse.urlencode({
            "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature",
            "TYPENAMES": layer, "SRSNAME": "EPSG:4326",
            "BBOX": f"{lat0},{lon0},{lat1},{lon1},urn:ogc:def:crs:EPSG::4326",
            "OUTPUTFORMAT": "application/json", "COUNT": page, "STARTINDEX": start,
        })
        with open(fetch(url, os.path.join(cache, f"{tag}_{start}.json"))) as f:
            batch = json.load(f)["features"]
        features += batch
        if len(batch) < page:
            return features
        start += page


def bdtopo_tags(p):
    usage = p.get("usage_1") or ""
    wall = p.get("hauteur")
    ground, top = p.get("altitude_minimale_sol"), p.get("altitude_maximale_toit")
    levels = p.get("nombre_d_etages")
    if wall and not levels and usage in WITH_LEVELS:
        levels = max(1, round(wall / 3.0))
    kind = BUILDING_TYPE.get(usage, "yes")
    if usage == "Résidentiel":
        kind = "apartments" if (levels or 0) >= 3 else "house"
    tags = {"building": kind}
    roof = (top - ground - wall) if (wall and ground is not None and top is not None) else 0.0
    if wall and roof > 1.0 and usage in ("Résidentiel", "Indifférencié"):
        roof = min(roof, 6.0)
        tags.update({"height": f"{wall + roof:.1f}", "roof:shape": "hipped", "roof:height": f"{roof:.1f}"})
    elif wall:
        tags["height"] = f"{wall:.1f}"
    if levels and usage in WITH_LEVELS:
        tags["building:levels"] = str(int(levels))
    material = WALL_MATERIAL.get((p.get("materiaux_des_murs") or " ")[0])
    if material:
        tags["building:material"] = material
    if material in (None, "plaster", "concrete"):
        tags["building:colour"] = PALETTE[zlib.crc32((p.get("cleabs") or "").encode()) % len(PALETTE)]
    roof_material = ROOF_MATERIAL.get((p.get("materiaux_de_la_toiture") or " ")[0])
    if not roof_material:
        roof_material = "slate" if "roof:shape" in tags else "concrete"
    tags["roof:material"] = roof_material
    if roof_material == "roof_tiles":
        tags["roof:colour"] = TERRACOTTA
    return tags


def bdtopo_osm(features, path):
    root = ET.Element("osm", version="0.6", generator="build_world")
    nodes, ways, rels = [], [], []
    ids = {"n": 0, "w": 0, "r": 0}

    def new_id(kind):
        ids[kind] += 1
        return str(ids[kind])

    def ring_way(ring, tags=None):
        pts = [pt[:2] for pt in ring]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts = pts[:-1]
        if len(pts) < 3:
            return None
        way = ET.Element("way", id=new_id("w"), version="1")
        refs = []
        for lon, lat in pts:
            nid = new_id("n")
            nodes.append(ET.Element("node", id=nid, version="1", lat=f"{lat:.7f}", lon=f"{lon:.7f}"))
            refs.append(nid)
        for r in refs + refs[:1]:
            ET.SubElement(way, "nd", ref=r)
        for k, v in (tags or {}).items():
            ET.SubElement(way, "tag", k=k, v=v)
        ways.append(way)
        return way.get("id")

    for feat in features:
        geom = feat.get("geometry") or {}
        polys = geom.get("coordinates") or []
        if geom.get("type") == "Polygon":
            polys = [polys]
        tags = bdtopo_tags(feat["properties"])
        if len(polys) == 1 and len(polys[0]) == 1:
            ring_way(polys[0][0], tags)
            continue
        members = []
        for poly in polys:
            for k, ring in enumerate(poly):
                wid = ring_way(ring)
                if wid:
                    members.append((wid, "outer" if k == 0 else "inner"))
        if not members:
            continue
        rel = ET.Element("relation", id=new_id("r"), version="1")
        for wid, role in members:
            ET.SubElement(rel, "member", type="way", ref=wid, role=role)
        for k, v in dict(tags, type="multipolygon").items():
            ET.SubElement(rel, "tag", k=k, v=v)
        rels.append(rel)
    root.extend(nodes + ways + rels)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def has_building_tag(el):
    return any(t.get("k") in BUILDING_KEYS for t in el.iter("tag"))


def building_tiles(osm_path, lon0, lat0, lon1, lat1, tile_m):
    step = 0.0002
    lat_size = max(step, round(tile_m / 111320.0 / step) * step)
    lon_size = max(step, round(tile_m / (111320.0 * math.cos(math.radians((lat0 + lat1) / 2))) / step) * step)
    lat_start = math.floor(lat0 / 0.0001) * 0.0001
    lon_start = math.floor(lon0 / 0.0001) * 0.0001
    ny = math.ceil((lat1 - lat_start) / lat_size)
    nx = math.ceil((lon1 - lon_start) / lon_size)

    root = ET.parse(osm_path).getroot()
    nodes = {n.get("id"): n for n in root.iter("node")}
    ways = {w.get("id"): w for w in root.iter("way")}

    def centre(way_list):
        pts = [nodes[nd.get("ref")] for w in way_list for nd in w.iter("nd") if nd.get("ref") in nodes]
        if not pts:
            return None
        return (sum(float(n.get("lat")) for n in pts) / len(pts),
                sum(float(n.get("lon")) for n in pts) / len(pts))

    def tile_of(c):
        if c is None:
            return None
        i = int((c[1] - lon_start) // lon_size)
        j = int((c[0] - lat_start) // lat_size)
        if 0 <= i < nx and 0 <= j < ny:
            return i, j
        return None

    content = {}
    claimed = set()
    for rel in root.iter("relation"):
        members = [ways[m.get("ref")] for m in rel.iter("member") if m.get("type") == "way" and m.get("ref") in ways]
        key = tile_of(centre(members))
        if key is None:
            continue
        entry = content.setdefault(key, ([], []))
        entry[1].append(rel)
        for w in members:
            if w.get("id") not in claimed:
                claimed.add(w.get("id"))
                entry[0].append(w)
    for w in ways.values():
        if w.get("id") in claimed or not has_building_tag(w):
            continue
        key = tile_of(centre([w]))
        if key is not None:
            content.setdefault(key, ([], []))[0].append(w)

    tiles = []
    for (i, j), (tile_ways, tile_rels) in sorted(content.items()):
        s = round(lat_start + j * lat_size, 4)
        w_ = round(lon_start + i * lon_size, 4)
        out = ET.Element("osm", version="0.6", generator="build_world")
        ET.SubElement(out, "bounds", minlat=f"{s:.4f}", minlon=f"{w_:.4f}",
                      maxlat=f"{s + lat_size:.4f}", maxlon=f"{w_ + lon_size:.4f}")
        refs = []
        seen = set()
        for w in tile_ways:
            for nd in w.iter("nd"):
                r = nd.get("ref")
                if r in nodes and r not in seen:
                    seen.add(r)
                    refs.append(r)
        for r in refs:
            out.append(nodes[r])
        for w in tile_ways:
            out.append(w)
        for rel in tile_rels:
            out.append(rel)
        tiles.append((f"osm_{i}_{j}", out, len(tile_ways)))
    return tiles


def run_osm2world(o2w_dir, lod, osm_file, obj_file):
    if os.path.exists(obj_file) and os.path.getsize(obj_file) > 0:
        return obj_file
    tmp = obj_file[:-4] + ".part.obj"
    subprocess.run([os.path.join(o2w_dir, "osm2world.sh"), "convert", f"--lod={lod}",
                    "-i", os.path.abspath(osm_file), "-o", os.path.abspath(tmp)],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    with open(tmp + ".mtl") as f:
        mtl = f.read().replace(os.path.basename(tmp) + ".mtl", os.path.basename(obj_file) + ".mtl")
    with open(obj_file + ".mtl", "w") as f:
        f.write(mtl)
    with open(tmp) as f, open(obj_file, "w") as g:
        for line in f:
            g.write(line.replace(os.path.basename(tmp) + ".mtl", os.path.basename(obj_file) + ".mtl"))
    os.remove(tmp)
    os.remove(tmp + ".mtl")
    return obj_file


def read_mtl(path):
    header, blocks = [], []
    with open(path) as f:
        for line in f:
            if line.startswith("newmtl"):
                blocks.append((line.split()[1], [line]))
            elif blocks:
                blocks[-1][1].append(line)
            else:
                header.append(line)
    return header, blocks


def mtl_info(lines):
    kd, src = (0.5, 0.5, 0.5), None
    for line in lines:
        if line.startswith("Kd"):
            kd = tuple(float(x) for x in line.split()[1:4])
        elif line.startswith("map_Kd"):
            src = line.split()[-1]
    return kd, src


def bake_texture(tex_dir, tex_size, src, kd, overlay=None, shade=1.0):
    factor = np.clip(2.0 * np.array(kd), 0.0, 1.0)
    rel = src.split("/textures/", 1)[-1] if "/textures/" in src else os.path.basename(src)
    stem, ext = os.path.splitext(rel.replace("/", "_"))
    tint = "" if np.allclose(factor, 1.0, atol=0.01) else "_" + "".join(f"{int(round(c * 255)):02x}" for c in factor)
    if shade != 1.0:
        tint += f"_s{int(round(shade * 100))}"
    name = f"{stem}{tint}_windows.jpg" if overlay else f"{stem}{tint}{ext}"
    dst = os.path.join(tex_dir, name)
    if os.path.exists(dst):
        return name
    img = Image.open(src).convert("RGBA")
    img.thumbnail((tex_size, tex_size))
    a = np.asarray(img).astype(np.float32)
    a[..., :3] *= factor
    for key, gain in TEXTURE_GAIN.items():
        if key in stem:
            a[..., :3] = np.clip(a[..., :3] * np.array(gain), 0.0, 255.0)
    if overlay:
        o = np.asarray(Image.open(overlay).convert("RGBA").resize(img.size)).astype(np.float32)
        alpha = o[..., 3:4] / 255.0
        a[..., :3] = o[..., :3] * alpha + a[..., :3] * (1.0 - alpha)
    a[..., :3] *= shade
    out = a.clip(0, 255).astype(np.uint8)
    if overlay or ext.lower() in (".jpg", ".jpeg"):
        Image.fromarray(out[..., :3]).save(dst, quality=90)
    else:
        Image.fromarray(out).save(dst)
    return name


def facing(n):
    az = math.degrees(math.atan2(n[0], -n[2])) % 360.0
    return int(((az + 45.0) % 360.0) // 90.0)


def install_model(obj_file, model_dir, tex_dir, tex_size, shading, min_up):
    os.makedirs(model_dir, exist_ok=True)
    origin = None
    faces = 0
    material = ""
    emitted = None
    verts = []
    used_plain = set()
    used_tex = set()
    tex_cache = {}
    header, blocks = read_mtl(obj_file + ".mtl")
    info = {name: mtl_info(lines) for name, lines in blocks}
    windows = {n for n, (_, src) in info.items() if src and "Windows" in src}
    composite = {}
    dropped = set(windows)
    for n in windows:
        m = re.fullmatch(r"(MAT_\d+)_1", n)
        base = m.group(1) + "_0" if m else None
        if base in info and info[base][1]:
            composite[n] = base
            dropped.discard(n)
            dropped.add(base)

    def texture_for(name, side):
        key = (name, side)
        if key not in tex_cache:
            shade = 1.0 if side is None else SHADE[side]
            kd, src = info[name]
            if name in composite:
                base_kd, base_src = info[composite[name]]
                tex_cache[key] = bake_texture(tex_dir, tex_size, base_src, base_kd, overlay=src, shade=shade)
            else:
                tex_cache[key] = bake_texture(tex_dir, tex_size, src, kd, shade=shade)
        return tex_cache[key]

    with open(obj_file) as f, open(os.path.join(model_dir, "model.obj"), "w") as g:
        for line in f:
            if origin is None:
                m = ORIGIN_RE.search(line)
                if m:
                    origin = (float(m.group(1)), float(m.group(2)))
            if line.startswith("v "):
                verts.append(tuple(float(x) for x in line.split()[1:4]))
            elif line.startswith("mtllib"):
                line = "mtllib model.obj.mtl\n"
            elif line.startswith("usemtl"):
                material = line.split()[1]
                continue
            elif line.startswith("f "):
                if material.startswith("TERRAIN") or material in dropped:
                    continue
                if info.get(material, (None, None))[1]:
                    side = None
                    if shading:
                        idx = [obj_index(t.split("/")[0], len(verts)) for t in line.split()[1:4]]
                        a, b, c = (np.array(verts[i - 1]) for i in idx)
                        n = np.cross(b - a, c - a)
                        norm = np.linalg.norm(n)
                        if norm > 0 and abs(n[1]) / norm < min_up:
                            side = facing(n)
                    tex = texture_for(material, side)
                    used_tex.add(tex)
                    target = "T_" + os.path.splitext(tex)[0]
                else:
                    target = material
                    used_plain.add(material)
                if target != emitted:
                    g.write(f"usemtl {target}\n")
                    emitted = target
                faces += 1
            g.write(line)
    with open(os.path.join(model_dir, "model.obj.mtl"), "w") as g:
        g.writelines(header)
        for name, lines in blocks:
            if name in used_plain:
                g.writelines(lines)
        for tex in sorted(used_tex):
            g.write(f"newmtl T_{os.path.splitext(tex)[0]}\nKa 1.0 1.0 1.0\nKd 1.0 1.0 1.0\n"
                    f"Ks 0.0 0.0 0.0\nmap_Ka ../osm_textures/{tex}\nmap_Kd ../osm_textures/{tex}\n\n")
    with open(os.path.join(model_dir, "object.ini"), "w") as f:
        f.write('FileName="model.obj"\nScaleFactor=1.0\n')
    return origin, faces


def obj_index(token, count):
    i = int(token)
    return i if i > 0 else count + i + 1


def texture_roofs(model_dir, origin, cache, name, size, min_up):
    path = os.path.join(model_dir, "model.obj")
    with open(path) as f:
        lines = f.readlines()
    verts = []
    nvt = nvn = 0
    kept = []
    roofs = []
    for line in lines:
        if line.startswith("v "):
            verts.append(tuple(float(x) for x in line.split()[1:4]))
        elif line.startswith("vt"):
            nvt += 1
        elif line.startswith("vn"):
            nvn += 1
        elif line.startswith("f "):
            corners = []
            for tok in line.split()[1:]:
                parts = tok.split("/")
                vi = obj_index(parts[0], len(verts))
                ni = obj_index(parts[2], nvn) if len(parts) > 2 and parts[2] else None
                corners.append((vi, ni))
            a, b, c = (np.array(verts[corners[k][0] - 1]) for k in range(3))
            n = np.cross(b - a, c - a)
            norm = np.linalg.norm(n)
            if norm > 0 and abs(n[1]) / norm >= min_up:
                roofs.append(corners)
                continue
        kept.append(line)
    if not roofs:
        return 0

    lat0, lon0 = origin
    m_lat = 111319.49
    m_lon = 111319.49 * math.cos(math.radians(lat0))
    used = sorted({vi for face in roofs for vi, _ in face})
    xs = np.array([verts[vi - 1][0] for vi in used])
    zs = np.array([verts[vi - 1][2] for vi in used])
    west = lon0 + (xs.min() - 2) / m_lon
    east = lon0 + (xs.max() + 2) / m_lon
    south = lat0 - (zs.max() + 2) / m_lat
    north = lat0 - (zs.min() - 2) / m_lat
    photo = fetch(wms_url(LAYER_ORTHO, south, west, north, east, size, size, "image/jpeg"),
                  os.path.join(cache, f"roof_{name}_{size}_{south:.6f}_{west:.6f}.jpg"))
    shutil.copyfile(photo, os.path.join(model_dir, "roof.jpg"))

    vt_of = {}
    extra = []
    for vi in used:
        x, _, z = verts[vi - 1]
        u = (lon0 + x / m_lon - west) / (east - west)
        v = (lat0 - z / m_lat - south) / (north - south)
        extra.append(f"vt {u:.6f} {v:.6f}\n")
        vt_of[vi] = nvt + len(extra)
    extra.append("usemtl ROOF_PHOTO\n")
    for face in roofs:
        extra.append("f " + " ".join(f"{vi}/{vt_of[vi]}/{ni}" if ni else f"{vi}/{vt_of[vi]}"
                                     for vi, ni in face) + "\n")
    with open(path, "w") as f:
        f.writelines(kept + extra)
    with open(os.path.join(model_dir, "model.obj.mtl"), "a") as f:
        f.write("\nnewmtl ROOF_PHOTO\nKa 1.0 1.0 1.0\nKd 1.0 1.0 1.0\nmap_Ka roof.jpg\nmap_Kd roof.jpg\n")
    return len(roofs)


def navigable_distance(grid, h):
    labels, count = ndimage.label(h <= 0)
    if not count:
        return np.full(h.shape, np.inf)
    sizes = np.bincount(labels.ravel())
    sizes[0] = 0
    return distance_m(grid, labels == sizes.argmax())


def near_water(features, grid, h, args):
    distance = navigable_distance(grid, h)
    kept = []
    for feat in features:
        c = ogr.CreateGeometryFromJson(json.dumps(feat["geometry"])).Centroid()
        col, row = round((c.GetX() - grid.lon0) / grid.dx), round((grid.lat1 - c.GetY()) / grid.dy)
        inside = 0 <= row < grid.size and 0 <= col < grid.size
        tall = (feat["properties"].get("hauteur") or 0.0) >= args.building_keep_height
        if not inside or tall or distance[row, col] <= args.building_distance:
            kept.append(feat)
    print(f"[buildings] {len(kept)} of {len(features)} kept: within {args.building_distance:.0f} m of navigable water "
          f"or at least {args.building_keep_height:.0f} m high")
    return kept


def kiosk_features(features, town):
    if town is None:
        return []
    out = []
    for f in features:
        if (f["properties"].get("hauteur") or 0.0) >= 6.0 or f["properties"].get("cleabs") in LANDMARKS:
            continue
        c = ogr.CreateGeometryFromJson(json.dumps(f["geometry"])).Centroid()
        x, y = town.xy(c.GetX(), c.GetY())
        if not (0 < x < town.width and 0 < y < town.height):
            continue
        p = ogr.CreateGeometryFromWkt(f"POINT({x} {y})")
        if town.land.Contains(p) and town.water.Distance(p) < 30.0:
            out.append(f)
    return out


def build_buildings(out, bbox, args, grid=None, h=None, town=None):
    lon0, lat0, lon1, lat1 = bbox
    print(f"[buildings] {args.building_source} {lon0},{lat0} -> {lon1},{lat1}, "
          f"tiles {args.tile_size:.0f} m, lod {args.lod}")
    tag = f"buildings_{lon0}_{lat0}_{lon1}_{lat1}"
    if args.building_source == "bdtopo":
        limited = args.building_distance is not None and grid is not None
        limit = f"_d{args.building_distance:.0f}_h{args.building_keep_height:.0f}" if limited else ""
        osm_path = os.path.join(args.cache, f"bdtopo_{tag}{limit}.osm")
        if limited or not os.path.exists(osm_path):
            features = bdtopo_features(lon0, lat0, lon1, lat1, args.cache, f"bdtopo_{tag}")
            features = [f for f in features if f["properties"].get("cleabs") not in LANDMARKS]
            kiosks = {f["properties"]["cleabs"] for f in kiosk_features(features, town)}
            features = [f for f in features if f["properties"].get("cleabs") not in kiosks]
            bdtopo_osm(near_water(features, grid, h, args) if limited else features, osm_path)
    else:
        limit = ""
        query = (f"[out:xml][timeout:300][bbox:{lat0},{lon0},{lat1},{lon1}];"
                 "(way[\"building\"];way[\"building:part\"];relation[\"building\"];relation[\"building:part\"];);"
                 "(._;>;);out body;")
        osm_path = fetch_overpass(query, os.path.join(args.cache, tag + ".osm"))
    tiles = building_tiles(osm_path, lon0, lat0, lon1, lat1, args.tile_size)
    work = os.path.join(args.cache, f"{tag}_{args.building_source}_{args.tile_size:.0f}m_lod{args.lod}{limit}")
    os.makedirs(work, exist_ok=True)
    for name, tree, _ in tiles:
        tile_path = os.path.join(work, name + ".osm")
        old = open(tile_path, "rb").read() if os.path.exists(tile_path) else None
        ET.ElementTree(tree).write(tile_path, encoding="utf-8", xml_declaration=True)
        if old != open(tile_path, "rb").read():
            for stale in (name + ".obj", name + ".obj.mtl"):
                if os.path.exists(os.path.join(work, stale)):
                    os.remove(os.path.join(work, stale))

    land_dir = os.path.join(out, "models", "LandObject")
    os.makedirs(land_dir, exist_ok=True)
    for d in os.listdir(land_dir):
        if d.startswith("osm_"):
            shutil.rmtree(os.path.join(land_dir, d))
    tex_dir = os.path.join(land_dir, "osm_textures")
    os.makedirs(tex_dir, exist_ok=True)

    def convert(name):
        return run_osm2world(args.osm2world, args.lod, os.path.join(work, name + ".osm"),
                             os.path.join(work, name + ".obj"))

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        objs = list(pool.map(convert, [t[0] for t in tiles]))

    entries = []
    total_faces = 0
    for (name, _, count), obj in zip(tiles, objs):
        origin, faces = install_model(obj, os.path.join(land_dir, name), tex_dir, args.building_texture,
                                      args.wall_shading, args.roof_min_up)
        if origin is None or faces == 0:
            shutil.rmtree(os.path.join(land_dir, name))
            continue
        total_faces += faces
        entries.append((name, origin))

    roof_faces = 0
    if args.roof_style == "photo" and args.roof_texture > 0:
        def roof(entry):
            name, origin = entry
            return texture_roofs(os.path.join(land_dir, name), origin, args.cache, name,
                                 args.roof_texture, args.roof_min_up)

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            roof_faces = sum(pool.map(roof, entries))
        print(f"[buildings] {roof_faces} roof faces textured from aerial photo")
    materials = [sum(1 for line in open(os.path.join(land_dir, name, "model.obj.mtl")) if line.startswith("newmtl"))
                 for name, _ in entries]
    print(f"[buildings] {sum(t[2] for t in tiles)} buildings, {len(entries)} tiles, {total_faces} faces, "
          f"{sum(materials)} materials (max {max(materials, default=0)} per tile), "
          f"{len(os.listdir(tex_dir))} wall textures")
    return [{"Type": name, "Lat": lat, "Long": lon, "HeightCorrection": 0.1, "Rotation": 180, "Morph": 1}
            for name, (lat, lon) in entries]


def load_port(bbox, cache):
    lon0, lat0, lon1, lat1 = bbox
    tag = f"port_{lon0}_{lat0}_{lon1}_{lat1}"
    lines = bdtopo_features(lon0, lat0, lon1, lat1, cache, f"{tag}_lineaire", "BDTOPO_V3:construction_lineaire")
    surfaces = bdtopo_features(lon0, lat0, lon1, lat1, cache, f"{tag}_surfacique", "BDTOPO_V3:construction_surfacique")
    quays = []
    for feat in lines:
        if feat["properties"].get("nature") != "Quai":
            continue
        coords = [tuple(c) for c in feat["geometry"]["coordinates"]]
        tops = [c[2] for c in coords if len(c) > 2 and c[2] > -100]
        quays.append({"coords": coords, "tops": tops})
    all_tops = [z for q in quays for z in q["tops"]]
    top = float(np.median(all_tops)) if all_tops else 5.0
    for q in quays:
        fallback = float(np.median(q["tops"])) if q["tops"] else top
        q["coords"] = [(c[0], c[1], c[2] if len(c) > 2 and c[2] > -100 else fallback) for c in q["coords"]]
        a, b = q["coords"][0], q["coords"][-1]
        q["closed"] = len(q["coords"]) > 3 and abs(a[0] - b[0]) < 1e-7 and abs(a[1] - b[1]) < 1e-7
        del q["tops"]
    chimneys = []
    for feat in bdtopo_features(lon0, lat0, lon1, lat1, cache, f"{tag}_ponctuelle", "BDTOPO_V3:construction_ponctuelle"):
        if feat["properties"].get("nature") == "Cheminée":
            c = feat["geometry"]["coordinates"]
            if len(c) > 2 and c[2] > -100:
                chimneys.append(tuple(c[:3]))
    locks = []
    for feat in surfaces:
        if feat["properties"].get("nature") == "Ecluse":
            geom = feat["geometry"]
            polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
            for poly in polys:
                locks.append({"type": "Polygon", "coordinates": [[c[:2] for c in ring] for ring in poly]})
    query = (f"[out:json][timeout:120][bbox:{lat0},{lon0},{lat1},{lon1}];"
             "(way[\"waterway\"=\"lock_gate\"];way[\"bridge\"=\"movable\"];"
             "node[\"man_made\"=\"lighthouse\"];node[\"seamark:type\"~\"light_minor|light_major\"];);out tags geom;")
    with open(fetch_overpass(query, os.path.join(cache, f"{tag}_osm.json"), b'"elements"')) as f:
        elements = json.load(f)["elements"]
    gates, bridges, lights = [], [], []
    for e in elements:
        t = e.get("tags", {})
        if e["type"] == "way" and t.get("waterway") == "lock_gate":
            gates.append([(p["lon"], p["lat"]) for p in e["geometry"]])
        elif e["type"] == "way" and t.get("bridge") == "movable":
            bridges.append((t.get("name", ""), [(p["lon"], p["lat"]) for p in e["geometry"]]))
        elif e["type"] == "node" and t.get("seamark:light:colour") in ("red", "green"):
            lights.append((e["lon"], e["lat"], t["seamark:light:colour"]))
    landmarks = [f for f in bdtopo_features(lon0, lat0, lon1, lat1, cache, f"{tag}_batiment")
                 if f["properties"].get("cleabs") in LANDMARKS]
    print(f"[port] {len(quays)} quays ({sum(q['closed'] for q in quays)} solid), {len(locks)} locks, "
          f"{len(gates)} gates, {len(bridges)} bridges, {len(lights)} lights, {len(chimneys)} chimneys, "
          f"{len(landmarks)} landmarks, quay top {top:.1f} m")
    return {"quays": quays, "locks": locks, "gates": gates, "bridges": bridges, "lights": lights,
            "chimneys": chimneys, "landmarks": landmarks, "top": top}


class ObjBuilder:
    def __init__(self, lat0, lon0, tide_line=None):
        self.lat0, self.lon0 = lat0, lon0
        self.tide_line = tide_line
        self.m_lat = 111319.49
        self.m_lon = 111319.49 * math.cos(math.radians(lat0))
        self.lines = []
        self.nv = self.nvt = self.nvn = 0
        self.groups = {}

    def local(self, lon, lat, y):
        return np.array([(lon - self.lon0) * self.m_lon, y, -(lat - self.lat0) * self.m_lat])

    def polygon(self, pts, uvs, material, two_sided=True):
        pts = [np.asarray(p, dtype=float) for p in pts]
        n = np.cross(pts[1] - pts[0], pts[2] - pts[0])
        norm = np.linalg.norm(n)
        if norm < 1e-9:
            return
        n = n / norm
        sides = ((1.0, range(len(pts))), (-1.0, range(len(pts) - 1, -1, -1)))
        if not two_sided:
            sides = sides[:1] if n[1] >= 0 else sides[1:]
        for sign, order in sides:
            nn = n * sign
            side = facing(nn) if abs(nn[1]) < 0.3 else None
            idx = []
            for k in order:
                p, uv = pts[k], uvs[k]
                self.lines.append(f"v {p[0]:.3f} {p[1]:.3f} {p[2]:.3f}\nvt {uv[0]:.4f} {uv[1]:.4f}\n")
                self.nv += 1
                self.nvt += 1
                idx.append((self.nv, self.nvt))
            self.lines.append(f"vn {nn[0]:.4f} {nn[1]:.4f} {nn[2]:.4f}\n")
            self.nvn += 1
            face = "f " + " ".join(f"{v}/{t}/{self.nvn}" for v, t in idx) + "\n"
            self.groups.setdefault((material, side), []).append(face)

    def wall(self, a, b, bottom, top_a, top_b, material, scale=3.0):
        if material == "stone" and self.tide_line is not None:
            for limit, band in ((self.tide_line - TIDE_DAMP, "stone_wet"), (self.tide_line, "stone_damp")):
                if bottom < limit < min(top_a, top_b):
                    self.wall(a, b, bottom, limit, limit, band, scale)
                    bottom = limit
        length = float(np.linalg.norm(np.array([b[0] - a[0], b[2] - a[2]])))
        pts = [(a[0], bottom, a[2]), (b[0], bottom, b[2]), (b[0], top_b, b[2]), (a[0], top_a, a[2])]
        uvs = [(0, bottom / scale), (length / scale, bottom / scale), (length / scale, top_b / scale),
               (0, top_a / scale)]
        self.polygon(pts, uvs, material)

    def flat(self, pts, material, scale=4.0):
        self.polygon(pts, [(p[0] / scale, p[2] / scale) for p in pts], material)

    def box(self, a, b, width, bottom, top, material):
        d = np.array([b[0] - a[0], 0.0, b[2] - a[2]])
        length = np.linalg.norm(d)
        if length < 1e-6:
            return
        side = np.array([-d[2], 0.0, d[0]]) / length * width / 2.0
        corners = [a - side, b - side, b + side, a + side]
        for k in range(4):
            self.wall(corners[k], corners[(k + 1) % 4], bottom, top, top, material)
        self.flat([(c[0], top, c[2]) for c in corners], material)
        self.flat([(c[0], bottom, c[2]) for c in corners], material)

    def cylinder(self, centre, radius, bottom, top, material, segments=16):
        ring = [centre + np.array([radius * math.cos(2 * math.pi * k / segments), 0.0,
                                   radius * math.sin(2 * math.pi * k / segments)]) for k in range(segments)]
        for k in range(segments):
            self.wall(ring[k], ring[(k + 1) % segments], bottom, top, top, material, scale=2.0)
        self.flat([(c[0], top, c[2]) for c in ring], material)

    def cone(self, centre, radius_bottom, radius_top, bottom, top, material, segments=20):
        def ring(radius, y):
            return [centre + np.array([radius * math.cos(2 * math.pi * k / segments), y,
                                       radius * math.sin(2 * math.pi * k / segments)]) for k in range(segments)]
        low, high = ring(radius_bottom, bottom), ring(radius_top, top)
        step = 2 * math.pi * radius_bottom / segments / 2.0
        for k in range(segments):
            j = (k + 1) % segments
            self.polygon([low[k], low[j], high[j], high[k]],
                         [(k * step, bottom / 2.0), ((k + 1) * step, bottom / 2.0),
                          ((k + 1) * step, top / 2.0), (k * step, top / 2.0)], material)
        self.flat(high, material)

    def save(self, model_dir, tex_dir, tex_size, materials):
        os.makedirs(model_dir, exist_ok=True)
        with open(os.path.join(model_dir, "model.obj"), "w") as f:
            f.write("mtllib model.obj.mtl\n")
            f.writelines(self.lines)
            for (material, side), faces in self.groups.items():
                f.write(f"usemtl {material}_{'t' if side is None else side}\n")
                f.writelines(faces)
        with open(os.path.join(model_dir, "model.obj.mtl"), "w") as f:
            for material, side in self.groups:
                src, kd = materials[material]
                tex = bake_texture(tex_dir, tex_size, src, kd, shade=1.0 if side is None else SHADE[side])
                f.write(f"newmtl {material}_{'t' if side is None else side}\nKa 1.0 1.0 1.0\nKd 1.0 1.0 1.0\n"
                        f"Ks 0.0 0.0 0.0\nmap_Ka ../osm_textures/{tex}\nmap_Kd ../osm_textures/{tex}\n\n")
        with open(os.path.join(model_dir, "object.ini"), "w") as f:
            f.write('FileName="model.obj"\nScaleFactor=1.0\n')
        return sum(len(v) for v in self.groups.values())


def dem_sampler(grid, cache, tag):
    ds = gdal.Open(os.path.join(cache, f"{tag}_dem.tif"))
    a = ds.ReadAsArray().astype(np.float64)
    gt = ds.GetGeoTransform()

    def sample(lon, lat):
        c = int((lon - gt[0]) / gt[1])
        r = int((lat - gt[3]) / gt[5])
        if 0 <= r < a.shape[0] and 0 <= c < a.shape[1] and -50 < a[r, c] < 5000:
            return a[r, c]
        return -1e9
    return sample


def axis_crossings(ob, a, b, quays):
    length = float(np.linalg.norm(b - a))
    d = (b - a) / length
    axis = ogr.Geometry(ogr.wkbLineString)
    axis.AddPoint_2D(a[0], a[2])
    axis.AddPoint_2D(b[0], b[2])
    crossings = []
    for quay in quays:
        pts = [ob.local(lon, lat, z) for lon, lat, z in quay["coords"]]
        wall = ogr.Geometry(ogr.wkbLineString)
        for p in pts:
            wall.AddPoint_2D(p[0], p[2])
        hit = axis.Intersection(wall)
        for k in range(max(1, hit.GetGeometryCount())):
            pt = hit.GetGeometryRef(k) if hit.GetGeometryCount() else hit
            if pt.IsEmpty() or pt.GetGeometryName() != "POINT":
                continue
            s = (pt.GetX() - a[0]) * d[0] + (pt.GetY() - a[2]) * d[2]
            near = min(pts, key=lambda p: (p[0] - pt.GetX()) ** 2 + (p[2] - pt.GetY()) ** 2)
            crossings.append((s, near[1]))
    return crossings


def beam(ob, p, q, size, material):
    t = q - p
    length = float(np.linalg.norm(t))
    if length < 1e-6:
        return
    t = t / length
    up = np.array([0.0, 1.0, 0.0]) if abs(t[1]) < 0.9 else np.array([1.0, 0.0, 0.0])
    u = np.cross(t, up)
    u = u / np.linalg.norm(u) * size / 2.0
    w = np.cross(t, u)
    w = w / np.linalg.norm(w) * size / 2.0
    corners = [u + w, -u + w, -u - w, u - w]
    for k in range(4):
        c0, c1 = corners[k], corners[(k + 1) % 4]
        ob.polygon([p + c0, p + c1, q + c1, q + c0], [(0, 0), (size, 0), (size, length), (0, length)], material)
    ob.polygon([q + c for c in corners], [(0, 0), (1, 0), (1, 1), (0, 1)], material)
    ob.polygon([p + c for c in corners], [(0, 0), (1, 0), (1, 1), (0, 1)], material)


def bascule_bridge(ob, a, b, quays, top):
    if a[0] > b[0]:
        a, b = b, a
    crossings = axis_crossings(ob, a, b, quays)
    if len(crossings) < 2:
        return False
    length = float(np.linalg.norm(b - a))
    d = (b - a) / length
    n = np.array([-d[2], 0.0, d[0]])
    s0, z0 = min(crossings)
    s1, z1 = max(crossings)
    deck = max(z0, z1, top)
    hinge, tip = s0 + 0.5, length
    ob.box(a + d * hinge, b, 5.0, deck - 0.5, deck, "asphalt")
    up = np.array([0.0, 1.0, 0.0])
    panels = max(2, round((tip - hinge) / 3.5))

    def height(s):
        return 7.0 - 4.5 * (s - hinge) / (tip - hinge)

    for sign in (1.0, -1.0):
        ob.box(a + d * hinge + n * sign * 2.65, b + n * sign * 2.65, 0.15, deck - 1.0, deck + 0.2, "white_steel")
        side = n * sign * 2.8
        nodes = [hinge + (tip - hinge) * k / panels for k in range(panels + 1)]
        low = [a + d * s + side + up * (deck + 0.2) for s in nodes]
        high = [a + d * s + side + up * (deck + height(s)) for s in nodes]
        beam(ob, low[0], low[-1], 0.35, "sage")
        beam(ob, high[0], high[-1], 0.4, "sage")
        for k in range(panels + 1):
            beam(ob, low[k], high[k], 0.3, "sage")
        for k in range(panels):
            if k % 2:
                beam(ob, low[k], high[k + 1], 0.25, "sage")
            else:
                beam(ob, high[k], low[k + 1], 0.25, "sage")
        foot = [a + d * s + side for s in (hinge - 4.5, hinge)]
        for f in foot:
            beam(ob, f + up * (deck - 1.0), f + up * (deck + 9.5), 0.8, "sage")
        beam(ob, foot[0] + up * (deck + 9.5), foot[1] + up * (deck + 9.5), 0.6, "sage")
        beam(ob, foot[1] + up * (deck + 9.5), high[2], 0.35, "sage")
        beam(ob, foot[0] + up * (deck + 9.5), high[1], 0.35, "sage")
    for k in range(panels + 1):
        s = hinge + (tip - hinge) * k / panels
        if height(s) >= 5.4:
            c = a + d * s + up * (deck + height(s))
            beam(ob, c + n * 2.8, c - n * 2.8, 0.3, "sage")
    for s in (hinge - 4.5, hinge):
        c = a + d * s + up * (deck + 9.5)
        beam(ob, c + n * 2.8, c - n * 2.8, 0.6, "sage")
    ob.box(a + d * (hinge - 4.3), a + d * (hinge - 0.2), 5.2, deck + 5.4, deck + 9.2, "white")
    ob.box(a + d * (hinge - 3.8), a + d * (hinge - 0.7), 4.0, deck + 9.2, deck + 9.9, "steel")
    return True


def swing_bridge(ob, a, b, quays, top, dem):
    length = float(np.linalg.norm(b - a))
    d = (b - a) / length
    n = np.array([-d[2], 0.0, d[0]])
    axis = ogr.Geometry(ogr.wkbLineString)
    axis.AddPoint_2D(a[0], a[2])
    axis.AddPoint_2D(b[0], b[2])
    crossings = []
    for quay in quays:
        pts = [ob.local(lon, lat, z) for lon, lat, z in quay["coords"]]
        wall = ogr.Geometry(ogr.wkbLineString)
        for p in pts:
            wall.AddPoint_2D(p[0], p[2])
        hit = axis.Intersection(wall)
        for k in range(max(1, hit.GetGeometryCount())):
            pt = hit.GetGeometryRef(k) if hit.GetGeometryCount() else hit
            if pt.IsEmpty() or pt.GetGeometryName() != "POINT":
                continue
            s = (pt.GetX() - a[0]) * d[0] + (pt.GetY() - a[2]) * d[2]
            near = min(pts, key=lambda p: (p[0] - pt.GetX()) ** 2 + (p[2] - pt.GetY()) ** 2)
            crossings.append((s, near[1]))
    if len(crossings) < 2:
        return False
    s0, z0 = min(crossings)
    s1, z1 = max(crossings)
    deck = max(z0, z1, top)
    mid = (s0 + s1) / 2.0
    for start, end, pivot in ((0.0, mid - 0.05, s0 - 1.0), (mid + 0.05, length, s1 + 1.0)):
        p, q = a + d * start, a + d * end
        ob.box(p, q, 4.0, deck - 0.4, deck, "asphalt")
        for sign in (1.0, -1.0):
            off = n * sign * 2.125
            ob.box(p + off, q + off, 0.25, deck - 0.9, deck + 1.5, "blue")
            ob.box(p + off, q + off, 0.4, deck + 1.5, deck + 1.6, "white_steel")
            ribs = max(1, int((end - start) / 2.5))
            for k in range(ribs + 1):
                for face in (2.3, 1.95):
                    c = p + (q - p) * k / ribs + n * sign * face
                    ob.box(c - d * 0.12, c + d * 0.12, 0.1, deck - 0.9, deck + 1.5, "rust_red")
            ob.box(p + n * sign * 1.5, q + n * sign * 1.5, 0.8, deck, deck + 0.06, "white_steel")
            tail = a + d * (start if start == 0.0 else end) + n * sign * 1.4
            ob.box(tail - d * 0.7, tail + d * 0.7, 1.0, deck, deck + 1.6, "orange")
        centre = a + d * pivot
        ob.cylinder(centre, 1.5, deck - 1.6, deck - 0.9, "steel")
        radius = pivot if start == 0.0 else length - pivot
        outward = -d if start == 0.0 else d
        lon = ob.lon0 + centre[0] / ob.m_lon
        lat = ob.lat0 - centre[2] / ob.m_lat
        ground = dem(lon, lat)
        y = (ground if ground > -1e8 else deck) + 0.05
        segments = 48
        for k in range(segments):
            t0, t1 = 2 * math.pi * k / segments, 2 * math.pi * (k + 1) / segments
            tm = (t0 + t1) / 2.0
            if math.cos(tm) * outward[0] + math.sin(tm) * outward[2] < 0.0:
                continue
            ring = [centre + np.array([r * math.cos(t), 0.0, r * math.sin(t)])
                    for r, t in ((radius - 0.4, t0), (radius, t0), (radius, t1), (radius - 0.4, t1))]
            ob.flat([(c[0], y, c[2]) for c in ring], "asphalt")
    return True


def triple_gable(ob, ring, props, dem, bays=3):
    pts = [ob.local(c[0], c[1], 0.0) for c in ring]
    poly_ring = ogr.Geometry(ogr.wkbLinearRing)
    for p in pts:
        poly_ring.AddPoint_2D(p[0], p[2])
    poly_ring.CloseRings()
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(poly_ring)
    hull_poly = poly.ConvexHull()
    hull = hull_poly.GetGeometryRef(0)
    hull_pts = [np.array([hull.GetX(k), hull.GetY(k)]) for k in range(hull.GetPointCount())]
    xy = np.array([[p[0], p[2]] for p in pts])
    best = None
    for k in range(len(hull_pts) - 1):
        e = hull_pts[k + 1] - hull_pts[k]
        if np.linalg.norm(e) < 1e-6:
            continue
        e = e / np.linalg.norm(e)
        f = np.array([-e[1], e[0]])
        area = np.ptp(xy @ e) * np.ptp(xy @ f)
        if best is None or area < best[0]:
            best = (area, e, f)
    eu = best[1] if abs(best[1][0]) >= abs(best[2][0]) else best[2]
    eu = eu if eu[0] >= 0 else -eu
    ev = np.array([-eu[1], eu[0]])
    us, vs = xy @ eu, xy @ ev
    v0, v1 = float(vs.min()), float(vs.max())
    south = us[vs > v1 - 1.5]
    u0, u1 = float(south.min()), float(south.max())

    def P(u, v, y):
        return np.array([eu[0] * u + ev[0] * v, y, eu[1] * u + ev[1] * v])

    centre = poly.Centroid()
    ground = dem(ob.lon0 + centre.GetX() / ob.m_lon, ob.lat0 - centre.GetY() / ob.m_lat)
    if ground < -1e8:
        ground = props.get("altitude_minimale_sol") or 0.0
    wall = props.get("hauteur") or 9.0
    roof = max(2.0, (props.get("altitude_maximale_toit") or 0.0) - (props.get("altitude_minimale_sol") or 0.0) - wall)
    base, eave = ground - 1.0, ground + wall
    ridge = eave + roof
    corners = [P(u0, v1, 0.0), P(u1, v1, 0.0), P(u1, v0, 0.0), P(u0, v0, 0.0)]
    for k in range(4):
        a, b = corners[k], corners[(k + 1) % 4]
        ob.wall(a, b, base, ground + 0.8, ground + 0.8, "brick")
        ob.wall(a, b, ground + 0.8, eave - 0.6, eave - 0.6, "ashlar")
        ob.wall(a, b, eave - 0.6, eave, eave, "brick")
    bay = (u1 - u0) / bays
    slope = roof / (bay / 2.0)

    def arc(cu, cy, r, v, start=0.0, stop=math.pi, n=12):
        return [P(cu + r * math.cos(start + (stop - start) * k / n), v, cy + r * math.sin(start + (stop - start) * k / n))
                for k in range(n + 1)]

    def band(cu, cy, r0, r1, v, material, n=12):
        inner, outer = arc(cu, cy, r0, v, n=n), arc(cu, cy, r1, v, n=n)
        for k in range(n):
            ob.polygon([inner[k], outer[k], outer[k + 1], inner[k + 1]], [(0, 0), (1, 0), (1, 1), (0, 1)], material)

    def arched(cu, sill, spring, half, v, material):
        pts = [P(cu - half, v, sill), P(cu + half, v, sill)] + arc(cu, spring, half, v)
        ob.polygon(pts, [(p[0] / 2.0, p[1] / 2.0) for p in pts], material)

    for i in range(bays):
        uL, uR = u0 + i * bay, u0 + (i + 1) * bay
        uM = (uL + uR) / 2.0
        for ua, outer in ((uL, i == 0), (uR, i == bays - 1)):
            oh = 0.4 if outer else 0.0
            ue = ua - oh if ua == uL else ua + oh
            ye = eave - oh * slope
            run = math.hypot(abs(uM - ue), ridge - ye)
            quad = [P(ue, v0 - 0.3, ye), P(ue, v1 + 0.3, ye), P(uM, v1 + 0.3, ridge), P(uM, v0 - 0.3, ridge)]
            ob.polygon(quad, [(v0 / 1.2, 0.0), (v1 / 1.2, 0.0), (v1 / 1.2, run / 1.2), (v0 / 1.2, run / 1.2)], "slate")
        for v, s in ((v1, 1.0), (v0, -1.0)):
            tri = [P(uL, v, eave), P(uR, v, eave), P(uM, v, ridge)]
            ob.polygon(tri, [(0, eave / 3.0), (bay / 3.0, eave / 3.0), (bay / 6.0, ridge / 3.0)], "ashlar")
            vo, vi = v + s * 0.35, v - s * 0.1
            for ua in (uL, uR):
                ob.polygon([P(ua, vo, eave), P(uM, vo, ridge), P(uM, vo, ridge + 0.3), P(ua, vo, eave + 0.3)],
                           [(0, 0), (1, 0), (1, 0.1), (0, 0.1)], "coping")
                ob.polygon([P(ua, vo, eave + 0.3), P(uM, vo, ridge + 0.3), P(uM, vi, ridge + 0.3), P(ua, vi, eave + 0.3)],
                           [(0, 0), (1, 0), (1, 0.1), (0, 0.1)], "coping")
            band(uM, eave - 0.4, 1.9, 2.4, v + s * 0.04, "brick")
            lunette = arc(uM, eave - 0.4, 1.9, v + s * 0.06)
            ob.polygon(lunette, [(p[0] / 2.0, p[1] / 2.0) for p in lunette], "glass")
            if s < 0:
                continue
            for k in range(3):
                cu = uL + bay * (k + 1) / 4.0
                arched(cu, ground + 0.75, ground + 3.2, 0.9, v + 0.04, "brick")
                arched(cu, ground + 1.0, ground + 3.2, 0.65, v + 0.06, "glass")
    for u in [u0 + bay * k for k in range(bays + 1)]:
        ob.box(P(u - 0.35, v1 + 0.12, 0.0), P(u + 0.35, v1 + 0.12, 0.0), 0.24, base, eave, "brick")
    for u, s in ((u0, -1.0), (u1, 1.0)):
        count = max(1, int((v1 - v0 - 4.0) / 4.0))
        for k in range(count):
            v = v0 + 2.0 + (v1 - v0 - 4.0) * (k + 0.5) / count
            for bottom, top in ((ground + 1.2, ground + 3.4), (ground + 5.0, ground + 7.2)):
                uo = u + s * 0.06
                ob.polygon([P(uo, v - 0.6, bottom), P(uo, v + 0.6, bottom), P(uo, v + 0.6, top), P(uo, v - 0.6, top)],
                           [(0, 0), (1, 0), (1, 1), (0, 1)], "glass")
    main = ogr.Geometry(ogr.wkbLinearRing)
    for c in corners + corners[:1]:
        main.AddPoint_2D(c[0], c[2])
    main_poly = ogr.Geometry(ogr.wkbPolygon)
    main_poly.AddGeometry(main)
    rest = poly.Difference(main_poly)
    parts = [rest.GetGeometryRef(k) for k in range(rest.GetGeometryCount())] if rest.GetGeometryName() == "MULTIPOLYGON" else [rest]
    for part in parts:
        if part is None or part.IsEmpty() or part.GetArea() < 4.0:
            continue
        r = part.GetGeometryRef(0)
        rp = [np.array([r.GetX(k), 0.0, r.GetY(k)]) for k in range(r.GetPointCount())]
        top = ground + 6.0
        for k in range(len(rp) - 1):
            ob.wall(rp[k], rp[k + 1], base, top, top, "ashlar")
        tris = part.DelaunayTriangulation()
        for t in range(tris.GetGeometryCount()):
            tri = tris.GetGeometryRef(t)
            if part.Contains(tri.Centroid()):
                tr = tri.GetGeometryRef(0)
                ob.flat([(tr.GetX(k), top, tr.GetY(k)) for k in range(3)], "coping")


def ogr_rings(geom):
    if geom is None or geom.IsEmpty():
        return []
    polys = [geom.GetGeometryRef(k) for k in range(geom.GetGeometryCount())] \
        if geom.GetGeometryName() == "MULTIPOLYGON" else [geom]
    return [(p, [np.array([p.GetGeometryRef(0).GetX(k), 0.0, p.GetGeometryRef(0).GetY(k)])
                 for k in range(p.GetGeometryRef(0).GetPointCount())]) for p in polys if p.GetArea() > 1.0]


def slab_tower(ob, ring, props, dem):
    pts = [ob.local(c[0], c[1], 0.0) for c in ring]
    outline = ogr.Geometry(ogr.wkbLinearRing)
    for p in pts:
        outline.AddPoint_2D(p[0], p[2])
    outline.CloseRings()
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(outline)
    poly = poly.Buffer(0)
    centre = poly.Centroid()
    ground = dem(ob.lon0 + centre.GetX() / ob.m_lon, ob.lat0 - centre.GetY() / ob.m_lat)
    if ground < -1e8:
        ground = props.get("altitude_minimale_sol") or 0.0
    height = props.get("hauteur") or 25.0
    floors = int(props.get("nombre_d_etages") or round(height / 2.9))
    storey = height / floors
    eave = ground + height
    white = props.get("cleabs") in WHITE_TOWERS
    skin = "ochre"
    attic = not white and (props.get("altitude_maximale_toit") or 0.0) - (props.get("altitude_minimale_sol") or 0.0) > height + 4.0

    def faces(geom, bottom, top, material, decorate):
        for part in polygons_of(geom):
            r = part.GetGeometryRef(0)
            rp = [np.array([r.GetX(k), 0.0, r.GetY(k)]) for k in range(r.GetPointCount())]
            for a, b in zip(rp[:-1], rp[1:]):
                ob.wall(a, b, bottom, top, top, material)
                length = float(np.linalg.norm(b - a))
                if length < 1.5:
                    continue
                d = (b - a) / length
                n2 = np.array([-d[2], d[0]])
                mid = (np.array([a[0], a[2]]) + np.array([b[0], b[2]])) / 2.0
                if part.Contains(ogr.CreateGeometryFromWkt(f"POINT({mid[0] + n2[0] * 0.3} {mid[1] + n2[1] * 0.3})")):
                    n2 = -n2
                n = np.array([n2[0], 0.0, n2[1]])
                decorate(a, b, d, n, length)
            tris = part.DelaunayTriangulation()
            for t in range(tris.GetGeometryCount()):
                tri = tris.GetGeometryRef(t)
                if part.Contains(tri.Centroid()):
                    tr = tri.GetGeometryRef(0)
                    ob.flat([(tr.GetX(k), top, tr.GetY(k)) for k in range(3)], "roof_flat")

    def quad(a, b, y0, y1, material):
        ob.polygon([a + np.array([0, y0, 0]), b + np.array([0, y0, 0]), b + np.array([0, y1, 0]),
                    a + np.array([0, y1, 0])], [(0, 0), (1, 0), (1, 1), (0, 1)], material)

    def facade(a, b, d, n, length):
        balcony = n[0] > 0.5 and length > 8.0
        for f in range(floors):
            y = ground + f * storey
            ob.box(a + n * 0.1, b + n * 0.1, 0.22, y + storey - 0.22, y + storey, "band_white")
            if balcony and f > 0:
                ob.box(a + n * 0.7, b + n * 0.7, 1.4, y, y + 0.18, "band_white")
                quad(a + n * 1.4, b + n * 1.4, y + 0.18, y + 1.05, "band_white")
                quad(a + n * 0.05, b + n * 0.05, y + 0.35, y + storey - 0.35, "glass")
                continue
            count = max(1, int(length / 3.0))
            half = min(0.65, length / count * 0.3)
            for k in range(count):
                c = a + d * length * (k + 0.5) / count + n * 0.05
                quad(c - d * half, c + d * half, y + 0.75, y + min(storey - 0.35, 2.1), "glass")

    if white:
        split = ground + storey * (floors - 2)
        faces(poly, ground - 1.0, split, skin, facade)
        faces(poly, split, eave, "render_white", lambda *a: None)
    else:
        faces(poly, ground - 1.0, eave, skin, facade)
    parapet = poly.Buffer(0.15)
    for part in polygons_of(parapet):
        r = part.GetGeometryRef(0)
        rp = [np.array([r.GetX(k), 0.0, r.GetY(k)]) for k in range(r.GetPointCount())]
        for a, b in zip(rp[:-1], rp[1:]):
            ob.wall(a, b, eave, eave + 0.8, eave + 0.8, "band_white")
    if attic:
        upper = poly.Buffer(-3.0)

        def glazed(a, b, d, n, length):
            quad(a + n * 0.05, b + n * 0.05, eave + 0.4, eave + storey - 0.3, "glazing")

        faces(upper, eave, eave + storey + 0.3, "render_white", glazed)


def streamline(ob, ring, props, dem, split=0.42, setback=1.0):
    pts = [ob.local(c[0], c[1], 0.0) for c in ring]
    poly_ring = ogr.Geometry(ogr.wkbLinearRing)
    for p in pts:
        poly_ring.AddPoint_2D(p[0], p[2])
    poly_ring.CloseRings()
    poly = ogr.Geometry(ogr.wkbPolygon)
    poly.AddGeometry(poly_ring)
    xy = np.array([[p[0], p[2]] for p in pts])
    centred = xy - xy.mean(axis=0)
    axis = np.linalg.svd(centred, full_matrices=False)[2][0]
    axis = axis if axis[0] >= 0 else -axis
    us = centred @ axis
    cut = float(us.min() + (us.max() - us.min()) * split)
    side = np.array([-axis[1], axis[0]])

    def half(lo, hi):
        box = ogr.Geometry(ogr.wkbLinearRing)
        for u, w in ((lo, -100.0), (hi, -100.0), (hi, 100.0), (lo, 100.0), (lo, -100.0)):
            c = xy.mean(axis=0) + axis * u + side * w
            box.AddPoint_2D(float(c[0]), float(c[1]))
        clip = ogr.Geometry(ogr.wkbPolygon)
        clip.AddGeometry(box)
        return poly.Intersection(clip)

    centre = poly.Centroid()
    ground = dem(ob.lon0 + centre.GetX() / ob.m_lon, ob.lat0 - centre.GetY() / ob.m_lat)
    if ground < -1e8:
        ground = props.get("altitude_minimale_sol") or 0.0
    wing = props.get("hauteur") or 8.6
    summit = max(wing + 3.0, (props.get("altitude_maximale_toit") or 0.0) - (props.get("altitude_minimale_sol") or 0.0))
    block = wing + 1.0
    base = ground - 1.0

    def outward(part, a, b):
        d = np.array([b[0] - a[0], b[2] - a[2]])
        n = np.array([d[1], -d[0]]) / max(np.linalg.norm(d), 1e-9)
        mid = (np.array([a[0], a[2]]) + np.array([b[0], b[2]])) / 2.0
        probe = ogr.CreateGeometryFromWkt(f"POINT({mid[0] + n[0] * 0.2} {mid[1] + n[1] * 0.2})")
        return -n if part.Contains(probe) else n

    def roof(part, y, material):
        tris = part.DelaunayTriangulation()
        for t in range(tris.GetGeometryCount()):
            tri = tris.GetGeometryRef(t)
            if part.Contains(tri.Centroid()):
                tr = tri.GetGeometryRef(0)
                ob.flat([(tr.GetX(k), y, tr.GetY(k)) for k in range(3)], material)

    def windows(part, rp, rows, height, width, material, gap=2.6):
        for k in range(len(rp) - 1):
            a, b = rp[k], rp[k + 1]
            length = float(np.linalg.norm(b - a))
            if length < 0.8:
                continue
            n = outward(part, a, b)
            off = np.array([n[0], 0.0, n[1]]) * 0.06
            d = (b - a) / length
            count = max(1, round(length / gap))
            w = min(width, length / count * 0.8) / 2.0
            for j in range(count):
                c = a + d * length * (j + 0.5) / count + off
                for y in rows:
                    ob.polygon([c - d * w + np.array([0, y, 0]), c + d * w + np.array([0, y, 0]),
                                c + d * w + np.array([0, y + height, 0]), c - d * w + np.array([0, y + height, 0])],
                               [(0, 0), (1, 0), (1, 1), (0, 1)], material)

    for part_geom, top in ((half(-1e3, cut), wing), (half(cut, 1e3), block)):
        for part, rp in ogr_rings(part_geom):
            for k in range(len(rp) - 1):
                ob.wall(rp[k], rp[k + 1], base, ground + top + 0.8, ground + top + 0.8, "render")
            roof(part, ground + top, "roof_flat")
            windows(part, rp, [ground + 1.0 + 3.0 * f for f in range(3)], 1.5, 1.4, "glass")
    upper = half(cut, 1e3).Buffer(-setback, 4)
    for part, rp in ogr_rings(upper):
        for k in range(len(rp) - 1):
            ob.wall(rp[k], rp[k + 1], ground + block, ground + summit - 0.3, ground + summit - 0.3, "cladding")
        windows(part, rp, [ground + block + 0.6], 1.4, 2.2, "glazing", gap=2.4)
    slab = upper.Buffer(0.35, 4)
    for part, rp in ogr_rings(slab):
        for k in range(len(rp) - 1):
            ob.wall(rp[k], rp[k + 1], ground + summit - 0.3, ground + summit, ground + summit, "coping")
        roof(part, ground + summit, "roof_flat")


def build_port_objects(out, port, args):
    land_dir = os.path.join(out, "models", "LandObject")
    tex_dir = os.path.join(land_dir, "osm_textures")
    os.makedirs(tex_dir, exist_ok=True)
    for d in os.listdir(land_dir):
        if d.startswith("port_"):
            shutil.rmtree(os.path.join(land_dir, d))
    textures = os.path.join(args.osm2world, "textures", "cc0textures")
    materials = {
        "stone": (os.path.join(textures, "Bricks008", "Bricks008_Color.jpg"), (0.57, 0.55, 0.50)),
        "stone_damp": (os.path.join(textures, "Bricks008", "Bricks008_Color.jpg"), (0.43, 0.42, 0.37)),
        "stone_wet": (os.path.join(textures, "Bricks008", "Bricks008_Color.jpg"), (0.26, 0.27, 0.21)),
        "rubber": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.05, 0.05, 0.05)),
        "iron": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.10, 0.10, 0.11)),
        "brick": (os.path.join(textures, "Bricks029", "Bricks029_Color.jpg"), (0.38, 0.28, 0.27)),
        "brick_dark": (os.path.join(textures, "Bricks029", "Bricks029_Color.jpg"), (0.20, 0.14, 0.13)),
        "deck": (os.path.join(textures, "Concrete034", "Concrete034_Color.jpg"), (0.40, 0.39, 0.37)),
        "steel": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.22, 0.22, 0.24)),
        "blue": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.24, 0.46, 0.68)),
        "rust_red": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.62, 0.22, 0.12)),
        "orange": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.85, 0.38, 0.08)),
        "white_steel": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.62, 0.63, 0.65)),
        "asphalt": (os.path.join(textures, "Concrete034", "Concrete034_Color.jpg"), (0.18, 0.18, 0.19)),
        "sage": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.42, 0.50, 0.44)),
        "grating": (os.path.join(textures, "Metal002", "Metal002_Color.jpg"), (0.36, 0.36, 0.38)),
        "white": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.5, 0.5, 0.5)),
        "red": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.45, 0.05, 0.05)),
        "green": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.05, 0.32, 0.15)),
        "ashlar": (os.path.join(textures, "Bricks008", "Bricks008_Color.jpg"), (0.52, 0.47, 0.40)),
        "coping": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.55, 0.53, 0.50)),
        "glass": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.07, 0.08, 0.09)),
        "slate": (os.path.join(textures, "RoofingTiles003", "RoofingTiles003_Color.jpg"), (0.5, 0.5, 0.5)),
        "render": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.47, 0.41, 0.40)),
        "cladding": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.13, 0.13, 0.14)),
        "glazing": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.30, 0.33, 0.37)),
        "roof_flat": (os.path.join(textures, "Concrete034", "Concrete034_Color.jpg"), (0.20, 0.20, 0.21)),
        "ochre": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.45, 0.39, 0.27)),
        "band_white": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.58, 0.58, 0.56)),
        "render_white": (os.path.join(textures, "Plaster002", "Plaster002_Color.jpg"), (0.55, 0.55, 0.53)),
    }
    detail = Grid(*args.detail, args.detail_size)
    dem = dem_sampler(detail, args.cache, "detail")
    bottom = -args.fill_depth
    tg = port.get("town")
    top = port["top"]
    entries = []
    faces = 0

    def finish(builder, name, radar):
        nonlocal faces
        n = builder.save(os.path.join(land_dir, name), tex_dir, args.building_texture, materials)
        if not n:
            shutil.rmtree(os.path.join(land_dir, name))
        else:
            faces += n
            entries.append({"Type": name, "Lat": builder.lat0, "Long": builder.lon0, "HeightCorrection": 0,
                            "Rotation": 180, "Absolute": 1, "Collision": 1, "Radar": 1 if radar else 0})

    def furniture(ob, a, b, water, deck, run):
        seg = float(np.linalg.norm(b - a))
        if seg < 0.5:
            return run
        d = (b - a) / seg
        pos = (-run) % 7.0
        while pos < seg:
            c = a + d * pos
            lo, hi = max(0.0, pos - 1.5), min(seg, pos + 1.5)
            if hi - lo > 1.0:
                ob.box(a + d * lo + water * 0.22, a + d * hi + water * 0.22, 0.38, deck - 1.7, deck - 1.2, "rubber")
            if int(round((run + pos) / 7.0)) % 3 == 0:
                ob.cylinder(c - water * 0.9, 0.22, deck - 0.1, deck + 0.55, "iron", segments=8)
            pos += 7.0
        return run + seg

    for i, quay in enumerate(port["quays"]):
        coords = quay["coords"]
        lat0 = float(np.mean([c[1] for c in coords]))
        lon0 = float(np.mean([c[0] for c in coords]))
        ob = ObjBuilder(lat0, lon0, args.tide_line)
        pts = [ob.local(lon, lat, 0.0) for lon, lat, _ in coords]
        zs = [z for _, _, z in coords]
        if quay["closed"]:
            for k in range(len(pts) - 1):
                ob.wall(pts[k], pts[k + 1], bottom, zs[k], zs[k + 1], "stone")
            ring = ogr.Geometry(ogr.wkbLinearRing)
            for p in pts:
                ring.AddPoint_2D(p[0], p[2])
            poly = ogr.Geometry(ogr.wkbPolygon)
            poly.AddGeometry(ring)
            run = 0.0
            for k in range(len(pts) - 1):
                a, b = pts[k], pts[k + 1]
                dd = np.array([b[0] - a[0], b[2] - a[2]])
                if np.linalg.norm(dd) < 0.5:
                    continue
                nrm = np.array([-dd[1], dd[0]]) / np.linalg.norm(dd)
                mid = (np.array([a[0], a[2]]) + np.array([b[0], b[2]])) / 2.0 + nrm * 0.5
                if poly.Contains(ogr.CreateGeometryFromWkt(f"POINT({mid[0]} {mid[1]})")):
                    nrm = -nrm
                run = furniture(ob, a, b, np.array([nrm[0], 0.0, nrm[1]]), (zs[k] + zs[k + 1]) / 2.0, run)
            cap = float(np.median(zs))
            tris = poly.DelaunayTriangulation()
            for t in range(tris.GetGeometryCount()):
                tri = tris.GetGeometryRef(t)
                if poly.Contains(tri.Centroid()):
                    r = tri.GetGeometryRef(0)
                    ob.flat([(r.GetX(k), cap, r.GetY(k)) for k in range(3)], "deck")
        else:
            land_side = []
            for k in range(len(pts) - 1):
                a, b = pts[k], pts[k + 1]
                d = np.array([b[0] - a[0], b[2] - a[2]])
                length = np.linalg.norm(d)
                if length < 0.5:
                    land_side.append(None)
                    continue
                normal = np.array([-d[1], d[0]]) / length
                mid = (a + b) / 2.0
                probe = []
                for s in (1.0, -1.0):
                    x, z = mid[0] + s * 6.0 * normal[0], mid[2] + s * 6.0 * normal[1]
                    probe.append(dem(ob.lon0 + x / ob.m_lon, ob.lat0 - z / ob.m_lat))
                if max(probe) < min(zs[k], zs[k + 1]) - 1.5 or abs(probe[0] - probe[1]) < 0.5:
                    land_side.append(None)
                    continue
                s = 1.0 if probe[0] > probe[1] else -1.0
                land_side.append(np.array([s * normal[0], 0.0, s * normal[1]]))
            if any(side is not None for side in land_side):
                run = 0.0
                for k in range(len(pts) - 1):
                    a, b = pts[k], pts[k + 1]
                    ob.wall(a, b, bottom, zs[k], zs[k + 1], "stone")
                    if land_side[k] is None:
                        continue
                    run = furniture(ob, a, b, -land_side[k], (zs[k] + zs[k + 1]) / 2.0, run)
                    if tg is not None and tg.land.Distance(ogr.CreateGeometryFromWkt(
                            "POINT({} {})".format(*tg.xy(ob.lon0 + (a[0] + b[0]) / 2.0 / ob.m_lon,
                                                         ob.lat0 - (a[2] + b[2]) / 2.0 / ob.m_lat)))) < 3.0:
                        continue
                    off = land_side[k] * args.deck_width
                    deck = (zs[k] + zs[k + 1]) / 2.0
                    ob.flat([(a[0], deck, a[2]), (b[0], deck, b[2]), (b[0] + off[0], deck, b[2] + off[2]),
                             (a[0] + off[0], deck, a[2] + off[2])], "deck")
            else:
                for k in range(len(pts) - 1):
                    a, b = pts[k], pts[k + 1]
                    deck = (zs[k] + zs[k + 1]) / 2.0
                    ob.box(a, b, args.pier_width, deck - 0.6, deck, "deck")
                    d = b - a
                    length = float(np.linalg.norm(d))
                    if length < 0.5:
                        continue
                    d = d / length
                    count = max(1, int(length / 8.0))
                    for j in range(count + 1):
                        c = a + (b - a) * j / count
                        ob.box(c - d * 0.3, c + d * 0.3, 0.6, bottom, deck - 0.6, "stone")
        finish(ob, f"port_q{i}", True)

    ends = [(g[0], g[-1]) for g in port["gates"]]
    for i, gate in enumerate(port["gates"]):
        ob = ObjBuilder(float(np.mean([p[1] for p in gate])), float(np.mean([p[0] for p in gate])))
        pts = [ob.local(lon, lat, 0.0) for lon, lat in gate]
        walk = top - 0.5
        up = np.array([0.0, 1.0, 0.0])
        for k in range(len(pts) - 1):
            a, b = pts[k], pts[k + 1]
            seg = float(np.linalg.norm(b - a))
            if seg < 0.3:
                continue
            d = (b - a) / seg
            n = np.array([-d[2], 0.0, d[0]])
            ob.box(a, b, 0.9, bottom, walk - 0.1, "steel")
            ob.box(a, b, 1.6, walk - 0.1, walk, "grating")
            for side in (0.75, -0.75):
                posts = max(1, int(seg / 1.5))
                for j in range(posts + 1):
                    c = a + (b - a) * j / posts + n * side
                    beam(ob, c + up * walk, c + up * (walk + 1.1), 0.06, "white_steel")
                for h in (0.55, 1.1):
                    beam(ob, a + n * side + up * (walk + h), b + n * side + up * (walk + h), 0.06, "white_steel")
        others = [e for j, pair in enumerate(ends) if j != i for e in pair]

        def gap(p):
            return min([math.hypot((p[0] - q[0]) * ob.m_lon, (p[1] - q[1]) * ob.m_lat) for q in others] + [1e9])

        if others and min(gap(gate[0]), gap(gate[-1])) < 3.0 and len(pts) >= 2:
            heel, toe = (pts[-1], pts[0]) if gap(gate[0]) < gap(gate[-1]) else (pts[0], pts[-1])
            along = (heel - toe) / max(float(np.linalg.norm(heel - toe)), 1e-6)
            grip = heel - along * float(np.linalg.norm(heel - toe)) * 0.35
            anchor = heel + along * 5.5
            beam(ob, grip + up * (walk + 0.3), anchor + up * (top + 0.5), 0.5, "white")
            ob.box(anchor - along * 0.8, anchor + along * 0.8, 1.2, top, top + 0.9, "white")
        finish(ob, f"port_g{i}", True)

    for i, (name, line) in enumerate(port["bridges"]):
        ob = ObjBuilder(float(np.mean([p[1] for p in line])), float(np.mean([p[0] for p in line])))
        a, b = ob.local(line[0][0], line[0][1], 0.0), ob.local(line[-1][0], line[-1][1], 0.0)
        d = (b - a) / max(np.linalg.norm(b - a), 1e-6)
        if "sud" in name.lower() and swing_bridge(ob, a, b, port["quays"], top, dem):
            finish(ob, f"port_b{i}", False)
            continue
        if "basculant" in name.lower() and bascule_bridge(ob, a, b, port["quays"], top):
            finish(ob, f"port_b{i}", False)
            continue
        a, b = a - d * 3.0, b + d * 3.0
        colour = "steel"
        ob.box(a, b, 4.0, top, top + 0.8, colour)
        side = np.array([-d[2], 0.0, d[0]]) * 1.85
        ob.box(a + side, b + side, 0.3, top + 0.8, top + 2.6, colour)
        ob.box(a - side, b - side, 0.3, top + 0.8, top + 2.6, colour)
        finish(ob, f"port_b{i}", False)

    for i, (lon, lat, colour) in enumerate(port["lights"]):
        ob = ObjBuilder(lat, lon)
        around = [dem(lon + dx / ob.m_lon, lat + dz / ob.m_lat) for dx in (-6, 0, 6) for dz in (-6, 0, 6)]
        base = max([z for z in around if z > -1e8] + [top])
        centre = ob.local(lon, lat, 0.0)
        ob.cylinder(centre, 1.3, base, base + 8.0, "white")
        ob.cylinder(centre, 1.0, base + 8.0, base + 9.5, colour)
        finish(ob, f"port_l{i}", True)

    for i, (lon, lat, summit) in enumerate(port["chimneys"]):
        ob = ObjBuilder(lat, lon)
        base = dem(lon, lat)
        if base < -1e8 or summit - base < 5.0:
            continue
        height = summit - base
        bottom_radius = max(1.0, height * 0.05)
        centre = ob.local(lon, lat, 0.0)
        ob.cone(centre, bottom_radius, bottom_radius * 0.7, base - 1.0, summit - 1.5, "brick")
        ob.cone(centre, bottom_radius * 0.8, bottom_radius * 0.8, summit - 1.5, summit, "brick_dark")
        finish(ob, f"port_c{i}", True)

    for i, feat in enumerate(port.get("landmarks", [])):
        geom = feat["geometry"]
        ring = (geom["coordinates"][0] if geom["type"] == "Polygon" else geom["coordinates"][0][0])
        ob = ObjBuilder(float(np.mean([c[1] for c in ring])), float(np.mean([c[0] for c in ring])))
        builder = {"triple_gable": triple_gable, "streamline": streamline,
                   "slab_tower": slab_tower}[LANDMARKS[feat["properties"]["cleabs"]]]
        builder(ob, ring, feat["properties"], dem)
        finish(ob, f"port_m{i}", True)

    print(f"[port] {len(entries)} objects, {faces} faces")
    return entries


def tree_atlas(path, cell=256):
    scale = 2
    n = cell * scale
    atlas = Image.new("RGBA", (n * len(TREE_VARIANTS), n), (0, 0, 0, 0))
    rng = np.random.default_rng(7)
    for v, (colour, shape) in enumerate(TREE_VARIANTS):
        base = np.array(colour, dtype=float)
        img = Image.new("RGBA", (n, n), tuple(int(c * 0.7) for c in colour) + (0,))
        draw = ImageDraw.Draw(img)
        draw.polygon([(n * 0.47, n), (n * 0.53, n), (n * 0.515, n * 0.45), (n * 0.485, n * 0.45)],
                     fill=(82, 70, 58, 255))
        if shape == "round":
            lobes = [(0.5, 0.46, 0.29)]
            for k in range(11):
                a = 2 * math.pi * k / 11 + rng.uniform(-0.2, 0.2)
                spread = rng.uniform(0.22, 0.29)
                lobes.append((0.5 + spread * math.cos(a), 0.46 + spread * math.sin(a), rng.uniform(0.11, 0.17)))
        else:
            lobes = [(0.5 + rng.uniform(-0.02, 0.02), 0.10 + 0.07 * k, 0.05 + 0.024 * k) for k in range(10)]
        leaves = []
        for cx, cy, r in lobes:
            for _ in range(int(9000 * r)):
                a, d = rng.uniform(0, 2 * math.pi), r * math.sqrt(rng.uniform())
                x, y = cx + d * math.cos(a), cy + d * math.sin(a) * (1.0 if shape == "round" else 0.6)
                if 0.02 < x < 0.98 and 0.02 < y < 0.90:
                    leaves.append((x, y, (cx - x + cy - y) / r))
        order = rng.permutation(len(leaves))
        for k in order:
            x, y, lit = leaves[k]
            light = 0.78 + 0.20 * lit - 0.30 * (y - 0.35) + rng.uniform(-0.14, 0.14)
            c = np.clip(base * light, 0, 255).astype(int)
            s = rng.uniform(0.006, 0.013) * n
            draw.ellipse([x * n - s, y * n - s * 0.7, x * n + s, y * n + s * 0.7], fill=(*c.tolist(), 255))
        atlas.paste(img, (n * v, 0))
    a = np.asarray(atlas.resize((cell * len(TREE_VARIANTS), cell), Image.BOX)).copy()
    for v, (colour, _) in enumerate(TREE_VARIANTS):
        part = a[:, v * cell:(v + 1) * cell]
        part[..., :3][part[..., 3] < 8] = [int(c * 0.7) for c in colour]
    Image.fromarray(a).save(path)


def build_trees(out, grid, h, args, town=None):
    lon0, lat0, lon1, lat1 = args.detail
    tag = f"{lon0}_{lat0}_{lon1}_{lat1}"
    zones = {}
    for feat in bdtopo_features(lon0, lat0, lon1, lat1, args.cache, f"vegetation_{tag}", LAYER_VEGETATION):
        kind = feat["properties"].get("nature") or ""
        group = ("conifer" if "conif" in kind else "hedge" if kind in ("Haie", "Verger")
                 else "wood" if kind.startswith(("Bois", "For")) else None)
        if group:
            zones.setdefault(group, []).append(ogr.CreateGeometryFromJson(json.dumps(feat["geometry"])))
    built = rasterize(grid, [ogr.CreateGeometryFromJson(json.dumps(f["geometry"])) for f in
                             bdtopo_features(lon0, lat0, lon1, lat1, args.cache, f"bdtopo_buildings_{tag}")])
    ground = h > 0.5
    near = navigable_distance(grid, h) < args.tree_distance
    free = ground & ~built & near
    m_lat = 111319.49
    m_lon = m_lat * math.cos(math.radians((lat0 + lat1) / 2.0))
    cell_area = grid.dx * m_lon * grid.dy * m_lat
    rng = np.random.default_rng(1)
    trees = []

    def cell_of(lon, lat):
        c, r = round((lon - grid.lon0) / grid.dx), round((grid.lat1 - lat) / grid.dy)
        return (r, c) if 0 <= r < grid.size and 0 <= c < grid.size else None

    town_land = town.to_ll(town.land) if town is not None else None

    def ground_at(lon, lat):
        if town_land is not None and town_land.Contains(ogr.CreateGeometryFromWkt(f"POINT({lon} {lat})")):
            return float(town.surface(*town.xy(lon, lat))[0])
        x, y = (lon - grid.lon0) / grid.dx, (grid.lat1 - lat) / grid.dy
        c, r = min(max(int(x), 0), grid.size - 2), min(max(int(y), 0), grid.size - 2)
        corners = h[r:r + 2, c:c + 2]
        if corners.min() <= 0.0:
            return float(corners.max())
        fx, fy = x - c, y - r
        top = corners[0, 0] * (1 - fx) + corners[0, 1] * fx
        low = corners[1, 0] * (1 - fx) + corners[1, 1] * fx
        return float(top * (1 - fy) + low * fy)

    for group, geoms in zones.items():
        mask = rasterize(grid, geoms) & free
        rows, cols = np.nonzero(mask & (rng.uniform(size=mask.shape) < args.tree_density * cell_area))
        for r, c in zip(rows, cols):
            lon = grid.lon0 + (c + rng.uniform(-0.5, 0.5)) * grid.dx
            lat = grid.lat1 - (r + rng.uniform(-0.5, 0.5)) * grid.dy
            variant = CONIFER if group == "conifer" else int(rng.integers(0, CONIFER))
            trees.append((lon, lat, rng.uniform(4.0, 8.0) if group == "hedge" else rng.uniform(7.0, 13.0), variant))
    query = (f"[out:json][timeout:120][bbox:{lat0},{lon0},{lat1},{lon1}];"
             "(node[\"natural\"=\"tree\"];way[\"natural\"=\"tree_row\"];);out tags geom;")
    with open(fetch_overpass(query, os.path.join(args.cache, f"trees_{tag}_osm.json"), b'"elements"')) as f:
        elements = json.load(f)["elements"]
    spots = []
    for e in elements:
        conifer = e.get("tags", {}).get("leaf_type") == "needleleaved"
        if e["type"] == "node":
            spots.append((e["lon"], e["lat"], conifer))
            continue
        pts = [(p["lon"], p["lat"]) for p in e["geometry"]]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            count = max(1, round(math.hypot((bx - ax) * m_lon, (by - ay) * m_lat) / 8.0))
            spots += [(ax + (bx - ax) * k / count, ay + (by - ay) * k / count, conifer) for k in range(count)]
    for lon, lat, conifer in spots:
        cell = cell_of(lon, lat)
        if cell and ground[cell] and near[cell] and not built[cell]:
            variant = CONIFER if conifer else int(rng.integers(0, CONIFER))
            trees.append((lon, lat, rng.uniform(6.0, 11.0), variant))

    land_dir = os.path.join(out, "models", "LandObject")
    os.makedirs(land_dir, exist_ok=True)
    for d in os.listdir(land_dir):
        if d.startswith("veg_"):
            shutil.rmtree(os.path.join(land_dir, d))
    tex_dir = os.path.join(land_dir, "veg_textures")
    os.makedirs(tex_dir)
    tree_atlas(os.path.join(tex_dir, "trees.png"))
    if args.tree_points:
        with open(args.tree_points) as f:
            for feat in json.load(f)["features"]:
                lon, lat = feat["geometry"]["coordinates"][:2]
                trees.append((lon, lat, float(feat["properties"]["height"]), int(feat["properties"].get("variant", 0))))
    trees = [t for t in trees if lon0 < t[0] < lon1 and lat0 < t[1] < lat1]
    tiles = {}
    for t in trees:
        key = (int((t[0] - lon0) * m_lon // args.tree_tile), int((t[1] - lat0) * m_lat // args.tree_tile))
        tiles.setdefault(key, []).append(t)
    entries = []
    count = len(TREE_VARIANTS)
    for (i, j), members in sorted(tiles.items()):
        name = f"veg_{i}_{j}"
        olon = lon0 + (i + 0.5) * args.tree_tile / m_lon
        olat = lat0 + (j + 0.5) * args.tree_tile / m_lat
        ob = ObjBuilder(olat, olon)
        lines = ["mtllib model.obj.mtl\n"]
        for v in range(count):
            u0, u1 = (v + 0.01) / count, (v + 0.99) / count
            lines.append(f"vt {u0:.4f} 0.002\nvt {u1:.4f} 0.002\nvt {u1:.4f} 0.998\nvt {u0:.4f} 0.998\n")
        lines.append("vn 0 1 0\nusemtl TREES\n")
        nv = 0
        for lon, lat, height, variant in members:
            p = ob.local(lon, lat, ground_at(lon, lat))
            half = height * (0.28 if variant == CONIFER else 0.45)
            turn = rng.uniform(0, math.pi)
            for a in (turn, turn + math.pi / 2.0):
                dx, dz = half * math.cos(a), half * math.sin(a)
                low, high = p[1] - 0.3, p[1] + height
                for x, y, z in ((p[0] - dx, low, p[2] - dz), (p[0] + dx, low, p[2] + dz),
                                (p[0] + dx, high, p[2] + dz), (p[0] - dx, high, p[2] - dz)):
                    lines.append(f"v {x:.2f} {y:.2f} {z:.2f}\n")
                lines.append("f " + " ".join(f"{nv + k}/{variant * 4 + k}/1" for k in (1, 2, 3, 4)) + "\n")
                nv += 4
        model_dir = os.path.join(land_dir, name)
        os.makedirs(model_dir)
        with open(os.path.join(model_dir, "model.obj"), "w") as f:
            f.writelines(lines)
        with open(os.path.join(model_dir, "model.obj.mtl"), "w") as f:
            f.write("newmtl TREES\nKa 1.0 1.0 1.0\nKd 1.0 1.0 1.0\nKs 0.0 0.0 0.0\n"
                    "map_Ka ../veg_textures/trees.png\nmap_Kd ../veg_textures/trees.png\n")
        with open(os.path.join(model_dir, "object.ini"), "w") as f:
            f.write('FileName="model.obj"\nScaleFactor=1.0\nAlphaTest=1\n')
        entries.append({"Type": name, "Lat": olat, "Long": olon, "HeightCorrection": 0, "Rotation": 180, "Absolute": 1})
    print(f"[trees] {len(trees)} trees, {len(entries)} tiles, "
          f"max {max((len(m) for m in tiles.values()), default=0)} per tile")
    return entries


LAYER_PLAN = "GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2"
PLAN_SEA = (170, 213, 233)


def plan_map(grid, args, piece=2048):
    w, s, e, n = grid.lon0, grid.lat0, grid.lon1, grid.lat1
    width_m = (e - w) * 111320.0 * math.cos(math.radians((s + n) / 2.0))
    height_m = (n - s) * 111320.0
    width = args.plan_map
    height = int(round(width * height_m / width_m))
    image = Image.new("RGB", (width, height), (255, 255, 255))
    for y0 in range(0, height, piece):
        for x0 in range(0, width, piece):
            pw, ph = min(piece, width - x0), min(piece, height - y0)
            lon0 = w + (e - w) * x0 / width
            lon1 = w + (e - w) * (x0 + pw) / width
            lat1 = n - (n - s) * y0 / height
            lat0 = n - (n - s) * (y0 + ph) / height
            path = fetch(wms_url(LAYER_PLAN, lat0, lon0, lat1, lon1, pw, ph, "image/png"),
                         os.path.join(args.cache, f"plan_{w}_{s}_{e}_{n}_{width}_{x0}_{y0}.png"))
            image.paste(Image.open(path).convert("RGB"), (x0, y0))
    a = np.asarray(image).copy()
    blank = (a == 255).all(axis=2)
    labels, _ = ndimage.label(blank)
    big = np.bincount(labels.ravel()) > 200000
    big[0] = False
    a[big[labels]] = PLAN_SEA
    image = Image.fromarray(a)
    name = "map.jpg"
    image.save(os.path.join(args.out, name), quality=90)
    print(f"[map] Plan IGN {width}x{height} px, {width_m / width:.1f} m/px -> {name}")
    return name


def write_landobjects(out, entries):
    lines = [f"Number={len(entries)}", ""]
    for n, e in enumerate(entries, 1):
        lines += [f"{k}({n})={v}" for k, v in e.items()] + [""]
    with open(os.path.join(out, "landobject.ini"), "w") as f:
        f.write("\n".join(lines))


def main():
    p = argparse.ArgumentParser(description="Build a Bridge Command world from IGN, BD TOPO and EMODnet data")
    p.add_argument("--out", required=True)
    p.add_argument("--outer", nargs=4, type=float, required=True, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    p.add_argument("--outer-size", type=int, default=1025)
    p.add_argument("--outer-texture", type=int, default=2048)
    p.add_argument("--detail", nargs=4, type=float, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    p.add_argument("--detail-size", type=int, default=2049)
    p.add_argument("--detail-texture", type=int, default=4096)
    p.add_argument("--bathy-offset", type=float, default=0.0)
    p.add_argument("--fill-depth", type=float, default=10.0)
    p.add_argument("--min-depth", type=float, default=0.0)
    p.add_argument("--water-surface-max", type=float, default=3.0)
    p.add_argument("--exceptions")
    p.add_argument("--min-water-area", type=float, default=50000.0)
    p.add_argument("--copy-from")
    p.add_argument("--cache", default="world_cache")
    p.add_argument("--buildings", action="store_true")
    p.add_argument("--buildings-bbox", nargs=4, type=float, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    p.add_argument("--osm2world", default="OSM2World")
    p.add_argument("--lod", type=int, default=2)
    p.add_argument("--tile-size", type=float, default=2000.0)
    p.add_argument("--building-distance", type=float)
    p.add_argument("--building-keep-height", type=float, default=15.0)
    p.add_argument("--building-texture", type=int, default=512)
    p.add_argument("--jobs", type=int, default=4)
    p.add_argument("--roof-texture", type=int, default=1024)
    p.add_argument("--roof-min-up", type=float, default=0.3)
    p.add_argument("--building-source", choices=("bdtopo", "osm"), default="bdtopo")
    p.add_argument("--wall-shading", type=int, choices=(0, 1), default=0)
    p.add_argument("--roof-style", choices=("material", "photo"), default="material")
    p.add_argument("--port-bbox", nargs=4, type=float, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    p.add_argument("--wall-band", type=float, default=5.5)
    p.add_argument("--deck-width", type=float, default=11.0)
    p.add_argument("--pier-width", type=float, default=3.0)
    p.add_argument("--tide-line", type=float)
    p.add_argument("--trees", action="store_true")
    p.add_argument("--town", action="store_true")
    p.add_argument("--plan-map", type=int, metavar="WIDTH_PX")
    p.add_argument("--town-bbox", nargs=4, type=float, metavar=("LON0", "LAT0", "LON1", "LAT1"))
    p.add_argument("--tree-distance", type=float, default=500.0)
    p.add_argument("--tree-density", type=float, default=0.012)
    p.add_argument("--tree-tile", type=float, default=1000.0)
    p.add_argument("--tree-points")
    args = p.parse_args()

    os.makedirs(args.out, exist_ok=True)
    os.makedirs(args.cache, exist_ok=True)

    port = load_port(args.port_bbox, args.cache) if args.port_bbox else None
    outer = Grid(*args.outer, args.outer_size)
    h_outer = build_heights(outer, args.cache, "outer", args)
    blocks = []
    if args.detail:
        detail = Grid(*args.detail, args.detail_size)
        h_detail = build_heights(detail, args.cache, "detail", args, port)
        h_outer = carve(h_outer, outer, h_detail, detail)
        write_f32(h_detail, os.path.join(args.out, "detail.f32"))
        texture(detail, args.detail_texture, args.cache, "detail", os.path.join(args.out, "detailTexture.jpg"),
                h_detail)
        blocks.append(ini_block(2, detail, h_detail, "detail.f32", "detailTexture.jpg"))
    write_f32(h_outer, os.path.join(args.out, "height.f32"))
    texture(outer, args.outer_texture, args.cache, "outer", os.path.join(args.out, "texture.jpg"), h_outer)
    blocks.insert(0, ini_block(1, outer, h_outer, "height.f32", "texture.jpg"))

    if args.copy_from:
        names = ["buoy.ini", "light.ini", "map.png"]
        if not (args.buildings or port):
            names.append("landobject.ini")
        for name in names:
            src = os.path.join(args.copy_from, name)
            if os.path.exists(src):
                shutil.copyfile(src, os.path.join(args.out, name))
        if not (args.buildings or port) and os.path.isdir(os.path.join(args.copy_from, "models")):
            shutil.copytree(os.path.join(args.copy_from, "models"), os.path.join(args.out, "models"),
                            dirs_exist_ok=True)

    entries = []
    if args.buildings:
        bbox = args.buildings_bbox or args.detail or args.outer
        entries += build_buildings(args.out, bbox, args, detail if args.detail else None, h_detail if args.detail else None,
                                   port.get("town") if port else None)
    if port:
        entries += build_port_objects(args.out, port, args)
        if port.get("town"):
            entries += build_town_ground(args.out, port["town"], args)
            entries += build_kiosks(args.out, port["town"], args)
    if args.trees and args.detail:
        entries += build_trees(args.out, detail, h_detail, args, port.get("town") if port else None)
    if entries:
        write_landobjects(args.out, entries)

    header = f"Number={len(blocks)}\n"
    if args.plan_map:
        header += f"MapImage={plan_map(outer, args)}\n"
    elif os.path.exists(os.path.join(args.out, "map.png")):
        header += "MapImage=map.png\n"
    with open(os.path.join(args.out, "terrain.ini"), "w") as f:
        f.write(header + "\n" + "\n".join(blocks))
    print("written", os.path.join(args.out, "terrain.ini"))


if __name__ == "__main__":
    main()
