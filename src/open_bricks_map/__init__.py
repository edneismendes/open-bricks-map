"""OPEN BRICKS MAP: open source GIS on the Databricks Lakehouse.

OpenStreetMap data (nodes, ways, relations) + Apache Sedona + Delta Lake,
governed by Unity Catalog and ready for AI/BI Dashboards, Genie and Alerts.
"""

from open_bricks_map.config import ObmConfig

__all__ = ["ObmConfig", "__version__"]
__version__ = "0.1.0.dev0"
