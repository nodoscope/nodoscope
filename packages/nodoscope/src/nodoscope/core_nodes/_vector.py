"""pyogrio, which reads the files of other programs with areas and tables. Why only from here: see `_gdal.py`."""

from __future__ import annotations

from nodoscope.core_nodes._gdal import without

LEFT_OUT = (
    "ADBC", "AIVector", "AmigoCloud", "AVCBin", "AVCE00", "Carto", "CSW", "DGN", "DXF", "EDIGEO", "EEDA",
    "Elasticsearch", "GDALG", "GeoJSONSeq", "GeoRSS", "GML", "GPSBabel", "GPX", "GTFS", "HTTP", "Idrisi", "JML",
    "JSONFG", "LVBAG", "MapInfo File", "MapML", "MBTiles", "MiraMonVector", "MVT", "NGW", "OAPIF", "OGCAPI", "OGR_GMT",
    "OGR_PDS", "OGR_VRT", "OpenFileGDB", "OSM", "PCIDSK", "PDF", "PDS4", "PGDUMP", "PLSCENES", "PMTiles", "S57",
    "Selafin", "SQLite", "SXF", "VDV", "VFK", "VICAR", "WAsP", "WFS",
)  # fmt: skip

with without(LEFT_OUT):  # it has a copy of GDAL of its own, which collects its formats now
    import pyogrio
    from pyogrio.errors import DataLayerError, DataSourceError

pyogrio.set_gdal_config_options(
    {
        "OGR_CURRENT_DATE": "2000-01-01T00:00:00.000Z",  # the same objects, the same file
        # `_tables.py` finds out by itself where the names of the columns are, and what is a number.
        **{f"OGR_{kind}_HEADERS": "DISABLE" for kind in ("XLSX", "ODS")},
        **{f"OGR_{kind}_FIELD_TYPES": "STRING" for kind in ("XLSX", "ODS")},
    }
)

__all__ = ["DataLayerError", "DataSourceError", "pyogrio"]
