"""rasterio, which reads TIFF files and maps, cut off from the internet and with only those formats that we need.

GDAL, the library inside, recognises a file by its content, whatever its name says. It opens files that lie beside it,
and it follows references: a map can name a web address for its smaller copies, and GeoJSON one for its projection. So a
file from a stranger could make this computer ask a server, open other files or start a program.

Import rasterio only from here, and pyogrio only from `_vector.py`. Never read a TIFF at a smaller size or ask for its
`overviews`: these are the two steps that follow a reference inside of it.
"""

from __future__ import annotations

import os
import re
import warnings
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from typing import Any

import rasterio
from rasterio import features, windows
from rasterio.crs import CRS
from rasterio.enums import ColorInterp, MaskFlags
from rasterio.errors import NotGeoreferencedWarning, RasterioIOError
from rasterio.warp import transform as _transform

from nodoscope_sdk import NodeError

__all__ = [
    "CRS", "ColorInterp", "MaskFlags", "RasterioIOError", "features", "rasterio", "transform", "windows", "without",
]  # fmt: skip

warnings.filterwarnings("ignore", category=NotGeoreferencedWarning)  # most images aren't maps
NOBODY = "http://127.0.0.1:1"
os.environ |= {
    "CPL_VSIL_CURL_ALLOWED_FILENAME": "none",  # an address with this name doesn't exist
    "GDAL_HTTP_PROXY": NOBODY,  # for requests that don't treat the address as a file
    "GDAL_HTTPS_PROXY": NOBODY,
}

#: All but TIFF files, and images in memory. The files beside a TIFF can hold any of these formats.
LEFT_OUT = (
    "AAIGrid", "ACE2", "ADBC", "ADRG", "AIG", "AirSAR", "AIVector", "AmigoCloud", "AVCBin", "AVCE00", "BAG", "BIGGIF",
    "BMP", "BSB", "BT", "BYN", "CALS", "Carto", "CEOS", "COASP", "COG", "COSAR", "CPG", "CSV", "CSW", "CTG", "DAAS",
    "DERIVED", "DGN", "DIMAP", "DOQ1", "DOQ2", "DTED", "DXF", "ECRGTOC", "EDIGEO", "EEDA", "EEDAI", "EHdr", "EIR",
    "Elasticsearch", "ENVI", "ERS", "ESAT", "ESRI Shapefile", "ESRIC", "ESRIJSON", "FAST", "FlatGeobuf", "GDALG",
    "GenBin", "GeoJSON", "GeoJSONSeq", "GeoRSS", "GFF", "GIF", "GML", "GNMDatabase", "GNMFile", "GPKG", "GPSBabel",
    "GPX", "GRASSASCIIGrid", "GRIB", "GS7BG", "GSAG", "GSBG", "GSC", "GTFS", "GTI", "GTX", "GXF", "HDF5", "HDF5Image",
    "HF2", "HFA", "HTTP", "Idrisi", "ILWIS", "IRIS", "ISCE", "ISG", "ISIS2", "ISIS3", "JAXAPALSAR", "JDEM", "JML",
    "JP2OpenJPEG", "JPEG", "JSONFG", "KML", "KMLSUPEROVERLAY", "KRO", "L1B", "LAN", "LCP", "Leveller", "LIBERTIFF",
    "LIBKML", "LOSLAS", "LVBAG", "MAP", "MapInfo File", "MapML", "MBTiles", "MFF", "MFF2", "MiraMonRaster",
    "MiraMonVector", "MRF", "MSGN", "MVT", "NDF", "netCDF", "NGSGEOID", "NGW", "NITF", "NOAA_B", "NSIDCbin", "NTv2",
    "NWT_GRC", "NWT_GRD", "OAPIF", "ODS", "OGCAPI", "OGR_GMT", "OGR_PDS", "OGR_VRT", "OpenFileGDB", "OSM", "PAux",
    "PCIDSK", "PCRaster", "PDF", "PDS", "PDS4", "PGDUMP", "PLMOSAIC", "PLSCENES", "PMTiles", "PNG", "PNM",
    "PostGISRaster", "PostgreSQL", "PRF", "RCM", "RIK", "RMF", "ROI_PAC", "RPFTOC", "RRASTER", "RS2", "RST", "S102",
    "S104", "S111", "S57", "SAFE", "SAGA", "SAR_CEOS", "Selafin", "SENTINEL2", "SIGDEM", "SNAP_TIFF", "SNODAS",
    "SQLite", "SRP", "SRTMHGT", "STACIT", "STACTA", "SXF", "Terragen", "TGA", "TIL", "TopoJSON", "TSX", "USGSDEM",
    "VDV", "VFK", "VICAR", "VRT", "WAsP", "WCS", "WEBP", "WFS", "WMS", "WMTS", "XLSX", "XYZ", "Zarr", "ZMap",
)  # fmt: skip


@contextmanager
def without(formats: Iterable[str]) -> Iterator[None]:
    """A copy of GDAL collects its formats once. Those that are named at that moment stay out."""
    before = os.environ.get("OGR_SKIP")
    os.environ["OGR_SKIP"] = ",".join(formats)
    try:
        yield
    finally:
        if before is None:
            del os.environ["OGR_SKIP"]
        else:
            os.environ["OGR_SKIP"] = before


with without(LEFT_OUT), rasterio.Env():  # that moment
    pass

#: Where a projection names files with corrections, in both versions of WKT and in the notation of PROJ
GRIDS = re.compile(r'(?:PROJ4_GRIDS"\s*,\s*"|PARAMETERFILE\["[^"]*"\s*,\s*"|grids=|\bfile=)([^"\s]*)', re.IGNORECASE)


def transform(start: CRS, end: CRS, x: Any, y: Any) -> Any:
    """Places in another projection. It can name files with corrections, and PROJ opens them wherever they are. So
    one from a stranger could lead to another computer. Without a folder, PROJ takes them from its own."""
    for crs in (start, end):
        for names in GRIDS.findall(crs.to_wkt()):
            if re.search(r"[\\/:]", names):
                raise NodeError(
                    f"The projection needs a file that isn't part of it: {names.lstrip('@')}.",
                    hint="Nodoscope doesn't open files that a projection names. Convert it to another one in QGIS.",
                )
    return _transform(start, end, x, y)
