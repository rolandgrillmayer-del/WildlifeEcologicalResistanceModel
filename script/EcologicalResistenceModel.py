# -*- coding: utf-8 -*-

from datetime import datetime
import json
import math
import os
import time
import numpy as np
from osgeo import gdal, ogr, osr

try:
    from scipy import ndimage as _scipy_ndimage
except Exception:
    _scipy_ndimage = None

from qgis.PyQt.QtCore import QCoreApplication, Qt
from qgis.PyQt.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    QgsCoordinateTransform,
    QgsFeature,
    QgsFeatureRequest,
    QgsGeometry,
    QgsMapLayer,
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingFeatureSourceDefinition,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterDefinition,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterFile,
    QgsProcessingParameterFileDestination,
    QgsProcessingParameterNumber,
    QgsProcessingParameterRasterDestination,
    QgsProcessingParameterString,
    QgsProcessingUtils,
    QgsProject,
    QgsRasterLayer,
    QgsRectangle,
    QgsVectorLayer,
    QgsWkbTypes,
)
import processing

try:
    from qgis.utils import iface as _qgis_iface
except Exception:
    _qgis_iface = None

try:
    _GEOM_NO_CHECK = QgsFeatureRequest.InvalidGeometryCheck.GeometryNoCheck
except AttributeError:
    _GEOM_NO_CHECK = QgsFeatureRequest.GeometryNoCheck


def _is_null_val(val):
    if val is None:
        return True
    if hasattr(val, "isNull"):
        try:
            return bool(val.isNull())
        except Exception:
            return False
    return False


def _format_lc_key(val):
    if _is_null_val(val):
        return "NULL"
    s = str(val).strip()
    return "NULL" if s == "" else s


def _no_geom_check_request():
    req = QgsFeatureRequest()
    try:
        req.setInvalidGeometryCheck(_GEOM_NO_CHECK)
    except Exception:
        pass
    return req


def _get_source_crs(src_obj):
    if hasattr(src_obj, "sourceCrs"):
        return src_obj.sourceCrs()
    return src_obj.crs()


class _ResistanceQmlPostProcessor(QgsProcessingLayerPostProcessorInterface):
    """Wendet die erzeugte QML-Farbskala beim Laden des Ausgaberasters in QGIS an."""

    def __init__(self, qml_path):
        super().__init__()
        self.qml_path = qml_path

    def postProcessLayer(self, layer, context, feedback):
        if isinstance(layer, QgsRasterLayer) and layer.isValid():
            if self.qml_path and os.path.exists(self.qml_path):
                layer.loadNamedStyle(self.qml_path)
                layer.triggerRepaint()


class WildoekologischesWiderstandsmodell(QgsProcessingAlgorithm):
    PARAM_CONFIG_LOAD = "PARAM_CONFIG_LOAD"
    PARAM_CONFIG_SAVE = "PARAM_CONFIG_SAVE"
    APPLY_QML_STYLE = "APPLY_QML_STYLE"
    USE_RASTER_PATCHING = "USE_RASTER_PATCHING"
    APPLY_REPAIR_GEOMS = "APPLY_REPAIR_GEOMS"

    INPUT_FOREST = "INPUT_FOREST"
    INPUT_SETTLEMENT = "INPUT_SETTLEMENT"
    INPUT_ROADS = "INPUT_ROADS"
    ROAD_FIELD = "ROAD_FIELD"
    ROAD_MAPPING_JSON = "ROAD_MAPPING_JSON"
    INPUT_OTHER_LC = "INPUT_OTHER_LC"
    LC_FIELD = "LC_FIELD"
    DEFAULT_OTHER_LC_VAL = "DEFAULT_OTHER_LC_VAL"
    LC_MAPPING_JSON = "LC_MAPPING_JSON"
    STUDY_AREA = "STUDY_AREA"
    RESOLUTION = "RESOLUTION"

    SMALL_FOREST_MAX_HA = "SMALL_FOREST_MAX_HA"
    SMALL_FOREST_BUF_DIST = "SMALL_FOREST_BUF_DIST"
    SMALL_FOREST_VAL = "SMALL_FOREST_VAL"

    FOREST_T1 = "FOREST_T1"
    FOREST_T2 = "FOREST_T2"
    FOREST_DIST_1 = "FOREST_DIST_1"
    FOREST_DIST_2 = "FOREST_DIST_2"
    FOREST_DIST_3 = "FOREST_DIST_3"

    SMALL_SETTLE_MAX_HA = "SMALL_SETTLE_MAX_HA"
    SMALL_SETTLE_VAL = "SMALL_SETTLE_VAL"
    SETTLE_T1 = "SETTLE_T1"
    SETTLE_T2 = "SETTLE_T2"
    SETTLE_DIST_1 = "SETTLE_DIST_1"
    SETTLE_DIST_2 = "SETTLE_DIST_2"
    SETTLE_DIST_3 = "SETTLE_DIST_3"

    ROAD_DIST = "ROAD_DIST"
    ROAD_SELECTED_VAL = "ROAD_SELECTED_VAL"
    ROAD_UNSELECTED_VAL = "ROAD_UNSELECTED_VAL"

    OUTPUT_RASTER = "OUTPUT_RASTER"
    OUTPUT_FOREST_LAYER = "OUTPUT_FOREST_LAYER"
    OUTPUT_SETTLE_LAYER = "OUTPUT_SETTLE_LAYER"
    OUTPUT_ROAD_LAYER = "OUTPUT_ROAD_LAYER"
    OUTPUT_OTHER_LAYER = "OUTPUT_OTHER_LAYER"

    NODATA_VAL = -9999.0
    UNCOVERED_SENTINEL = -8888.0

    FLAG_FOREST = 1
    FLAG_SETTLE = 2
    FLAG_ROAD = 4
    FLAG_OTHER_NULL = 8
    FLAG_SMALL_SETTLE = 16

    def __init__(self):
        super().__init__()
        self._active_cfg = None
        self._post_processors = []

    def tr(self, string):
        return QCoreApplication.translate("Processing", string)

    def createInstance(self):
        return WildoekologischesWiderstandsmodell()

    def name(self):
        return "wildoekologisches_widerstandsmodell"

    def displayName(self):
        return self.tr("Wildökologisches Widerstandsmodell (4 Eingangsdatensätze)")

    def group(self):
        return self.tr("Landschafts- & Wildtierökologie")

    def groupId(self):
        return "wildtieroekologie"

    def shortHelpString(self):
        return self.tr(
            "Berechnet ein wildökologisches Widerstandsraster aus 4 separaten Eingangsdatensätzen:\n\n"
            "• Parameter-Dokumentation (.txt): Alle Parameter, Layer-Quellen, Straßenkategorie-Distanzen "
            "und Widerstandswerte werden in einer Textdatei gespeichert und beim Neustart wieder geladen.\n"
            "• Performance-Modus: SciPy-freie rasterbasierte Patch-Bildung (NumPy-RLE Connected Components) "
            "und direkte C++-Rasterung (OGR → GDAL) für große Datensätze.\n\n"
            "Berechnungsregeln der 4 Einzellayer:\n"
            "1. Waldgebiete/Gehölze (Einteilung direkt nach Waldfläche in ha):\n"
            "   – Kleinstwälder (< 0,5 ha): 25 m Buffer, fixer Wert 0.05.\n"
            "   – Waldflächen (≥ 0,5 ha): 3 Gruppen nach Waldfläche (ha). Positive Raumwirkung steigt von der "
            "Waldgrenze (0.01) linear bis zur Wirkungsdistanz auf 1.0. Außerhalb = 0.\n"
            "2. Siedlungskörper:\n"
            "   – Kleinstsiedlungen (≤ 0,5 ha): Keine Raumwirkung, fixer Standardwert 1.0.\n"
            "   – Siedlungskörper (> 0,5 ha): 3 Größenkategorien (ha). Negative Raumwirkung sinkt von der "
            "Siedlungsgrenze (1.0) linear bis zur Wirkungsdistanz auf 0.01. Außerhalb = 0.\n"
            "3. Straßen (kategorieabhängige Raumwirkung & Widerstandswerte):\n"
            "   – Selektierte Kategorien: Frei definierbare Beeinflussungsdistanz [m] und eigener Widerstandswert "
            "(Standard 1.0). Die negative Raumwirkung sinkt linear vom Widerstandswert der Straße bis 0.01.\n"
            "   – Nicht selektierte Kategorien: Keine Raumwirkung, Standard-Widerstandswert 0.8 (frei anpassbar).\n"
            "4. Sonstige Landbedeckung: Distinct ausgelesene LC-Klassen mit zugewiesenen Widerstandswerten; "
            "überall sonst = 0.\n\n"
            "Überlagerung & Gesamtergebnis:\n"
            "• Außerhalb von Waldflächen (≥ 0,5 ha), Siedlungen und Straßen wird das arithmetische Mittel aus "
            "den tatsächlich überlagernden aktiven Layern (1–4) gebildet. Pixel ohne aktive Layer = 0.5.\n"
            "• Innenwerte im Gesamtergebnis: Wald (≥ 0,5 ha) = 0.01, Straßen = kategorieeigener Widerstandswert, "
            "Siedlungen = 1.0."
        )

    def initAlgorithm(self, config=None):
        # 0. Gespeicherte Parameter-Datei beim Neustart einlesen
        self.addParameter(
            QgsProcessingParameterFile(
                self.PARAM_CONFIG_LOAD,
                self.tr("0. Optional: Gespeicherte Parameter-Textdatei (.txt) beim Neustart einlesen"),
                behavior=QgsProcessingParameterFile.File,
                fileFilter=self.tr("Parameter-Textdatei (*.txt);;Alle Dateien (*.*)"),
                optional=True,
            )
        )

        # 1. Die 4 Eingangsdatensätze
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT_FOREST,
                self.tr("1. Eingangsdatensatz: Waldgebiete / Gehölze (Polygon)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT_SETTLEMENT,
                self.tr("2. Eingangsdatensatz: Siedlungskörper (Polygon)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT_ROADS,
                self.tr("3. Eingangsdatensatz: Straßen (Polygon)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.ROAD_FIELD,
                self.tr("Straßenkategorie-Feld (Straßen – wird beim Start distinct ausgelesen)"),
                parentLayerParameterName=self.INPUT_ROADS,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT_OTHER_LC,
                self.tr("4. Eingangsdatensatz: Sonstige Landbedeckung (Polygon)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.LC_FIELD,
                self.tr("Klassenfeld (Sonstige Landbedeckung – wird beim Start distinct ausgelesen)"),
                parentLayerParameterName=self.INPUT_OTHER_LC,
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.DEFAULT_OTHER_LC_VAL,
                self.tr("Standard-Vorbelegung für LC-Klassen im Zuweisungsfenster (0.0–1.0 oder NULL)"),
                defaultValue="0.5",
            )
        )

        adv_road_json = QgsProcessingParameterString(
            self.ROAD_MAPPING_JSON,
            self.tr(
                "Optionale JSON-Zuweisung Straßenkategorien für Batch-Läufe "
                "(z. B. {\"A\": {\"dist\": 100, \"res\": 1.0}, \"FW\": {\"dist\": 0, \"res\": 0.8}})"
            ),
            defaultValue="",
            optional=True,
        )
        adv_road_json.setFlags(adv_road_json.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(adv_road_json)

        adv_json = QgsProcessingParameterString(
            self.LC_MAPPING_JSON,
            self.tr("Optionale JSON-Zuweisung Sonstige LC für Batch-Läufe (z. B. {\"1\": 0.3, \"2\": \"NULL\"})"),
            defaultValue="",
            optional=True,
        )
        adv_json.setFlags(adv_json.flags() | QgsProcessingParameterDefinition.FlagAdvanced)
        self.addParameter(adv_json)

        # Untersuchungsgebiet & Rasterauflösung
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.STUDY_AREA,
                self.tr("Untersuchungsgebiet (Polygon)"),
                [QgsProcessing.TypeVectorPolygon],
                optional=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.RESOLUTION,
                self.tr("Rasterauflösung Ausgabegrid [m]"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=10.0,
                minValue=0.1,
            )
        )

        # 2. Parameter Waldgebiete / Gehölze
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMALL_FOREST_MAX_HA,
                self.tr("[Wald] Kleinstwälder: Fläche < Wert [ha]"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.5,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMALL_FOREST_BUF_DIST,
                self.tr("[Wald] Kleinstwälder: Bufferdistanz [m]"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=25.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMALL_FOREST_VAL,
                self.tr("[Wald] Kleinstwälder: Fixer Widerstandswert (innerhalb Buffer)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.05,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FOREST_T1,
                self.tr("[Wald] Schwellenwert Waldfläche Gruppe 1 → 2 [ha] (Gr. 1: < Wert)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=5.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FOREST_T2,
                self.tr("[Wald] Schwellenwert Waldfläche Gruppe 2 → 3 [ha] (Gr. 3: ≥ Wert)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=25.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FOREST_DIST_1,
                self.tr("[Wald] Positive Raumwirkungsdistanz Gruppe 1 (klein) [m] (0.01 bis 1.0)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=50.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FOREST_DIST_2,
                self.tr("[Wald] Positive Raumwirkungsdistanz Gruppe 2 (mittel) [m] (0.01 bis 1.0)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=150.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.FOREST_DIST_3,
                self.tr("[Wald] Positive Raumwirkungsdistanz Gruppe 3 (groß) [m] (0.01 bis 1.0)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=300.0,
                minValue=0.0,
            )
        )

        # 3. Parameter Siedlungskörper
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMALL_SETTLE_MAX_HA,
                self.tr("[Siedlung] Kleinstsiedlungen ohne Raumwirkung: Fläche ≤ Wert [ha]"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=0.5,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SMALL_SETTLE_VAL,
                self.tr("[Siedlung] Kleinstsiedlungen: Fixer Standardwert"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=1.0,
                minValue=0.0,
                maxValue=1.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SETTLE_T1,
                self.tr("[Siedlung] Schwellenwert Siedlungsfläche Kategorie 1 → 2 [ha] (Kat. 1: < Wert)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=2.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SETTLE_T2,
                self.tr("[Siedlung] Schwellenwert Siedlungsfläche Kategorie 2 → 3 [ha] (Kat. 3: ≥ Wert)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=25.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SETTLE_DIST_1,
                self.tr("[Siedlung] Negative Raumwirkungsdistanz Kategorie 1 (klein) [m] (1.0 bis 0.01)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=100.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SETTLE_DIST_2,
                self.tr("[Siedlung] Negative Raumwirkungsdistanz Kategorie 2 (mittel) [m] (1.0 bis 0.01)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=300.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterNumber(
                self.SETTLE_DIST_3,
                self.tr("[Siedlung] Negative Raumwirkungsdistanz Kategorie 3 (groß) [m] (1.0 bis 0.01)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=600.0,
                minValue=0.0,
            )
        )

        # 4. Parameter Straßen
        self.addParameter(
            QgsProcessingParameterNumber(
                self.ROAD_DIST,
                self.tr("[Straßen] Standard-Beeinflussungsdistanz [m] (Vorbelegung für selektierte Kategorien)"),
                type=QgsProcessingParameterNumber.Double,
                defaultValue=100.0,
                minValue=0.0,
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.ROAD_SELECTED_VAL,
                self.tr("[Straßen] Standard-Widerstandswert für selektierte Kategorien (0.0–1.0 oder NULL)"),
                defaultValue="1.0",
            )
        )
        self.addParameter(
            QgsProcessingParameterString(
                self.ROAD_UNSELECTED_VAL,
                self.tr("[Straßen] Standard-Widerstandswert für nicht selektierte Kategorien (0.0–1.0 oder NULL)"),
                defaultValue="0.8",
            )
        )

        # 5. Performance-Optionen & Darstellung
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.USE_RASTER_PATCHING,
                self.tr("Schnelle rasterbasierte Patch-Bildung verwenden (empfohlen, funktioniert ohne SciPy)"),
                defaultValue=True,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.APPLY_REPAIR_GEOMS,
                self.tr("Vorab 'Repair geometries (Structure)' anwenden (nur bei Vektor-Dissolve nötig; im Raster-Modus auslassen!)"),
                defaultValue=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.APPLY_QML_STYLE,
                self.tr("Automatische Farbskala (QML-Stil grün → gelb → rot) für Ausgaberaster erzeugen & anwenden"),
                defaultValue=True,
            )
        )

        # 6. Ausgaben & Parameter-Dokumentation
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.OUTPUT_RASTER,
                self.tr("Widerstandsmodell Gesamtergebnis"),
            )
        )
        self.addParameter(
            QgsProcessingParameterFileDestination(
                self.PARAM_CONFIG_SAVE,
                self.tr("Parameter-Dokumentation speichern unter (.txt, optional)"),
                fileFilter=self.tr("Textdatei (*.txt)"),
                optional=True,
                createByDefault=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.OUTPUT_FOREST_LAYER,
                self.tr("Einzellayer 1: Waldgebiete/Gehölze (optional)"),
                optional=True,
                createByDefault=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.OUTPUT_SETTLE_LAYER,
                self.tr("Einzellayer 2: Siedlungskörper (optional)"),
                optional=True,
                createByDefault=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.OUTPUT_ROAD_LAYER,
                self.tr("Einzellayer 3: Straßen (optional)"),
                optional=True,
                createByDefault=False,
            )
        )
        self.addParameter(
            QgsProcessingParameterRasterDestination(
                self.OUTPUT_OTHER_LAYER,
                self.tr("Einzellayer 4: Sonstige Landbedeckung (optional)"),
                optional=True,
                createByDefault=False,
            )
        )

    def _get_source_no_check(self, parameters, param_name, txt_layer, context):
        if txt_layer is not None:
            return txt_layer

        val = parameters.get(param_name)
        if isinstance(val, QgsProcessingFeatureSourceDefinition):
            try:
                defn = QgsProcessingFeatureSourceDefinition(val)
                defn.geometryCheck = _GEOM_NO_CHECK
                return self.parameterAsSource({param_name: defn}, param_name, context)
            except Exception:
                pass
        return self.parameterAsSource(parameters, param_name, context)

    def _get_direct_ogr_info(self, parameters, param_name, txt_layer, target_crs, context):
        val = parameters.get(param_name)
        if isinstance(val, QgsProcessingFeatureSourceDefinition) and val.selectedFeaturesOnly:
            return None

        vl = (
            txt_layer
            if isinstance(txt_layer, QgsVectorLayer)
            else self.parameterAsVectorLayer(parameters, param_name, context)
        )
        if vl is None or not vl.isValid():
            return None
        if vl.providerType() != "ogr" or vl.isModified() or vl.subsetString():
            return None

        src_crs = vl.crs()
        if src_crs != target_crs:
            if not (src_crs.authid() and src_crs.authid() == target_crs.authid()):
                return None

        uri = vl.source()
        parts = uri.split("|")
        file_path = parts[0]
        if not os.path.exists(file_path):
            return None

        layer_name = None
        for p in parts[1:]:
            if p.startswith("layername="):
                layer_name = p[len("layername="):]
            elif p.startswith("subset="):
                return None

        return (file_path, layer_name)

    @staticmethod
    def _parse_val_or_null(raw_str, label_context):
        s = str(raw_str).strip()
        if s.upper() == "NULL":
            return np.nan
        try:
            return float(s.replace(",", "."))
        except ValueError:
            raise QgsProcessingException(
                f"Ungültiger Widerstandswert '{s}' ({label_context}). Bitte Zahl (z. B. 0.8) oder NULL angeben."
            )

    @staticmethod
    def _parse_nonneg_dist(raw_str, label_context):
        s = str(raw_str).strip()
        if not s or s.upper() in ("NONE", "NULL", "KEINE", "-"):
            return 0.0
        try:
            val = float(s.replace(",", "."))
        except ValueError:
            raise QgsProcessingException(
                f"Ungültige Beeinflussungsdistanz '{s}' ({label_context}). Bitte Zahl in Metern (≥ 0) angeben."
            )
        if val < 0.0:
            raise QgsProcessingException(
                f"Beeinflussungsdistanz darf nicht negativ sein ({label_context}: {val})."
            )
        return val

    @classmethod
    def _parse_road_entry(cls, raw_val, default_sel_num, default_unsel_num, label_context):
        """
        Parst einen Straßenkategorie-Eintrag als (dist_m, resistance_val).
        Unterstützt 'dist | res' (Textdatei), einfache Zahl (alte .txt-Dateien),
        Dict {'dist': ..., 'res': ...} sowie Listen [dist, res] (JSON).
        """
        if isinstance(raw_val, dict):
            d = cls._parse_nonneg_dist(raw_val.get("dist", 0.0), label_context)
            fallback_r = default_sel_num if d > 0.0 else default_unsel_num
            r_raw = raw_val.get("res", fallback_r)
            r = fallback_r if r_raw is None else cls._parse_val_or_null(r_raw, label_context)
            return (d, r)

        if isinstance(raw_val, (list, tuple)):
            d = cls._parse_nonneg_dist(raw_val[0] if len(raw_val) > 0 else 0.0, label_context)
            fallback_r = default_sel_num if d > 0.0 else default_unsel_num
            r = cls._parse_val_or_null(raw_val[1], label_context) if len(raw_val) > 1 else fallback_r
            return (d, r)

        s = str(raw_val).strip()
        if "|" in s:
            d_part, r_part = s.split("|", 1)
            d = cls._parse_nonneg_dist(d_part, label_context)
            r = cls._parse_val_or_null(r_part, label_context)
            return (d, r)

        d = cls._parse_nonneg_dist(s, label_context)
        r = default_sel_num if d > 0.0 else default_unsel_num
        return (d, r)

    @staticmethod
    def _parse_bool(raw_str, default_val=True):
        s = str(raw_str).strip().lower()
        if s in ("1", "true", "yes", "ja", "y", "on"):
            return True
        if s in ("0", "false", "no", "nein", "n", "off"):
            return False
        return default_val

    @staticmethod
    def _format_num_or_null(val):
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return "NULL"
        return str(val)

    @staticmethod
    def _extract_param_uri_and_name(param_val, source_obj):
        uri = ""
        name = ""
        prj = QgsProject.instance()

        raw = param_val
        if isinstance(raw, QgsProcessingFeatureSourceDefinition):
            try:
                raw = raw.source.staticValue()
            except Exception:
                raw = None

        if isinstance(raw, QgsVectorLayer):
            uri = raw.source()
            name = raw.name()
        elif isinstance(raw, str) and raw.strip():
            s = raw.strip()
            lyr = prj.mapLayer(s)
            if isinstance(lyr, QgsVectorLayer):
                uri = lyr.source()
                name = lyr.name()
            else:
                uri = s
                name = os.path.splitext(os.path.basename(s.split("|")[0]))[0]

        if not uri and source_obj is not None:
            try:
                uri = source_obj.sourceName()
            except Exception:
                uri = ""

        if not name and source_obj is not None:
            try:
                name = source_obj.sourceName()
            except Exception:
                name = ""

        return uri, name

    @staticmethod
    def _resolve_vector_source_from_txt(uri_str, name_hint, fallback_source, feedback, label):
        if not uri_str and not name_hint:
            return fallback_source

        prj = QgsProject.instance()
        for lyr in prj.mapLayers().values():
            if lyr.type() == QgsMapLayer.VectorLayer:
                if uri_str and (lyr.source() == uri_str or lyr.id() == uri_str):
                    return lyr

        base_path = uri_str.split("|")[0] if uri_str else ""
        if base_path and os.path.exists(base_path):
            vl = QgsVectorLayer(uri_str, name_hint or f"loaded_{label}", "ogr")
            if vl.isValid():
                return vl

        if name_hint:
            for lyr in prj.mapLayers().values():
                if lyr.type() == QgsMapLayer.VectorLayer and lyr.name() == name_hint:
                    return lyr

        if fallback_source is not None:
            feedback.pushInfo(
                f"Hinweis ({label}): Gespeicherter Layer '{uri_str or name_hint}' nicht gefunden – "
                "es wird der im Dialog gewählte Layer verwendet."
            )
            return fallback_source

        raise QgsProcessingException(
            f"Der in der Parameter-Textdatei hinterlegte Datensatz für '{label}' "
            f"('{uri_str or name_hint}') konnte nicht gefunden werden. "
            "Bitte im Dialog manuell auswählen oder Pfad in der .txt-Datei prüfen."
        )

    @classmethod
    def _read_parameter_txt(cls, file_path):
        if not os.path.exists(file_path):
            raise QgsProcessingException(f"Parameter-Textdatei wurde nicht gefunden: {file_path}")

        content = None
        for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
            try:
                with open(file_path, "r", encoding=enc) as f:
                    content = f.read()
                break
            except UnicodeDecodeError:
                continue
        if content is None:
            raise QgsProcessingException(f"Parameter-Textdatei konnte nicht dekodiert werden: {file_path}")

        cfg = {
            "lc_mapping_raw": {},
            "road_mapping_raw": {},
        }
        current_section = ""

        for raw_line in content.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue

            if line.startswith("[") and line.endswith("]"):
                current_section = line[1:-1].strip().upper()
                continue

            if "=" not in line:
                continue

            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip()

            if current_section == "LC_KLASSEN_ZUWEISUNG":
                cfg["lc_mapping_raw"][_format_lc_key(key)] = val
            elif current_section == "STRASSEN_KATEGORIEN_ZUWEISUNG":
                cfg["road_mapping_raw"][_format_lc_key(key)] = val
            else:
                cfg[key] = val

        return cfg

    @classmethod
    def _write_parameter_txt(cls, file_path, cfg):
        folder = os.path.dirname(file_path)
        if folder and not os.path.exists(folder):
            os.makedirs(folder, exist_ok=True)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        lc_map = cfg.get("lc_mapping", {})
        road_map = cfg.get("road_mapping", {})

        lines = [
            "# ==============================================================================",
            "# WILDÖKOLOGISCHES WIDERSTANDSMODELL - PARAMETER-DOKUMENTATION",
            f"# Erstellt am: {now_str}",
            "# Hinweis: Diese Datei kann beim Neustart des QGIS-Werkzeugs unter",
            "# '0. Optional: Gespeicherte Parameter-Textdatei (.txt) beim Neustart einlesen'",
            "# direkt wieder geladen werden.",
            "# ==============================================================================",
            "",
            "[DATENSAETZE]",
            f"INPUT_FOREST = {cfg.get('INPUT_FOREST_URI', '')}",
            f"INPUT_FOREST_NAME = {cfg.get('INPUT_FOREST_NAME', '')}",
            f"INPUT_SETTLEMENT = {cfg.get('INPUT_SETTLEMENT_URI', '')}",
            f"INPUT_SETTLEMENT_NAME = {cfg.get('INPUT_SETTLEMENT_NAME', '')}",
            f"INPUT_ROADS = {cfg.get('INPUT_ROADS_URI', '')}",
            f"INPUT_ROADS_NAME = {cfg.get('INPUT_ROADS_NAME', '')}",
            f"ROAD_FIELD = {cfg.get('ROAD_FIELD', '')}",
            f"INPUT_OTHER_LC = {cfg.get('INPUT_OTHER_LC_URI', '')}",
            f"INPUT_OTHER_LC_NAME = {cfg.get('INPUT_OTHER_LC_NAME', '')}",
            f"LC_FIELD = {cfg.get('LC_FIELD', '')}",
            f"STUDY_AREA = {cfg.get('STUDY_AREA_URI', '')}",
            f"STUDY_AREA_NAME = {cfg.get('STUDY_AREA_NAME', '')}",
            "",
            "[RASTER_UND_AUSGABE]",
            f"RESOLUTION = {cfg.get('RESOLUTION', 10.0)}",
            f"USE_RASTER_PATCHING = {cfg.get('USE_RASTER_PATCHING', True)}",
            f"APPLY_REPAIR_GEOMS = {cfg.get('APPLY_REPAIR_GEOMS', False)}",
            f"APPLY_QML_STYLE = {cfg.get('APPLY_QML_STYLE', True)}",
            f"OUTPUT_RASTER = {cfg.get('OUTPUT_RASTER', '')}",
            f"OUTPUT_FOREST_LAYER = {cfg.get('OUTPUT_FOREST_LAYER', '')}",
            f"OUTPUT_SETTLE_LAYER = {cfg.get('OUTPUT_SETTLE_LAYER', '')}",
            f"OUTPUT_ROAD_LAYER = {cfg.get('OUTPUT_ROAD_LAYER', '')}",
            f"OUTPUT_OTHER_LAYER = {cfg.get('OUTPUT_OTHER_LAYER', '')}",
            "",
            "[WALD_GEHOELZE]",
            f"SMALL_FOREST_MAX_HA = {cfg.get('SMALL_FOREST_MAX_HA', 0.5)}",
            f"SMALL_FOREST_BUF_DIST = {cfg.get('SMALL_FOREST_BUF_DIST', 25.0)}",
            f"SMALL_FOREST_VAL = {cfg.get('SMALL_FOREST_VAL', 0.05)}",
            f"FOREST_T1 = {cfg.get('FOREST_T1', 5.0)}",
            f"FOREST_T2 = {cfg.get('FOREST_T2', 25.0)}",
            f"FOREST_DIST_1 = {cfg.get('FOREST_DIST_1', 50.0)}",
            f"FOREST_DIST_2 = {cfg.get('FOREST_DIST_2', 150.0)}",
            f"FOREST_DIST_3 = {cfg.get('FOREST_DIST_3', 300.0)}",
            "",
            "[SIEDLUNGSKOERPER]",
            f"SMALL_SETTLE_MAX_HA = {cfg.get('SMALL_SETTLE_MAX_HA', 0.5)}",
            f"SMALL_SETTLE_VAL = {cfg.get('SMALL_SETTLE_VAL', 1.0)}",
            f"SETTLE_T1 = {cfg.get('SETTLE_T1', 2.0)}",
            f"SETTLE_T2 = {cfg.get('SETTLE_T2', 25.0)}",
            f"SETTLE_DIST_1 = {cfg.get('SETTLE_DIST_1', 100.0)}",
            f"SETTLE_DIST_2 = {cfg.get('SETTLE_DIST_2', 300.0)}",
            f"SETTLE_DIST_3 = {cfg.get('SETTLE_DIST_3', 600.0)}",
            "",
            "[STRASSEN]",
            f"ROAD_DIST = {cfg.get('ROAD_DIST', 100.0)}",
            f"ROAD_SELECTED_VAL = {cls._format_num_or_null(cfg.get('ROAD_SELECTED_NUM', 1.0))}",
            f"ROAD_UNSELECTED_VAL = {cls._format_num_or_null(cfg.get('ROAD_UNSELECTED_NUM', 0.8))}",
            "",
            "[STRASSEN_KATEGORIEN_ZUWEISUNG]",
            "# Format: Kategorie = Beeinflussungsdistanz [m] | Widerstandswert (0 = keine Raumwirkung)",
        ]

        for r_key, (r_dist, r_res) in road_map.items():
            lines.append(f"{r_key} = {r_dist} | {cls._format_num_or_null(r_res)}")

        lines.extend(
            [
                "",
                "[SONSTIGE_LANDBEDECKUNG]",
                f"DEFAULT_OTHER_LC_VAL = {cls._format_num_or_null(cfg.get('DEFAULT_OTHER_NUM', 0.5))}",
                "",
                "[LC_KLASSEN_ZUWEISUNG]",
            ]
        )

        for lc_key, lc_val in lc_map.items():
            lines.append(f"{lc_key} = {cls._format_num_or_null(lc_val)}")

        lines.append("")
        with open(file_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines))

    @staticmethod
    def _write_qml_style(raster_path, is_sub_layer=False):
        qml_path = os.path.splitext(raster_path)[0] + ".qml"
        if is_sub_layer:
            min_val = "0"
            items_xml = (
                '          <item alpha="255" value="0" color="#e8f5e9" label="0.00 – Kein Einfluss / Hintergrund"/>\n'
                '          <item alpha="255" value="0.01" color="#1a9641" label="0.01 – Sehr geringer Widerstand"/>\n'
                '          <item alpha="255" value="0.05" color="#38a852" label="0.05 – Kleinstwald / 25 m Buffer"/>\n'
                '          <item alpha="255" value="0.25" color="#a6d96a" label="0.25 – Geringer Widerstand"/>\n'
                '          <item alpha="255" value="0.5" color="#ffffbf" label="0.50 – Mittlerer Widerstand"/>\n'
                '          <item alpha="255" value="0.75" color="#fdae61" label="0.75 – Hoher Widerstand"/>\n'
                '          <item alpha="255" value="1" color="#d7191c" label="1.00 – Maximaler Widerstand"/>'
            )
        else:
            min_val = "0.01"
            items_xml = (
                '          <item alpha="255" value="0.01" color="#1a9641" label="0.01 – Sehr geringer Widerstand (Wald)"/>\n'
                '          <item alpha="255" value="0.05" color="#38a852" label="0.05 – Kleinstwald / 25 m Buffer"/>\n'
                '          <item alpha="255" value="0.25" color="#a6d96a" label="0.25 – Geringer Widerstand"/>\n'
                '          <item alpha="255" value="0.5" color="#ffffbf" label="0.50 – Mittlerer Widerstand"/>\n'
                '          <item alpha="255" value="0.75" color="#fdae61" label="0.75 – Hoher Widerstand"/>\n'
                '          <item alpha="255" value="1" color="#d7191c" label="1.00 – Maximaler Widerstand (Siedlung/Hauptstraße)"/>'
            )

        qml_content = f"""<!DOCTYPE qgis PUBLIC 'http://mrcc.com/qgis.dtd' 'SYSTEM'>
<qgis version="3.40.0" styleCategories="AllStyleCategories">
  <pipe>
    <rasterrenderer opacity="1" alphaBand="-1" classificationMax="1" classificationMin="{min_val}" type="singlebandpseudocolor" band="1" nodataColor="">
      <rasterTransparency/>
      <minMaxOrigin>
        <limits>None</limits>
        <extent>WholeRaster</extent>
        <statAccuracy>Estimated</statAccuracy>
        <cumulativeCutLower>0.02</cumulativeCutLower>
        <cumulativeCutUpper>0.98</cumulativeCutUpper>
        <stdDevFactor>2</stdDevFactor>
      </minMaxOrigin>
      <rastershader>
        <colorrampshader minimumValue="{min_val}" maximumValue="1" classificationMode="1" colorRampType="INTERPOLATED" clip="0" labelPrecision="2">
          <colorramp type="gradient" name="[source]">
            <Option type="Map">
              <Option type="QString" name="color1" value="26,150,65,255"/>
              <Option type="QString" name="color2" value="215,25,28,255"/>
              <Option type="QString" name="discrete" value="0"/>
              <Option type="QString" name="rampType" value="gradient"/>
              <Option type="QString" name="stops" value="0.25;166,217,106,255:0.5;255,255,191,255:0.75;253,174,97,255"/>
            </Option>
          </colorramp>
{items_xml}
        </colorrampshader>
      </rastershader>
    </rasterrenderer>
    <brightnesscontrast brightness="0" gamma="1" contrast="0"/>
    <huesaturation colorizeGreen="128" colorizeOn="0" colorizeRed="255" colorizeBlue="128" saturation="0" grayscaleMode="0" colorizeStrength="100"/>
    <rasterresampler maxOversampling="2"/>
  </pipe>
  <blendMode>0</blendMode>
</qgis>
"""
        with open(qml_path, "w", encoding="utf-8") as f:
            f.write(qml_content)
        return qml_path

    def _register_qml_post_processor(self, raster_path, qml_path, context):
        if context.willLoadLayerOnCompletion(raster_path):
            pp = _ResistanceQmlPostProcessor(qml_path)
            self._post_processors.append(pp)
            context.layerToLoadOnCompletionDetails(raster_path).setPostProcessor(pp)

    @staticmethod
    def _extract_distinct_counts(source, field_name, dataset_label):
        field_idx = source.fields().indexOf(field_name)
        if field_idx < 0:
            raise QgsProcessingException(f"Feld '{field_name}' nicht in '{dataset_label}' gefunden.")

        req = (
            _no_geom_check_request()
            .setFlags(QgsFeatureRequest.NoGeometry)
            .setSubsetOfAttributes([field_idx])
        )
        counts = {}
        for feat in source.getFeatures(req):
            key = _format_lc_key(feat[field_idx])
            counts[key] = counts.get(key, 0) + 1

        def sort_key(k):
            if k == "NULL":
                return (2, "")
            try:
                return (0, f"{float(k.replace(',', '.')):020.6f}")
            except (ValueError, TypeError):
                return (1, k.lower())

        return [(k, counts[k]) for k in sorted(counts.keys(), key=sort_key)]

    def prepareAlgorithm(self, parameters, context, feedback):
        prev_geom_check = context.invalidGeometryCheck()
        context.setInvalidGeometryCheck(_GEOM_NO_CHECK)
        try:
            return self._prepare_impl(parameters, context, feedback)
        finally:
            context.setInvalidGeometryCheck(prev_geom_check)

    def _prepare_impl(self, parameters, context, feedback):
        load_txt_path = self.parameterAsFile(parameters, self.PARAM_CONFIG_LOAD, context).strip()
        save_txt_path = self.parameterAsFileOutput(parameters, self.PARAM_CONFIG_SAVE, context).strip()

        forest_src = self._get_source_no_check(parameters, self.INPUT_FOREST, None, context)
        settle_src = self._get_source_no_check(parameters, self.INPUT_SETTLEMENT, None, context)
        road_src = self._get_source_no_check(parameters, self.INPUT_ROADS, None, context)
        other_lc_src = self._get_source_no_check(parameters, self.INPUT_OTHER_LC, None, context)
        study_src = self._get_source_no_check(parameters, self.STUDY_AREA, None, context)

        f_uri, f_name = self._extract_param_uri_and_name(parameters.get(self.INPUT_FOREST), forest_src)
        s_uri, s_name = self._extract_param_uri_and_name(parameters.get(self.INPUT_SETTLEMENT), settle_src)
        r_uri, r_name = self._extract_param_uri_and_name(parameters.get(self.INPUT_ROADS), road_src)
        o_uri, o_name = self._extract_param_uri_and_name(parameters.get(self.INPUT_OTHER_LC), other_lc_src)
        a_uri, a_name = self._extract_param_uri_and_name(parameters.get(self.STUDY_AREA), study_src)

        cfg = {
            "INPUT_FOREST_TXT_LAYER": None,
            "INPUT_SETTLEMENT_TXT_LAYER": None,
            "INPUT_ROADS_TXT_LAYER": None,
            "INPUT_OTHER_LC_TXT_LAYER": None,
            "STUDY_AREA_TXT_LAYER": None,
            "INPUT_FOREST_URI": f_uri,
            "INPUT_FOREST_NAME": f_name,
            "INPUT_SETTLEMENT_URI": s_uri,
            "INPUT_SETTLEMENT_NAME": s_name,
            "INPUT_ROADS_URI": r_uri,
            "INPUT_ROADS_NAME": r_name,
            "ROAD_FIELD": self.parameterAsString(parameters, self.ROAD_FIELD, context).strip(),
            "INPUT_OTHER_LC_URI": o_uri,
            "INPUT_OTHER_LC_NAME": o_name,
            "STUDY_AREA_URI": a_uri,
            "STUDY_AREA_NAME": a_name,
            "LC_FIELD": self.parameterAsString(parameters, self.LC_FIELD, context).strip(),
            "DEFAULT_OTHER_RAW": self.parameterAsString(parameters, self.DEFAULT_OTHER_LC_VAL, context).strip() or "0.5",
            "RESOLUTION": self.parameterAsDouble(parameters, self.RESOLUTION, context),
            "USE_RASTER_PATCHING": self.parameterAsBoolean(parameters, self.USE_RASTER_PATCHING, context),
            "APPLY_REPAIR_GEOMS": self.parameterAsBoolean(parameters, self.APPLY_REPAIR_GEOMS, context),
            "APPLY_QML_STYLE": self.parameterAsBoolean(parameters, self.APPLY_QML_STYLE, context),
            "SMALL_FOREST_MAX_HA": self.parameterAsDouble(parameters, self.SMALL_FOREST_MAX_HA, context),
            "SMALL_FOREST_BUF_DIST": self.parameterAsDouble(parameters, self.SMALL_FOREST_BUF_DIST, context),
            "SMALL_FOREST_VAL": self.parameterAsDouble(parameters, self.SMALL_FOREST_VAL, context),
            "FOREST_T1": self.parameterAsDouble(parameters, self.FOREST_T1, context),
            "FOREST_T2": self.parameterAsDouble(parameters, self.FOREST_T2, context),
            "FOREST_DIST_1": self.parameterAsDouble(parameters, self.FOREST_DIST_1, context),
            "FOREST_DIST_2": self.parameterAsDouble(parameters, self.FOREST_DIST_2, context),
            "FOREST_DIST_3": self.parameterAsDouble(parameters, self.FOREST_DIST_3, context),
            "SMALL_SETTLE_MAX_HA": self.parameterAsDouble(parameters, self.SMALL_SETTLE_MAX_HA, context),
            "SMALL_SETTLE_VAL": self.parameterAsDouble(parameters, self.SMALL_SETTLE_VAL, context),
            "SETTLE_T1": self.parameterAsDouble(parameters, self.SETTLE_T1, context),
            "SETTLE_T2": self.parameterAsDouble(parameters, self.SETTLE_T2, context),
            "SETTLE_DIST_1": self.parameterAsDouble(parameters, self.SETTLE_DIST_1, context),
            "SETTLE_DIST_2": self.parameterAsDouble(parameters, self.SETTLE_DIST_2, context),
            "SETTLE_DIST_3": self.parameterAsDouble(parameters, self.SETTLE_DIST_3, context),
            "ROAD_DIST": self.parameterAsDouble(parameters, self.ROAD_DIST, context),
            "ROAD_SELECTED_RAW": self.parameterAsString(parameters, self.ROAD_SELECTED_VAL, context).strip() or "1.0",
            "ROAD_UNSELECTED_RAW": self.parameterAsString(parameters, self.ROAD_UNSELECTED_VAL, context).strip() or "0.8",
            "OUTPUT_RASTER": self.parameterAsOutputLayer(parameters, self.OUTPUT_RASTER, context),
            "OUTPUT_FOREST_LAYER": self.parameterAsOutputLayer(parameters, self.OUTPUT_FOREST_LAYER, context),
            "OUTPUT_SETTLE_LAYER": self.parameterAsOutputLayer(parameters, self.OUTPUT_SETTLE_LAYER, context),
            "OUTPUT_ROAD_LAYER": self.parameterAsOutputLayer(parameters, self.OUTPUT_ROAD_LAYER, context),
            "OUTPUT_OTHER_LAYER": self.parameterAsOutputLayer(parameters, self.OUTPUT_OTHER_LAYER, context),
            "road_mapping": {},
            "lc_mapping": {},
        }

        loaded_lc_raw = {}
        loaded_road_raw = {}
        loaded_from_file = False

        if load_txt_path:
            feedback.pushInfo(f"Lese gespeicherte Parameter aus Textdatei ein: {load_txt_path}")
            file_cfg = self._read_parameter_txt(load_txt_path)
            loaded_from_file = True

            layer_mappings = [
                ("INPUT_FOREST", "INPUT_FOREST_NAME", "INPUT_FOREST_TXT_LAYER", "INPUT_FOREST_URI", forest_src, "Waldgebiete/Gehölze"),
                ("INPUT_SETTLEMENT", "INPUT_SETTLEMENT_NAME", "INPUT_SETTLEMENT_TXT_LAYER", "INPUT_SETTLEMENT_URI", settle_src, "Siedlungskörper"),
                ("INPUT_ROADS", "INPUT_ROADS_NAME", "INPUT_ROADS_TXT_LAYER", "INPUT_ROADS_URI", road_src, "Straßen"),
                ("INPUT_OTHER_LC", "INPUT_OTHER_LC_NAME", "INPUT_OTHER_LC_TXT_LAYER", "INPUT_OTHER_LC_URI", other_lc_src, "Sonstige Landbedeckung"),
                ("STUDY_AREA", "STUDY_AREA_NAME", "STUDY_AREA_TXT_LAYER", "STUDY_AREA_URI", study_src, "Untersuchungsgebiet"),
            ]
            resolved_sources = {}
            for k_uri, k_name, k_txt_lyr, k_cfg_uri, cur_src, lbl in layer_mappings:
                if file_cfg.get(k_uri) or file_cfg.get(k_name):
                    res = self._resolve_vector_source_from_txt(
                        file_cfg.get(k_uri, ""), file_cfg.get(k_name, ""), cur_src, feedback, lbl
                    )
                    if res is not None:
                        resolved_sources[k_uri] = res
                        cfg[k_txt_lyr] = res
                        cfg[k_cfg_uri], cfg[k_name] = self._extract_param_uri_and_name(res, res)

            forest_src = resolved_sources.get("INPUT_FOREST", forest_src)
            settle_src = resolved_sources.get("INPUT_SETTLEMENT", settle_src)
            road_src = resolved_sources.get("INPUT_ROADS", road_src)
            other_lc_src = resolved_sources.get("INPUT_OTHER_LC", other_lc_src)
            study_src = resolved_sources.get("STUDY_AREA", study_src)

            if file_cfg.get("ROAD_FIELD"):
                cfg["ROAD_FIELD"] = file_cfg["ROAD_FIELD"]
            if file_cfg.get("LC_FIELD"):
                cfg["LC_FIELD"] = file_cfg["LC_FIELD"]
            if file_cfg.get("DEFAULT_OTHER_LC_VAL"):
                cfg["DEFAULT_OTHER_RAW"] = file_cfg["DEFAULT_OTHER_LC_VAL"]
            if file_cfg.get("ROAD_SELECTED_VAL"):
                cfg["ROAD_SELECTED_RAW"] = file_cfg["ROAD_SELECTED_VAL"]
            elif file_cfg.get("ROAD_INTERIOR_VAL"):
                cfg["ROAD_SELECTED_RAW"] = file_cfg["ROAD_INTERIOR_VAL"]
            if file_cfg.get("ROAD_UNSELECTED_VAL"):
                cfg["ROAD_UNSELECTED_RAW"] = file_cfg["ROAD_UNSELECTED_VAL"]
            if "APPLY_QML_STYLE" in file_cfg:
                cfg["APPLY_QML_STYLE"] = self._parse_bool(file_cfg["APPLY_QML_STYLE"], True)
            if "USE_RASTER_PATCHING" in file_cfg:
                cfg["USE_RASTER_PATCHING"] = self._parse_bool(file_cfg["USE_RASTER_PATCHING"], True)

            for fk in [
                "RESOLUTION",
                "SMALL_FOREST_MAX_HA",
                "SMALL_FOREST_BUF_DIST",
                "SMALL_FOREST_VAL",
                "FOREST_T1",
                "FOREST_T2",
                "FOREST_DIST_1",
                "FOREST_DIST_2",
                "FOREST_DIST_3",
                "SMALL_SETTLE_MAX_HA",
                "SMALL_SETTLE_VAL",
                "SETTLE_T1",
                "SETTLE_T2",
                "SETTLE_DIST_1",
                "SETTLE_DIST_2",
                "SETTLE_DIST_3",
                "ROAD_DIST",
            ]:
                if fk in file_cfg and file_cfg[fk] != "":
                    try:
                        cfg[fk] = float(file_cfg[fk].replace(",", "."))
                    except ValueError:
                        raise QgsProcessingException(
                            f"Ungültiger Zahlenwert '{file_cfg[fk]}' für Parameter '{fk}' in {load_txt_path}."
                        )

            loaded_lc_raw = file_cfg.get("lc_mapping_raw", {})
            loaded_road_raw = file_cfg.get("road_mapping_raw", {})
            feedback.pushInfo(
                f"Parameter aus '{os.path.basename(load_txt_path)}' geladen "
                f"({len(loaded_road_raw)} Straßenkategorien, {len(loaded_lc_raw)} LC-Zuweisungen, "
                f"Auflösung={cfg['RESOLUTION']}m)."
            )

        missing_inputs = [
            lbl
            for src, lbl in [
                (forest_src, "1. Waldgebiete / Gehölze"),
                (settle_src, "2. Siedlungskörper"),
                (road_src, "3. Straßen"),
                (other_lc_src, "4. Sonstige Landbedeckung"),
                (study_src, "Untersuchungsgebiet"),
            ]
            if src is None
        ]
        if missing_inputs:
            raise QgsProcessingException(
                self.tr(
                    "Folgende Pflicht-Datensätze fehlen (bitte auswählen oder über eine Parameter-Textdatei laden): "
                    + ", ".join(missing_inputs)
                )
            )

        if cfg["FOREST_T1"] > cfg["FOREST_T2"]:
            raise QgsProcessingException(self.tr("[Wald] Schwellenwert 1 darf nicht größer als Schwellenwert 2 sein."))
        if cfg["SETTLE_T1"] > cfg["SETTLE_T2"]:
            raise QgsProcessingException(self.tr("[Siedlung] Schwellenwert 1 darf nicht größer als Schwellenwert 2 sein."))

        cfg["ROAD_SELECTED_NUM"] = self._parse_val_or_null(
            cfg["ROAD_SELECTED_RAW"], "Standard-Widerstandswert selektierte Straßen"
        )
        cfg["ROAD_UNSELECTED_NUM"] = self._parse_val_or_null(
            cfg["ROAD_UNSELECTED_RAW"], "Standard-Widerstandswert nicht selektierte Straßen"
        )
        cfg["DEFAULT_OTHER_NUM"] = self._parse_val_or_null(cfg["DEFAULT_OTHER_RAW"], "Standard-Vorbelegung")

        road_field = cfg["ROAD_FIELD"]
        lc_field = cfg["LC_FIELD"]
        if not lc_field:
            raise QgsProcessingException(self.tr("Bitte wählen Sie ein Klassenfeld für 'Sonstige Landbedeckung' aus."))

        road_json_raw = self.parameterAsString(parameters, self.ROAD_MAPPING_JSON, context).strip()
        lc_json_raw = self.parameterAsString(parameters, self.LC_MAPPING_JSON, context).strip()

        road_override = None
        if road_json_raw:
            try:
                raw_rd = json.loads(road_json_raw)
            except Exception as e:
                raise QgsProcessingException(self.tr(f"Ungültiges JSON in Straßenkategorien-Zuweisung: {e}"))
            road_override = {
                _format_lc_key(k): self._parse_road_entry(
                    v, cfg["ROAD_SELECTED_NUM"], cfg["ROAD_UNSELECTED_NUM"], f"Straßenkategorie '{k}'"
                )
                for k, v in raw_rd.items()
            }

        lc_override = None
        if lc_json_raw:
            try:
                raw_lc = json.loads(lc_json_raw)
            except Exception as e:
                raise QgsProcessingException(self.tr(f"Ungültiges JSON in LC-Vorab-Zuweisung: {e}"))
            lc_override = {
                _format_lc_key(k): self._parse_val_or_null(v, f"LC-Klasse '{k}'")
                for k, v in raw_lc.items()
            }

        if lc_override is not None and (not road_field or road_override is not None):
            cfg["lc_mapping"] = lc_override
            cfg["road_mapping"] = road_override if road_override is not None else {}
            if save_txt_path:
                self._write_parameter_txt(save_txt_path, cfg)
                feedback.pushInfo(f"Parameter-Dokumentation gespeichert: {save_txt_path}")
            self._active_cfg = cfg
            return True

        distinct_road_items = []
        if road_field:
            distinct_road_items = self._extract_distinct_counts(road_src, road_field, "Straßen")
            feedback.pushInfo(
                f"Ausgelesene distinct Straßenkategorien in Spalte '{road_field}' ({len(distinct_road_items)} Kategorien): "
                + ", ".join([f"{k} ({cnt}x)" for k, cnt in distinct_road_items])
            )
            if len(distinct_road_items) > 500:
                raise QgsProcessingException(
                    self.tr(
                        f"Die Straßenspalte '{road_field}' enthält {len(distinct_road_items)} eindeutige Werte (> 500). "
                        "Bitte prüfen Sie, ob die richtige Kategorienspalte gewählt wurde."
                    )
                )
        else:
            feedback.pushInfo(
                f"Hinweis: Kein Straßenkategorie-Feld gewählt – alle Straßen nutzen einheitlich "
                f"{cfg['ROAD_DIST']} m (Widerstand {self._format_num_or_null(cfg['ROAD_SELECTED_NUM'])})."
            )

        distinct_lc_items = self._extract_distinct_counts(other_lc_src, lc_field, "Sonstige Landbedeckung")
        feedback.pushInfo(
            f"Ausgelesene distinct LC-Klassen in Spalte '{lc_field}' ({len(distinct_lc_items)} Klassen): "
            + ", ".join([f"{k} ({cnt}x)" for k, cnt in distinct_lc_items])
        )
        if len(distinct_lc_items) > 500:
            raise QgsProcessingException(
                self.tr(
                    f"Die Spalte '{lc_field}' enthält {len(distinct_lc_items)} eindeutige Werte (> 500). "
                    "Bitte prüfen Sie, ob die richtige Klassenspalte gewählt wurde."
                )
            )

        app = QApplication.instance()
        if app is None:
            if loaded_lc_raw or lc_override is not None:
                cfg["lc_mapping"] = (
                    lc_override
                    if lc_override is not None
                    else {k: self._parse_val_or_null(v, f"LC-Klasse '{k}'") for k, v in loaded_lc_raw.items()}
                )
                cfg["road_mapping"] = (
                    road_override
                    if road_override is not None
                    else {
                        k: self._parse_road_entry(
                            v, cfg["ROAD_SELECTED_NUM"], cfg["ROAD_UNSELECTED_NUM"], f"Straßenkategorie '{k}'"
                        )
                        for k, v in loaded_road_raw.items()
                    }
                )
                if save_txt_path:
                    self._write_parameter_txt(save_txt_path, cfg)
                self._active_cfg = cfg
                return True
            raise QgsProcessingException(
                self.tr("Keine GUI verfügbar. Bitte für Batch-Läufe eine Parameter-Textdatei oder JSON angeben.")
            )

        try:
            btn_ok = QDialogButtonBox.StandardButton.Ok
            btn_cancel = QDialogButtonBox.StandardButton.Cancel
            accepted_code = QDialog.DialogCode.Accepted
            header_stretch = QHeaderView.ResizeMode.Stretch
            header_resize = QHeaderView.ResizeMode.ResizeToContents
            item_editable = Qt.ItemFlag.ItemIsEditable
            item_checkable = Qt.ItemFlag.ItemIsUserCheckable
            item_enabled = Qt.ItemFlag.ItemIsEnabled
            chk_checked = Qt.CheckState.Checked
            chk_unchecked = Qt.CheckState.Unchecked
            orient_vertical = Qt.Orientation.Vertical
            app_modal = Qt.WindowModality.ApplicationModal
            msg_yes = QMessageBox.StandardButton.Yes
            msg_no = QMessageBox.StandardButton.No
        except AttributeError:
            btn_ok = QDialogButtonBox.Ok
            btn_cancel = QDialogButtonBox.Cancel
            accepted_code = QDialog.Accepted
            header_stretch = QHeaderView.Stretch
            header_resize = QHeaderView.ResizeToContents
            item_editable = Qt.ItemIsEditable
            item_checkable = Qt.ItemIsUserCheckable
            item_enabled = Qt.ItemIsEnabled
            chk_checked = Qt.Checked
            chk_unchecked = Qt.Unchecked
            orient_vertical = Qt.Vertical
            app_modal = Qt.ApplicationModal
            msg_yes = QMessageBox.Yes
            msg_no = QMessageBox.No

        parent_win = None
        if _qgis_iface is not None:
            try:
                parent_win = _qgis_iface.mainWindow()
            except Exception:
                parent_win = None

        dlg = QDialog(parent_win)
        dlg.setWindowTitle(
            self.tr("Schritt 2: Straßenkategorien (Distanz & Widerstand) & Sonstige LC zuweisen")
        )
        dlg.setWindowModality(app_modal)
        dlg.resize(860, 700 if distinct_road_items else 520)

        main_layout = QVBoxLayout(dlg)
        if loaded_from_file:
            main_layout.addWidget(
                QLabel(f"Werte wurden aus '{os.path.basename(load_txt_path)}' vorbelegt:")
            )

        splitter = QSplitter(orient_vertical, dlg)
        main_layout.addWidget(splitter)

        res_presets = ["0.0", "0.1", "0.2", "0.3", "0.4", "0.5", "0.6", "0.7", "0.8", "0.9", "1.0", "NULL"]

        # --- BEREICH A: STRASSENKATEGORIEN (DISTANZ + WIDERSTANDSWERT) ---
        road_table = None
        if distinct_road_items:
            road_pane = QWidget(splitter)
            road_layout = QVBoxLayout(road_pane)
            road_layout.setContentsMargins(0, 0, 0, 4)

            sel_res_str = self._format_num_or_null(cfg["ROAD_SELECTED_NUM"])
            unsel_res_str = self._format_num_or_null(cfg["ROAD_UNSELECTED_NUM"])

            road_header_bar = QHBoxLayout()
            road_header_bar.addWidget(
                QLabel(
                    f"<b>Straßenkategorien aus '{road_field}' ({len(distinct_road_items)}):</b> "
                    f"Selektierte Kategorien erhalten Distanz & Widerstandswert (Standard {sel_res_str}); "
                    f"nicht selektierte erhalten keine Raumwirkung und Standard-Widerstand {unsel_res_str} (anpassbar):"
                )
            )
            btn_road_all = QPushButton(self.tr("Alle"), road_pane)
            btn_road_none = QPushButton(self.tr("Keine"), road_pane)
            road_header_bar.addWidget(btn_road_all)
            road_header_bar.addWidget(btn_road_none)
            road_layout.addLayout(road_header_bar)

            road_table = QTableWidget(len(distinct_road_items), 5, road_pane)
            road_table.setHorizontalHeaderLabels(
                [
                    self.tr("Raumwirkung"),
                    self.tr("Straßenkategorie (distinct)"),
                    self.tr("Anzahl Polygone"),
                    self.tr("Beeinflussungsdistanz [m]"),
                    self.tr("Widerstandswert (0.0–1.0 / NULL)"),
                ]
            )
            road_table.horizontalHeader().setSectionResizeMode(0, header_resize)
            road_table.horizontalHeader().setSectionResizeMode(1, header_stretch)
            road_table.horizontalHeader().setSectionResizeMode(2, header_resize)
            road_table.horizontalHeader().setSectionResizeMode(3, header_stretch)
            road_table.horizontalHeader().setSectionResizeMode(4, header_stretch)

            dist_presets = ["0", "25", "50", "75", "100", "150", "200", "250", "300", "400", "500"]
            default_road_dist_str = str(cfg["ROAD_DIST"] if cfg["ROAD_DIST"] > 0 else 100.0)
            sync_guard = {"busy": False}

            for row_idx, (r_key, r_cnt) in enumerate(distinct_road_items):
                init_dist = 0.0
                init_res = cfg["ROAD_UNSELECTED_NUM"]
                if road_override is not None and r_key in road_override:
                    init_dist, init_res = road_override[r_key]
                elif r_key in loaded_road_raw:
                    init_dist, init_res = self._parse_road_entry(
                        loaded_road_raw[r_key],
                        cfg["ROAD_SELECTED_NUM"],
                        cfg["ROAD_UNSELECTED_NUM"],
                        f"Straßenkategorie '{r_key}'",
                    )

                chk_item = QTableWidgetItem("")
                chk_item.setFlags((chk_item.flags() | item_checkable | item_enabled) & ~item_editable)
                chk_item.setCheckState(chk_checked if init_dist > 0.0 else chk_unchecked)
                road_table.setItem(row_idx, 0, chk_item)

                key_item = QTableWidgetItem(r_key)
                key_item.setFlags(key_item.flags() & ~item_editable)
                road_table.setItem(row_idx, 1, key_item)

                cnt_item = QTableWidgetItem(str(r_cnt))
                cnt_item.setFlags(cnt_item.flags() & ~item_editable)
                road_table.setItem(row_idx, 2, cnt_item)

                dist_combo = QComboBox(road_table)
                dist_combo.setEditable(True)
                dist_combo.addItems(dist_presets)
                dist_combo.setCurrentText(str(init_dist) if init_dist > 0.0 else "0")

                res_combo = QComboBox(road_table)
                res_combo.setEditable(True)
                res_combo.addItems(res_presets)
                res_combo.setCurrentText(self._format_num_or_null(init_res))

                def _make_dist_handler(r_i):
                    def _on_text_changed(txt):
                        if sync_guard["busy"]:
                            return
                        sync_guard["busy"] = True
                        try:
                            val_f = float(txt.strip().replace(",", "."))
                            it = road_table.item(r_i, 0)
                            r_cmb = road_table.cellWidget(r_i, 4)
                            if it is not None:
                                was_checked = it.checkState() == chk_checked
                                now_checked = val_f > 0.0
                                it.setCheckState(chk_checked if now_checked else chk_unchecked)
                                if r_cmb is not None and now_checked != was_checked:
                                    cur_r = r_cmb.currentText().strip()
                                    if now_checked and cur_r == unsel_res_str:
                                        r_cmb.setCurrentText(sel_res_str)
                                    elif (not now_checked) and cur_r == sel_res_str:
                                        r_cmb.setCurrentText(unsel_res_str)
                        except ValueError:
                            pass
                        finally:
                            sync_guard["busy"] = False
                    return _on_text_changed

                dist_combo.currentTextChanged.connect(_make_dist_handler(row_idx))
                road_table.setCellWidget(row_idx, 3, dist_combo)
                road_table.setCellWidget(row_idx, 4, res_combo)

            def _on_road_item_changed(item):
                if sync_guard["busy"] or item.column() != 0:
                    return
                sync_guard["busy"] = True
                try:
                    d_cmb = road_table.cellWidget(item.row(), 3)
                    r_cmb = road_table.cellWidget(item.row(), 4)
                    if item.checkState() == chk_checked:
                        if d_cmb is not None:
                            try:
                                cur_v = float(d_cmb.currentText().strip().replace(",", "."))
                            except ValueError:
                                cur_v = 0.0
                            if cur_v <= 0.0:
                                d_cmb.setCurrentText(default_road_dist_str)
                        if r_cmb is not None and r_cmb.currentText().strip() == unsel_res_str:
                            r_cmb.setCurrentText(sel_res_str)
                    else:
                        if d_cmb is not None:
                            d_cmb.setCurrentText("0")
                        if r_cmb is not None and r_cmb.currentText().strip() == sel_res_str:
                            r_cmb.setCurrentText(unsel_res_str)
                finally:
                    sync_guard["busy"] = False

            road_table.itemChanged.connect(_on_road_item_changed)

            def _select_all_roads():
                sync_guard["busy"] = True
                try:
                    for r_i in range(road_table.rowCount()):
                        road_table.item(r_i, 0).setCheckState(chk_checked)
                        d_cmb = road_table.cellWidget(r_i, 3)
                        r_cmb = road_table.cellWidget(r_i, 4)
                        try:
                            cur_v = float(d_cmb.currentText().strip().replace(",", "."))
                        except ValueError:
                            cur_v = 0.0
                        if cur_v <= 0.0:
                            d_cmb.setCurrentText(default_road_dist_str)
                        if r_cmb.currentText().strip() == unsel_res_str:
                            r_cmb.setCurrentText(sel_res_str)
                finally:
                    sync_guard["busy"] = False

            def _select_no_roads():
                sync_guard["busy"] = True
                try:
                    for r_i in range(road_table.rowCount()):
                        road_table.item(r_i, 0).setCheckState(chk_unchecked)
                        road_table.cellWidget(r_i, 3).setCurrentText("0")
                        r_cmb = road_table.cellWidget(r_i, 4)
                        if r_cmb.currentText().strip() == sel_res_str:
                            r_cmb.setCurrentText(unsel_res_str)
                finally:
                    sync_guard["busy"] = False

            btn_road_all.clicked.connect(_select_all_roads)
            btn_road_none.clicked.connect(_select_no_roads)

            road_layout.addWidget(road_table)
            splitter.addWidget(road_pane)

        # --- BEREICH B: SONSTIGE LANDBEDECKUNG ---
        lc_pane = QWidget(splitter)
        lc_layout = QVBoxLayout(lc_pane)
        lc_layout.setContentsMargins(0, 4, 0, 0)
        lc_layout.addWidget(
            QLabel(
                f"<b>Sonstige Landbedeckung aus '{lc_field}' ({len(distinct_lc_items)}):</b> "
                "Widerstandswert (0.0–1.0) oder NULL zuweisen:"
            )
        )

        lc_table = QTableWidget(len(distinct_lc_items), 3, lc_pane)
        lc_table.setHorizontalHeaderLabels(
            [
                self.tr("LC-Klasse (distinct)"),
                self.tr("Anzahl Polygone"),
                self.tr("Widerstandswert (0.0–1.0 oder NULL)"),
            ]
        )
        lc_table.horizontalHeader().setSectionResizeMode(0, header_stretch)
        lc_table.horizontalHeader().setSectionResizeMode(1, header_resize)
        lc_table.horizontalHeader().setSectionResizeMode(2, header_stretch)

        for row_idx, (lc_key, feat_count) in enumerate(distinct_lc_items):
            key_item = QTableWidgetItem(lc_key)
            key_item.setFlags(key_item.flags() & ~item_editable)
            lc_table.setItem(row_idx, 0, key_item)

            cnt_item = QTableWidgetItem(str(feat_count))
            cnt_item.setFlags(cnt_item.flags() & ~item_editable)
            lc_table.setItem(row_idx, 1, cnt_item)

            combo = QComboBox(lc_table)
            combo.setEditable(True)
            combo.addItems(res_presets)
            if lc_override is not None and lc_key in lc_override:
                init_lc = self._format_num_or_null(lc_override[lc_key])
            else:
                init_lc = str(loaded_lc_raw.get(lc_key, cfg["DEFAULT_OTHER_RAW"]))
            combo.setCurrentText(init_lc)
            lc_table.setCellWidget(row_idx, 2, combo)

        lc_layout.addWidget(lc_table)
        splitter.addWidget(lc_pane)

        bottom_bar = QHBoxLayout()
        btn_save_params = QPushButton(self.tr("Parameter in Textdatei speichern..."), dlg)
        bottom_bar.addWidget(btn_save_params)
        bottom_bar.addStretch()
        buttons = QDialogButtonBox(btn_ok | btn_cancel, dlg)
        bottom_bar.addWidget(buttons)
        main_layout.addLayout(bottom_bar)

        already_saved = {"flag": False}

        def suggested_txt_path():
            if save_txt_path:
                return save_txt_path
            out_r = cfg.get("OUTPUT_RASTER", "")
            if out_r and not out_r.startswith("TEMPORARY_OUTPUT") and not out_r.startswith("memory:"):
                return f"{os.path.splitext(out_r)[0]}_parameter.txt"
            return "widerstandsmodell_parameter.txt"

        def read_all_tables():
            lc_res = {}
            for r in range(lc_table.rowCount()):
                k_txt = lc_table.item(r, 0).text().strip()
                v_txt = lc_table.cellWidget(r, 2).currentText().strip()
                lc_res[k_txt] = self._parse_val_or_null(v_txt, f"LC-Klasse '{k_txt}'")

            road_res = {}
            if road_table is not None:
                for r in range(road_table.rowCount()):
                    k_txt = road_table.item(r, 1).text().strip()
                    is_checked = road_table.item(r, 0).checkState() == chk_checked
                    d_val = (
                        self._parse_nonneg_dist(
                            road_table.cellWidget(r, 3).currentText().strip(),
                            f"Straßenkategorie '{k_txt}' (Distanz)",
                        )
                        if is_checked
                        else 0.0
                    )
                    r_val = self._parse_val_or_null(
                        road_table.cellWidget(r, 4).currentText().strip(),
                        f"Straßenkategorie '{k_txt}' (Widerstandswert)",
                    )
                    road_res[k_txt] = (d_val, r_val)
            return road_res, lc_res

        def prompt_and_save_txt():
            try:
                cfg["road_mapping"], cfg["lc_mapping"] = read_all_tables()
            except QgsProcessingException as err:
                QMessageBox.warning(dlg, self.tr("Ungültiger Wert"), str(err))
                return False

            chosen_path, _ = QFileDialog.getSaveFileName(
                dlg,
                self.tr("Alle Parameter in Textdatei dokumentieren & speichern"),
                suggested_txt_path(),
                self.tr("Textdatei (*.txt)"),
            )
            if chosen_path:
                if not chosen_path.lower().endswith(".txt"):
                    chosen_path += ".txt"
                self._write_parameter_txt(chosen_path, cfg)
                already_saved["flag"] = True
                feedback.pushInfo(f"Parameter-Dokumentation gespeichert: {chosen_path}")
                QMessageBox.information(
                    dlg,
                    self.tr("Parameter gespeichert"),
                    self.tr(f"Alle Parameter wurden erfolgreich gespeichert unter:\n{chosen_path}"),
                )
                return True
            return False

        btn_save_params.clicked.connect(prompt_and_save_txt)

        def on_accept():
            try:
                cfg["road_mapping"], cfg["lc_mapping"] = read_all_tables()
            except QgsProcessingException as err:
                QMessageBox.warning(dlg, self.tr("Ungültiger Wert"), str(err))
                return
            dlg.accept()

        buttons.accepted.connect(on_accept)
        buttons.rejected.connect(dlg.reject)

        dlg.raise_()
        dlg.activateWindow()

        exec_fn = getattr(dlg, "exec", getattr(dlg, "exec_", None))
        if exec_fn() != accepted_code:
            feedback.pushInfo("Berechnung durch Benutzer abgebrochen.")
            return False

        if save_txt_path and not already_saved["flag"]:
            self._write_parameter_txt(save_txt_path, cfg)
            already_saved["flag"] = True
            feedback.pushInfo(f"Parameter-Dokumentation gespeichert: {save_txt_path}")

        if not already_saved["flag"]:
            reply = QMessageBox.question(
                parent_win,
                self.tr("Parameter-Dokumentation speichern"),
                self.tr(
                    "Möchten Sie alle verwendeten Parameter (inkl. Straßenkategorien & LC-Zuweisungen) "
                    "jetzt in einer Textdatei (.txt) dokumentieren und speichern?"
                ),
                msg_yes | msg_no,
                msg_yes,
            )
            if reply == msg_yes:
                chosen_path, _ = QFileDialog.getSaveFileName(
                    parent_win,
                    self.tr("Parameter-Dokumentation speichern"),
                    suggested_txt_path(),
                    self.tr("Textdatei (*.txt)"),
                )
                if chosen_path:
                    if not chosen_path.lower().endswith(".txt"):
                        chosen_path += ".txt"
                    self._write_parameter_txt(chosen_path, cfg)
                    feedback.pushInfo(f"Parameter-Dokumentation gespeichert: {chosen_path}")

        self._active_cfg = cfg
        if cfg["road_mapping"]:
            active_r = [
                f"{k} -> {d:g} m / R={self._format_num_or_null(r)}"
                for k, (d, r) in cfg["road_mapping"].items()
                if d > 0.0
            ]
            inactive_r = [
                f"{k} (R={self._format_num_or_null(r)})"
                for k, (d, r) in cfg["road_mapping"].items()
                if d <= 0.0
            ]
            feedback.pushInfo(
                "Straßen mit Raumwirkung: "
                + (", ".join(active_r) if active_r else "Keine")
                + (f" | Ohne Raumwirkung: {', '.join(inactive_r)}" if inactive_r else "")
            )
        feedback.pushInfo(
            "Zugewiesene LC-Widerstandswerte: "
            + ", ".join([f"{k} -> {'NULL' if np.isnan(v) else v}" for k, v in cfg["lc_mapping"].items()])
        )
        return True

    # -------------------------------------------------------------------------
    # HOCHOPTIMIERTE GEOMETRIE- & RASTER-HILFSMETHODEN (OHNE SCIPY-ABHÄNGIGKEIT)
    # -------------------------------------------------------------------------

    @staticmethod
    def _repair_geometries_structure(input_obj, context, feedback, label):
        try:
            res = processing.run(
                "native:fixgeometries",
                {
                    "INPUT": input_obj,
                    "METHOD": 1,  # 1 = Structure
                    "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
                },
                context=context,
                feedback=feedback,
                is_child_algorithm=True,
            )
        except Exception:
            res = processing.run(
                "native:fixgeometries",
                {
                    "INPUT": input_obj,
                    "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
                },
                context=context,
                feedback=feedback,
                is_child_algorithm=True,
            )

        fixed_layer = QgsProcessingUtils.mapLayerFromString(res["OUTPUT"], context)
        if fixed_layer is None:
            raise QgsProcessingException(
                f"Fehler bei 'Repair geometries (Structure)' für Datensatz '{label}'."
            )
        return fixed_layer

    @staticmethod
    def _iter_polygon_geoms(geom):
        if geom is None or geom.isEmpty():
            return ()
        if geom.type() == QgsWkbTypes.PolygonGeometry:
            return (geom,)
        return [
            p
            for p in geom.asGeometryCollection()
            if p and not p.isEmpty() and p.type() == QgsWkbTypes.PolygonGeometry
        ]

    @classmethod
    def _prefilter_reproject_and_repair(
        cls, src_obj, target_crs, clip_extent_target_crs, keep_field_names, apply_repair, context, feedback, label
    ):
        t0 = time.perf_counter()
        src_crs = _get_source_crs(src_obj)
        need_transform = src_crs != target_crs

        if need_transform:
            ct = QgsCoordinateTransform(src_crs, target_crs, context.transformContext())
            inv_ct = QgsCoordinateTransform(target_crs, src_crs, context.transformContext())
            src_rect = inv_ct.transformBoundingBox(clip_extent_target_crs)
        else:
            ct = None
            src_rect = QgsRectangle(clip_extent_target_crs)

        src_rect.scale(1.02)

        src_fields = src_obj.fields()
        keep_indices = []
        keep_qgs_fields = []
        for fn in keep_field_names:
            idx = src_fields.indexOf(fn)
            if idx < 0:
                raise QgsProcessingException(f"Feld '{fn}' in '{label}' nicht gefunden.")
            keep_indices.append(idx)
            keep_qgs_fields.append(src_fields.at(idx))

        mem_layer = QgsVectorLayer("MultiPolygon", f"pre_{label}", "memory")
        mem_layer.setCrs(target_crs)
        dp = mem_layer.dataProvider()
        if keep_qgs_fields:
            dp.addAttributes(keep_qgs_fields)
            mem_layer.updateFields()

        out_fields = mem_layer.fields()
        req = (
            _no_geom_check_request()
            .setFilterRect(src_rect)
            .setSubsetOfAttributes(keep_indices)
        )

        batch = []
        total_kept = 0
        for feat in src_obj.getFeatures(req):
            if feedback.isCanceled():
                return mem_layer
            if not feat.hasGeometry():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isEmpty():
                continue
            if need_transform:
                geom.transform(ct)

            nf = QgsFeature(out_fields)
            nf.setGeometry(geom)
            if keep_indices:
                nf.setAttributes([feat[i] for i in keep_indices])
            batch.append(nf)
            if len(batch) >= 5000:
                dp.addFeatures(batch)
                total_kept += len(batch)
                batch.clear()

        if batch:
            dp.addFeatures(batch)
            total_kept += len(batch)
            batch.clear()

        if total_kept == 0 or not apply_repair:
            mode_txt = "gefiltert (ohne Repair)" if not apply_repair else "0 relevante Objekte"
            feedback.pushInfo(f"   → {label}: {total_kept} Objekte {mode_txt} ({time.perf_counter() - t0:.2f}s).")
            return mem_layer

        fixed_layer = cls._repair_geometries_structure(mem_layer, context, feedback, label)
        feedback.pushInfo(
            f"   → {label}: {total_kept} Objekte gefiltert & mit 'Repair (Structure)' bereinigt "
            f"({time.perf_counter() - t0:.2f}s)."
        )
        return fixed_layer

    @classmethod
    def _stream_source_polygons(cls, src_obj, target_crs, clip_extent_target_crs, apply_repair, context, feedback, label):
        if apply_repair:
            fixed_layer = cls._prefilter_reproject_and_repair(
                src_obj, target_crs, clip_extent_target_crs, [], True, context, feedback, label
            )
            for feat in fixed_layer.getFeatures(_no_geom_check_request().setSubsetOfAttributes([])):
                if feedback.isCanceled():
                    break
                if feat.hasGeometry():
                    for p in cls._iter_polygon_geoms(feat.geometry()):
                        yield p
            return

        t0 = time.perf_counter()
        src_crs = _get_source_crs(src_obj)
        need_transform = src_crs != target_crs
        if need_transform:
            ct = QgsCoordinateTransform(src_crs, target_crs, context.transformContext())
            inv_ct = QgsCoordinateTransform(target_crs, src_crs, context.transformContext())
            src_rect = inv_ct.transformBoundingBox(clip_extent_target_crs)
        else:
            ct = None
            src_rect = QgsRectangle(clip_extent_target_crs)
        src_rect.scale(1.02)

        req = _no_geom_check_request().setFilterRect(src_rect).setSubsetOfAttributes([])
        cnt = 0
        for feat in src_obj.getFeatures(req):
            if feedback.isCanceled():
                break
            if not feat.hasGeometry():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isEmpty():
                continue
            if need_transform:
                geom.transform(ct)
            for p in cls._iter_polygon_geoms(geom):
                cnt += 1
                yield p
        feedback.pushInfo(f"   → {label}: {cnt} Polygone direkt gestreamt ({time.perf_counter() - t0:.2f}s).")

    @classmethod
    def _stream_source_polygons_with_attr(
        cls, src_obj, target_crs, clip_extent_target_crs, field_name, apply_repair, context, feedback, label
    ):
        if apply_repair:
            fixed_layer = cls._prefilter_reproject_and_repair(
                src_obj, target_crs, clip_extent_target_crs, [field_name], True, context, feedback, label
            )
            f_idx = fixed_layer.fields().indexOf(field_name)
            req = _no_geom_check_request().setSubsetOfAttributes([f_idx])
            for feat in fixed_layer.getFeatures(req):
                if feedback.isCanceled():
                    break
                if not feat.hasGeometry():
                    continue
                key_str = _format_lc_key(feat[f_idx])
                for p in cls._iter_polygon_geoms(feat.geometry()):
                    yield p, key_str
            return

        t0 = time.perf_counter()
        src_crs = _get_source_crs(src_obj)
        need_transform = src_crs != target_crs
        if need_transform:
            ct = QgsCoordinateTransform(src_crs, target_crs, context.transformContext())
            inv_ct = QgsCoordinateTransform(target_crs, src_crs, context.transformContext())
            src_rect = inv_ct.transformBoundingBox(clip_extent_target_crs)
        else:
            ct = None
            src_rect = QgsRectangle(clip_extent_target_crs)
        src_rect.scale(1.02)

        f_idx = src_obj.fields().indexOf(field_name)
        if f_idx < 0:
            raise QgsProcessingException(f"Feld '{field_name}' in '{label}' nicht gefunden.")
        req = _no_geom_check_request().setFilterRect(src_rect).setSubsetOfAttributes([f_idx])
        cnt = 0
        for feat in src_obj.getFeatures(req):
            if feedback.isCanceled():
                break
            if not feat.hasGeometry():
                continue
            geom = QgsGeometry(feat.geometry())
            if geom.isEmpty():
                continue
            if need_transform:
                geom.transform(ct)
            key_str = _format_lc_key(feat[f_idx])
            for p in cls._iter_polygon_geoms(geom):
                cnt += 1
                yield p, key_str
        feedback.pushInfo(f"   → {label}: {cnt} Polygone direkt gestreamt ({time.perf_counter() - t0:.2f}s).")

    @staticmethod
    def _rasterize_ogr_direct_binary(
        file_path, layer_name, cols, rows, geotransform, srs_wkt, search_extent, feedback, label
    ):
        t0 = time.perf_counter()
        ogr_ds = ogr.Open(file_path)
        if ogr_ds is None:
            return None

        ogr_layer = ogr_ds.GetLayerByName(layer_name) if layer_name else ogr_ds.GetLayer(0)
        if ogr_layer is None:
            ogr_ds = None
            return None

        ogr_layer.SetSpatialFilterRect(
            search_extent.xMinimum(),
            search_extent.yMinimum(),
            search_extent.xMaximum(),
            search_extent.yMaximum(),
        )

        raster_drv = gdal.GetDriverByName("MEM")
        rds = raster_drv.Create("", cols, rows, 1, gdal.GDT_Byte)
        rds.SetGeoTransform(geotransform)
        rds.SetProjection(srs_wkt)
        band = rds.GetRasterBand(1)
        band.Fill(0)

        gdal.RasterizeLayer(rds, [1], ogr_layer, burn_values=[1])
        arr = band.ReadAsArray().astype(np.uint8, copy=False)
        rds = None
        ogr_ds = None
        feedback.pushInfo(
            f"   → {label}: Direkt in C++ (OGR→GDAL) gerastert ({time.perf_counter() - t0:.2f}s)."
        )
        return arr

    @staticmethod
    def _dissolve_layer_to_singleparts(fixed_layer, context, feedback):
        if fixed_layer is None or fixed_layer.featureCount() == 0:
            return []

        try:
            res = processing.run(
                "native:dissolve",
                {
                    "INPUT": fixed_layer,
                    "FIELD": [],
                    "SEPARATE_DISJOINT": True,
                    "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
                },
                context=context,
                feedback=feedback,
                is_child_algorithm=True,
            )
            single_layer = QgsProcessingUtils.mapLayerFromString(res["OUTPUT"], context)
        except Exception:
            res_d = processing.run(
                "native:dissolve",
                {
                    "INPUT": fixed_layer,
                    "FIELD": [],
                    "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
                },
                context=context,
                feedback=feedback,
                is_child_algorithm=True,
            )
            res_s = processing.run(
                "native:multiparttosingleparts",
                {
                    "INPUT": res_d["OUTPUT"],
                    "OUTPUT": QgsProcessing.TEMPORARY_OUTPUT,
                },
                context=context,
                feedback=feedback,
                is_child_algorithm=True,
            )
            single_layer = QgsProcessingUtils.mapLayerFromString(res_s["OUTPUT"], context)

        if single_layer is None:
            return []

        patches = []
        req = _no_geom_check_request().setSubsetOfAttributes([])
        for feat in single_layer.getFeatures(req):
            if feedback.isCanceled():
                break
            if not feat.hasGeometry():
                continue
            geom = feat.geometry()
            if geom is None or geom.isEmpty():
                continue
            if geom.type() == QgsWkbTypes.PolygonGeometry:
                if geom.isMultipart():
                    for p in geom.asGeometryCollection():
                        if p and not p.isEmpty() and p.type() == QgsWkbTypes.PolygonGeometry:
                            patches.append(QgsGeometry(p))
                else:
                    patches.append(QgsGeometry(geom))
            else:
                for p in geom.asGeometryCollection():
                    if p and not p.isEmpty() and p.type() == QgsWkbTypes.PolygonGeometry:
                        patches.append(QgsGeometry(p))
        return patches

    @staticmethod
    def _rasterize_geometries_binary(geom_iter, cols, rows, geotransform, srs_wkt):
        mem_drv = ogr.GetDriverByName("Memory")
        ogr_ds = mem_drv.CreateDataSource("mem_vec")
        srs = osr.SpatialReference()
        srs.ImportFromWkt(srs_wkt)
        ogr_layer = ogr_ds.CreateLayer("polys", srs=srs, geom_type=ogr.wkbUnknown)
        layer_defn = ogr_layer.GetLayerDefn()

        feat_count = 0
        for geom in geom_iter:
            if geom is None or geom.isEmpty():
                continue
            ogr_geom = ogr.CreateGeometryFromWkb(bytes(geom.asWkb()))
            if ogr_geom is None:
                continue
            feat = ogr.Feature(layer_defn)
            feat.SetGeometry(ogr_geom)
            ogr_layer.CreateFeature(feat)
            feat_count += 1

        if feat_count == 0:
            ogr_ds = None
            return np.zeros((rows, cols), dtype=np.uint8)

        raster_drv = gdal.GetDriverByName("MEM")
        rds = raster_drv.Create("", cols, rows, 1, gdal.GDT_Byte)
        rds.SetGeoTransform(geotransform)
        rds.SetProjection(srs_wkt)
        band = rds.GetRasterBand(1)
        band.Fill(0)

        gdal.RasterizeLayer(rds, [1], ogr_layer, burn_values=[1])
        arr = band.ReadAsArray().astype(np.uint8, copy=False)
        rds = None
        ogr_ds = None
        return arr

    @staticmethod
    def _rasterize_geometries_byte(geoms_and_vals, cols, rows, geotransform, srs_wkt, init_val=0):
        mem_drv = ogr.GetDriverByName("Memory")
        ogr_ds = mem_drv.CreateDataSource("mem_vec")
        srs = osr.SpatialReference()
        srs.ImportFromWkt(srs_wkt)
        ogr_layer = ogr_ds.CreateLayer("polys", srs=srs, geom_type=ogr.wkbUnknown)
        ogr_layer.CreateField(ogr.FieldDefn("val", ogr.OFTInteger))
        layer_defn = ogr_layer.GetLayerDefn()

        for geom, val in geoms_and_vals:
            if geom is None or geom.isEmpty():
                continue
            ogr_geom = ogr.CreateGeometryFromWkb(bytes(geom.asWkb()))
            if ogr_geom is None:
                continue
            feat = ogr.Feature(layer_defn)
            feat.SetField("val", int(val))
            feat.SetGeometry(ogr_geom)
            ogr_layer.CreateFeature(feat)

        raster_drv = gdal.GetDriverByName("MEM")
        rds = raster_drv.Create("", cols, rows, 1, gdal.GDT_Byte)
        rds.SetGeoTransform(geotransform)
        rds.SetProjection(srs_wkt)
        band = rds.GetRasterBand(1)
        band.Fill(int(init_val))

        if ogr_layer.GetFeatureCount() > 0:
            gdal.RasterizeLayer(rds, [1], ogr_layer, options=["ATTRIBUTE=val"])

        arr = band.ReadAsArray().astype(np.uint8, copy=False)
        rds = None
        ogr_ds = None
        return arr

    @staticmethod
    def _rasterize_geometries_float(geoms_and_vals, cols, rows, geotransform, srs_wkt, init_val=0.0):
        mem_drv = ogr.GetDriverByName("Memory")
        ogr_ds = mem_drv.CreateDataSource("mem_vec")
        srs = osr.SpatialReference()
        srs.ImportFromWkt(srs_wkt)
        ogr_layer = ogr_ds.CreateLayer("polys", srs=srs, geom_type=ogr.wkbUnknown)
        ogr_layer.CreateField(ogr.FieldDefn("val", ogr.OFTReal))
        layer_defn = ogr_layer.GetLayerDefn()

        for geom, val in geoms_and_vals:
            if geom is None or geom.isEmpty():
                continue
            ogr_geom = ogr.CreateGeometryFromWkb(bytes(geom.asWkb()))
            if ogr_geom is None:
                continue
            feat = ogr.Feature(layer_defn)
            feat.SetField("val", float(val))
            feat.SetGeometry(ogr_geom)
            ogr_layer.CreateFeature(feat)

        raster_drv = gdal.GetDriverByName("MEM")
        rds = raster_drv.Create("", cols, rows, 1, gdal.GDT_Float32)
        rds.SetGeoTransform(geotransform)
        rds.SetProjection(srs_wkt)
        band = rds.GetRasterBand(1)
        band.Fill(float(init_val))

        if ogr_layer.GetFeatureCount() > 0:
            gdal.RasterizeLayer(rds, [1], ogr_layer, options=["ATTRIBUTE=val"])

        arr = band.ReadAsArray().astype(np.float32, copy=False)
        rds = None
        ogr_ds = None
        return arr

    @staticmethod
    def _classify_mask_connected_components_rle(
        mask_u8, resolution, small_max_ha, small_inclusive, t1, t2
    ):
        rows, cols = mask_u8.shape
        if not np.any(mask_u8):
            return np.zeros((rows, cols), dtype=np.uint8), 0, [0, 0, 0], 0

        w = cols + 1
        padded = np.zeros((rows, w), dtype=np.uint8)
        padded[:, :cols] = mask_u8 > 0
        flat = padded.ravel()

        padded_1d = np.empty(flat.size + 1, dtype=np.uint8)
        padded_1d[0] = 0
        padded_1d[1:] = flat
        diff = np.diff(padded_1d.view(np.int8))
        starts_flat = np.flatnonzero(diff == 1)
        ends_flat = np.flatnonzero(diff == -1)
        del padded, flat, padded_1d, diff

        n_runs = int(starts_flat.size)
        if n_runs == 0:
            return np.zeros((rows, cols), dtype=np.uint8), 0, [0, 0, 0], 0

        run_rows = starts_flat // w
        c_starts = (starts_flat - run_rows * w).tolist()
        c_ends = (ends_flat - run_rows * w).tolist()
        run_lengths = (ends_flat - starts_flat).tolist()

        runs_per_row = np.bincount(run_rows, minlength=rows)
        row_offsets = np.empty(rows + 1, dtype=np.int64)
        row_offsets[0] = 0
        np.cumsum(runs_per_row, out=row_offsets[1:])
        row_offsets_list = row_offsets.tolist()
        del run_rows, runs_per_row, row_offsets

        parent = list(range(n_runs))

        for r in range(1, rows):
            p = row_offsets_list[r - 1]
            p_end = row_offsets_list[r]
            q = p_end
            q_end = row_offsets_list[r + 1]
            if p == p_end or q == q_end:
                continue

            while p < p_end and q < q_end:
                a0 = c_starts[p]
                a1 = c_ends[p]
                b0 = c_starts[q]
                b1 = c_ends[q]

                if a1 < b0:
                    p += 1
                elif b1 < a0:
                    q += 1
                else:
                    rp = p
                    while parent[rp] != rp:
                        parent[rp] = parent[parent[rp]]
                        rp = parent[rp]
                    rq = q
                    while parent[rq] != rq:
                        parent[rq] = parent[parent[rq]]
                        rq = parent[rq]
                    if rp != rq:
                        if rp < rq:
                            parent[rq] = rp
                        else:
                            parent[rp] = rq

                    if a1 < b1:
                        p += 1
                    elif b1 < a1:
                        q += 1
                    else:
                        p += 1
                        q += 1

        patch_px = {}
        for i in range(n_runs):
            root = i
            while parent[root] != root:
                root = parent[root]
            parent[i] = root
            patch_px[root] = patch_px.get(root, 0) + run_lengths[i]

        num_features = len(patch_px)
        pixel_area_ha = (resolution * resolution) / 10000.0

        root_to_code = {}
        small_cnt = 0
        grp_cnts = [0, 0, 0]

        for root, px_cnt in patch_px.items():
            area_ha = px_cnt * pixel_area_ha
            if small_max_ha > 0.0 and (
                (area_ha <= small_max_ha) if small_inclusive else (area_ha < small_max_ha)
            ):
                root_to_code[root] = 4
                small_cnt += 1
            elif area_ha < t1:
                root_to_code[root] = 1
                grp_cnts[0] += 1
            elif area_ha < t2:
                root_to_code[root] = 2
                grp_cnts[1] += 1
            else:
                root_to_code[root] = 3
                grp_cnts[2] += 1

        run_codes = np.fromiter((root_to_code[p_id] for p_id in parent), dtype=np.int16, count=n_runs)

        diff_out = np.zeros(rows * w + 1, dtype=np.int16)
        diff_out[starts_flat] = run_codes
        diff_out[ends_flat] = -run_codes
        grp_raster = (
            np.cumsum(diff_out[:-1], dtype=np.int16)
            .astype(np.uint8)
            .reshape(rows, w)[:, :cols]
            .copy()
        )
        del diff_out, starts_flat, ends_flat, run_codes

        return grp_raster, num_features, grp_cnts, small_cnt

    @classmethod
    def _classify_mask_connected_components(
        cls, mask_u8, resolution, small_max_ha, small_inclusive, t1, t2
    ):
        if _scipy_ndimage is None:
            return cls._classify_mask_connected_components_rle(
                mask_u8, resolution, small_max_ha, small_inclusive, t1, t2
            )

        structure = np.ones((3, 3), dtype=np.int8)
        labels, num_features = _scipy_ndimage.label(mask_u8 > 0, structure=structure)
        if num_features == 0:
            return np.zeros_like(mask_u8, dtype=np.uint8), 0, [0, 0, 0], 0

        pixel_area_ha = (resolution * resolution) / 10000.0
        counts_px = np.bincount(labels.ravel())
        areas_ha = counts_px.astype(np.float64) * pixel_area_ha

        lut = np.zeros(num_features + 1, dtype=np.uint8)
        if small_max_ha > 0.0:
            is_small = (areas_ha <= small_max_ha) if small_inclusive else (areas_ha < small_max_ha)
        else:
            is_small = np.zeros(num_features + 1, dtype=bool)
        is_small[0] = False

        is_regular = ~is_small
        is_regular[0] = False

        is_g1 = is_regular & (areas_ha < t1)
        is_g2 = is_regular & (areas_ha >= t1) & (areas_ha < t2)
        is_g3 = is_regular & (areas_ha >= t2)

        lut[is_small] = 4
        lut[is_g1] = 1
        lut[is_g2] = 2
        lut[is_g3] = 3

        grp_raster = lut[labels]
        del labels

        small_cnt = int(np.sum(is_small))
        grp_cnts = [int(np.sum(is_g1)), int(np.sum(is_g2)), int(np.sum(is_g3))]
        return grp_raster, num_features, grp_cnts, small_cnt

    @staticmethod
    def _compute_proximity_cropped(mask_bool, dist_limit, resolution, srs_wkt):
        rows, cols = mask_bool.shape
        row_any = np.any(mask_bool, axis=1)
        if not np.any(row_any):
            return None, None
        col_any = np.any(mask_bool, axis=0)

        r_idx = np.flatnonzero(row_any)
        c_idx = np.flatnonzero(col_any)

        pad = int(math.ceil(dist_limit / resolution)) + 2
        r0 = max(0, int(r_idx[0]) - pad)
        r1 = min(rows, int(r_idx[-1]) + pad + 1)
        c0 = max(0, int(c_idx[0]) - pad)
        c1 = min(cols, int(c_idx[-1]) + pad + 1)

        sub_mask = mask_bool[r0:r1, c0:c1]
        sub_rows, sub_cols = sub_mask.shape
        sub_gt = (0.0, resolution, 0.0, float(sub_rows) * resolution, 0.0, -resolution)

        raster_drv = gdal.GetDriverByName("MEM")
        src_ds = raster_drv.Create("", sub_cols, sub_rows, 1, gdal.GDT_Byte)
        src_ds.SetGeoTransform(sub_gt)
        src_ds.SetProjection(srs_wkt)
        src_band = src_ds.GetRasterBand(1)
        src_band.WriteArray(sub_mask.astype(np.uint8, copy=False))

        dst_ds = raster_drv.Create("", sub_cols, sub_rows, 1, gdal.GDT_Float32)
        dst_ds.SetGeoTransform(sub_gt)
        dst_ds.SetProjection(srs_wkt)
        dst_band = dst_ds.GetRasterBand(1)

        maxdist_geo = dist_limit + resolution
        gdal.ComputeProximity(
            src_band,
            dst_band,
            options=[
                "VALUES=1",
                "DISTUNITS=GEO",
                f"MAXDIST={maxdist_geo}",
                "NODATA=-1",
            ],
        )

        dist_sub = dst_band.ReadAsArray().astype(np.float32, copy=False)
        dst_ds = None
        src_ds = None
        return (r0, r1, c0, c1), dist_sub

    def _write_geotiff(self, path, array_2d, cols, rows, geotransform, srs_wkt):
        out_arr = np.where(np.isnan(array_2d), self.NODATA_VAL, array_2d).astype(np.float32, copy=False)
        gtiff_drv = gdal.GetDriverByName("GTiff")
        out_ds = gtiff_drv.Create(
            path,
            cols,
            rows,
            1,
            gdal.GDT_Float32,
            options=[
                "COMPRESS=LZW",
                "PREDICTOR=3",
                "TILED=YES",
                "NUM_THREADS=ALL_CPUS",
                "BIGTIFF=IF_SAFER",
            ],
        )
        if out_ds is None:
            raise QgsProcessingException(self.tr(f"Rasterdatei konnte nicht erstellt werden: {path}"))

        out_ds.SetGeoTransform(geotransform)
        out_ds.SetProjection(srs_wkt)
        out_band = out_ds.GetRasterBand(1)
        out_band.SetNoDataValue(self.NODATA_VAL)
        out_band.WriteArray(out_arr)
        out_band.FlushCache()
        out_ds = None

    def processAlgorithm(self, parameters, context, feedback):
        prev_geom_check = context.invalidGeometryCheck()
        context.setInvalidGeometryCheck(_GEOM_NO_CHECK)
        try:
            return self._process_impl(parameters, context, feedback)
        finally:
            context.setInvalidGeometryCheck(prev_geom_check)

    def _process_impl(self, parameters, context, feedback):
        t_total = time.perf_counter()
        cfg = self._active_cfg
        if cfg is None:
            raise QgsProcessingException(self.tr("Parameterkonfiguration wurde nicht initialisiert."))

        road_field = cfg.get("ROAD_FIELD", "")
        road_mapping = cfg.get("road_mapping", {})
        lc_field = cfg["LC_FIELD"]
        resolution = cfg["RESOLUTION"]
        apply_qml_style = cfg.get("APPLY_QML_STYLE", True)
        use_raster_patching = cfg.get("USE_RASTER_PATCHING", True)
        apply_repair_geoms = cfg.get("APPLY_REPAIR_GEOMS", False)

        small_forest_max_ha = cfg["SMALL_FOREST_MAX_HA"]
        small_forest_buf_dist = cfg["SMALL_FOREST_BUF_DIST"]
        small_forest_val = cfg["SMALL_FOREST_VAL"]

        forest_t1 = cfg["FOREST_T1"]
        forest_t2 = cfg["FOREST_T2"]
        forest_dists = [cfg["FOREST_DIST_1"], cfg["FOREST_DIST_2"], cfg["FOREST_DIST_3"]]

        small_settle_max_ha = cfg["SMALL_SETTLE_MAX_HA"]
        small_settle_val = cfg["SMALL_SETTLE_VAL"]
        settle_t1 = cfg["SETTLE_T1"]
        settle_t2 = cfg["SETTLE_T2"]
        settle_dists = [cfg["SETTLE_DIST_1"], cfg["SETTLE_DIST_2"], cfg["SETTLE_DIST_3"]]

        road_dist_fallback = cfg["ROAD_DIST"]
        road_selected_num = cfg["ROAD_SELECTED_NUM"]
        road_unselected_num = cfg["ROAD_UNSELECTED_NUM"]
        default_other_num = cfg["DEFAULT_OTHER_NUM"]
        lc_mapping = cfg.get("lc_mapping", {})

        if road_field:
            road_max_dist = max([d for (d, _r) in road_mapping.values() if d > 0.0], default=0.0)
        else:
            road_max_dist = road_dist_fallback

        output_path = self.parameterAsOutputLayer(parameters, self.OUTPUT_RASTER, context)
        out_forest_path = self.parameterAsOutputLayer(parameters, self.OUTPUT_FOREST_LAYER, context)
        out_settle_path = self.parameterAsOutputLayer(parameters, self.OUTPUT_SETTLE_LAYER, context)
        out_road_path = self.parameterAsOutputLayer(parameters, self.OUTPUT_ROAD_LAYER, context)
        out_other_path = self.parameterAsOutputLayer(parameters, self.OUTPUT_OTHER_LAYER, context)

        study_input_obj = cfg["STUDY_AREA_TXT_LAYER"] or parameters.get(self.STUDY_AREA)
        study_src = self._get_source_no_check(parameters, self.STUDY_AREA, cfg["STUDY_AREA_TXT_LAYER"], context)
        forest_src = self._get_source_no_check(parameters, self.INPUT_FOREST, cfg["INPUT_FOREST_TXT_LAYER"], context)
        settle_src = self._get_source_no_check(parameters, self.INPUT_SETTLEMENT, cfg["INPUT_SETTLEMENT_TXT_LAYER"], context)
        road_src = self._get_source_no_check(parameters, self.INPUT_ROADS, cfg["INPUT_ROADS_TXT_LAYER"], context)
        other_lc_src = self._get_source_no_check(parameters, self.INPUT_OTHER_LC, cfg["INPUT_OTHER_LC_TXT_LAYER"], context)

        # -------------------------------------------------------------------------
        # SCHRITT 1/6: UNTERSUCHUNGSGEBIET & GEPUPFFERTES ARBEITSRASTER ANLEGEN
        # -------------------------------------------------------------------------
        t_step = time.perf_counter()
        feedback.setProgress(3)
        cc_engine = "SciPy-CC" if _scipy_ndimage is not None else "NumPy-RLE-CC"
        mode_info = f"Raster ({cc_engine})" if use_raster_patching else "Vektor-Dissolve"
        repair_info = "mit Repair (Structure)" if apply_repair_geoms else "ohne Repair (C++/Direkt)"
        feedback.pushInfo(f"1/6: Untersuchungsgebiet & Rastermaske erstellen ({mode_info}, {repair_info})...")

        if apply_repair_geoms:
            study_layer = self._repair_geometries_structure(
                study_input_obj, context, feedback, "Untersuchungsgebiet"
            )
            target_crs = study_layer.crs()
            study_iter_src = study_layer
        else:
            target_crs = _get_source_crs(study_src)
            study_iter_src = study_src

        if target_crs.isGeographic():
            raise QgsProcessingException(
                self.tr(
                    "Das Untersuchungsgebiet liegt in geografischen Koordinaten (Grad) vor. "
                    "Bitte ein projiziertes Koordinatensystem in Metern verwenden (z. B. EPSG:31287, EPSG:25832)."
                )
            )

        study_geoms = []
        extent = QgsRectangle()
        extent.setMinimal()
        for feat in study_iter_src.getFeatures(_no_geom_check_request().setSubsetOfAttributes([])):
            if feedback.isCanceled():
                return {}
            if feat.hasGeometry():
                for p in self._iter_polygon_geoms(feat.geometry()):
                    study_geoms.append(p)
                    extent.combineExtentWith(p.boundingBox())

        if not study_geoms or extent.isEmpty():
            raise QgsProcessingException(self.tr("Das Untersuchungsgebiet enthält keine gültigen Polygone."))

        xmin = extent.xMinimum()
        ymax = extent.yMaximum()
        cols = max(1, int(math.ceil((extent.xMaximum() - xmin) / resolution)))
        rows = max(1, int(math.ceil((ymax - extent.yMinimum()) / resolution)))
        xmax = xmin + cols * resolution
        ymin = ymax - rows * resolution
        geotransform = (xmin, resolution, 0.0, ymax, 0.0, -resolution)
        srs_wkt = target_crs.toWkt()
        study_extent = QgsRectangle(xmin, ymin, xmax, ymax)

        max_effect_dist = max(forest_dists + settle_dists + [road_max_dist, small_forest_buf_dist, 0.0])
        pad_px = int(math.ceil(max_effect_dist / resolution)) + 1 if max_effect_dist > 0.0 else 0
        p_rows = rows + 2 * pad_px
        p_cols = cols + 2 * pad_px
        p_xmin = xmin - pad_px * resolution
        p_ymax = ymax + pad_px * resolution
        p_xmax = p_xmin + p_cols * resolution
        p_ymin = p_ymax - p_rows * resolution
        p_gt = (p_xmin, resolution, 0.0, p_ymax, 0.0, -resolution)
        search_extent = QgsRectangle(p_xmin, p_ymin, p_xmax, p_ymax)

        s_r = slice(pad_px, pad_px + rows)
        s_c = slice(pad_px, pad_px + cols)

        study_mask_u8 = self._rasterize_geometries_binary(
            study_geoms, cols, rows, geotransform, srs_wkt
        )
        outside_study = study_mask_u8 != 1
        del study_mask_u8, study_geoms

        feedback.pushInfo(
            f"   → Ausgabegrid: {cols} × {rows} px ({cols * rows:,} px, {resolution} m) | "
            f"Arbeitsraster mit Randpuffer: {p_cols} × {p_rows} px (±{pad_px} px) "
            f"[{time.perf_counter() - t_step:.2f}s]"
        )

        sum_layers = np.zeros((rows, cols), dtype=np.float32)
        layer_count = np.zeros((rows, cols), dtype=np.uint8)
        interior_flags = np.zeros((rows, cols), dtype=np.uint8)
        results = {}

        # -------------------------------------------------------------------------
        # SCHRITT 2/6: LAYER 1 - WALDGEBIETE / GEHÖLZE
        # -------------------------------------------------------------------------
        t_step = time.perf_counter()
        feedback.setProgress(15)
        feedback.pushInfo(
            f"2/6: Layer 1 (Waldfläche direkt; Kleinstwald < {small_forest_max_ha} ha: "
            f"{small_forest_buf_dist} m Buffer = {small_forest_val})..."
        )

        forest_buf_pad = np.full((p_rows, p_cols), np.nan, dtype=np.float32)

        if use_raster_patching:
            forest_bin = None
            if not apply_repair_geoms:
                ogr_info = self._get_direct_ogr_info(
                    parameters, self.INPUT_FOREST, cfg["INPUT_FOREST_TXT_LAYER"], target_crs, context
                )
                if ogr_info is not None:
                    forest_bin = self._rasterize_ogr_direct_binary(
                        ogr_info[0], ogr_info[1], p_cols, p_rows, p_gt, srs_wkt,
                        search_extent, feedback, "Waldgebiete/Gehölze"
                    )

            if forest_bin is None:
                forest_geoms_stream = self._stream_source_polygons(
                    forest_src, target_crs, search_extent, apply_repair_geoms, context, feedback, "Waldgebiete/Gehölze"
                )
                forest_bin = self._rasterize_geometries_binary(
                    forest_geoms_stream, p_cols, p_rows, p_gt, srs_wkt
                )

            t_cc = time.perf_counter()
            forest_grp_raster, total_patches, grp_counts, small_forest_count = (
                self._classify_mask_connected_components(
                    forest_bin, resolution, small_forest_max_ha, False, forest_t1, forest_t2
                )
            )
            del forest_bin

            feedback.pushInfo(
                f"   → Wald-Patches ({cc_engine}, {time.perf_counter() - t_cc:.2f}s): {total_patches} | "
                f"Kleinstwälder (< {small_forest_max_ha} ha): {small_forest_count} | "
                f"Waldgruppen (Gr. 1: {grp_counts[0]}, Gr. 2: {grp_counts[1]}, Gr. 3: {grp_counts[2]})"
            )

            if small_forest_count > 0:
                mask_small = forest_grp_raster == 4
                forest_buf_pad[mask_small] = np.float32(small_forest_val)
                if small_forest_buf_dist > 0.0:
                    if small_forest_buf_dist < resolution:
                        feedback.pushInfo(
                            f"   Hinweis: Kleinstwald-Buffer ({small_forest_buf_dist} m) < Rasterauflösung "
                            f"({resolution} m) – im Raster-Modus erhalten die Kleinstwald-Pixel selbst den Wert {small_forest_val}."
                        )
                    else:
                        win, dist_sub = self._compute_proximity_cropped(
                            mask_small, small_forest_buf_dist, resolution, srs_wkt
                        )
                        if win is not None:
                            r0, r1, c0, c1 = win
                            in_zone = (dist_sub > 0.0) & (dist_sub <= small_forest_buf_dist)
                            if np.any(in_zone):
                                buf_view = forest_buf_pad[r0:r1, c0:c1]
                                buf_view[in_zone] = np.fmin(buf_view[in_zone], np.float32(small_forest_val))
                            del dist_sub
                del mask_small
        else:
            forest_fixed = self._prefilter_reproject_and_repair(
                forest_src, target_crs, search_extent, [], apply_repair_geoms, context, feedback, "Waldgebiete/Gehölze"
            )
            forest_patches = self._dissolve_layer_to_singleparts(forest_fixed, context, feedback)

            forest_geoms_grouped = []
            small_forest_geoms = []
            small_forest_count = 0
            grp_counts = [0, 0, 0]

            for patch in forest_patches:
                if feedback.isCanceled():
                    return {}
                area_ha = patch.area() / 10000.0
                if small_forest_max_ha > 0.0 and area_ha < small_forest_max_ha:
                    small_forest_count += 1
                    buf_geom = (
                        patch.buffer(small_forest_buf_dist, 5)
                        if small_forest_buf_dist > 0.0
                        else patch
                    )
                    if buf_geom and not buf_geom.isEmpty():
                        small_forest_geoms.append(buf_geom)
                    continue

                if area_ha < forest_t1:
                    grp_idx = 0
                elif area_ha < forest_t2:
                    grp_idx = 1
                else:
                    grp_idx = 2
                grp_counts[grp_idx] += 1
                forest_geoms_grouped.append((patch, grp_idx + 1))

            feedback.pushInfo(
                f"   → Wald-Patches (Vektor): {len(forest_patches)} | "
                f"Kleinstwälder (< {small_forest_max_ha} ha): {small_forest_count} | "
                f"Waldgruppen (Gr. 1: {grp_counts[0]}, Gr. 2: {grp_counts[1]}, Gr. 3: {grp_counts[2]})"
            )

            forest_grp_raster = self._rasterize_geometries_byte(
                forest_geoms_grouped, p_cols, p_rows, p_gt, srs_wkt, init_val=0
            )
            del forest_geoms_grouped, forest_patches

            if small_forest_geoms:
                small_mask_u8 = self._rasterize_geometries_binary(
                    small_forest_geoms, p_cols, p_rows, p_gt, srs_wkt
                )
                del small_forest_geoms
                forest_buf_pad[small_mask_u8 == 1] = np.float32(small_forest_val)
                del small_mask_u8

        is_forest_interior_pad = (forest_grp_raster >= 1) & (forest_grp_raster <= 3)

        for grp_idx in range(3):
            dist_limit = forest_dists[grp_idx]
            if dist_limit <= 0.0 or grp_counts[grp_idx] == 0:
                continue
            mask_grp = forest_grp_raster == (grp_idx + 1)
            win, dist_sub = self._compute_proximity_cropped(mask_grp, dist_limit, resolution, srs_wkt)
            if win is None:
                continue
            r0, r1, c0, c1 = win
            in_zone = (dist_sub > 0.0) & (dist_sub <= dist_limit)
            if np.any(in_zone):
                vals = np.float32(0.01) + (dist_sub[in_zone] / np.float32(dist_limit)) * np.float32(0.99)
                buf_view = forest_buf_pad[r0:r1, c0:c1]
                buf_view[in_zone] = np.fmin(buf_view[in_zone], vals)
            del dist_sub

        del forest_grp_raster

        is_forest_interior = is_forest_interior_pad[s_r, s_c]
        forest_buf_study = forest_buf_pad[s_r, s_c]
        del is_forest_interior_pad, forest_buf_pad

        interior_flags[is_forest_interior] |= self.FLAG_FOREST
        active_forest_effect = (~np.isnan(forest_buf_study)) & (~is_forest_interior)
        sum_layers[active_forest_effect] += forest_buf_study[active_forest_effect]
        layer_count[active_forest_effect] += 1

        if out_forest_path:
            forest_out = np.where(active_forest_effect, forest_buf_study, np.float32(0.0))
            forest_out[is_forest_interior] = np.float32(0.01)
            forest_out[outside_study] = np.nan
            self._write_geotiff(out_forest_path, forest_out, cols, rows, geotransform, srs_wkt)
            if apply_qml_style:
                qml_sub = self._write_qml_style(out_forest_path, is_sub_layer=True)
                self._register_qml_post_processor(out_forest_path, qml_sub, context)
            results[self.OUTPUT_FOREST_LAYER] = out_forest_path
            del forest_out

        del forest_buf_study, active_forest_effect, is_forest_interior
        feedback.pushInfo(f"   → Layer 1 abgeschlossen [{time.perf_counter() - t_step:.2f}s]")

        # -------------------------------------------------------------------------
        # SCHRITT 3/6: LAYER 2 - SIEDLUNGSKÖRPER
        # -------------------------------------------------------------------------
        t_step = time.perf_counter()
        feedback.setProgress(38)
        feedback.pushInfo(
            f"3/6: Layer 2 (Kleinstsiedlungen ≤ {small_settle_max_ha} ha: keine Raumwirkung, Wert = {small_settle_val}; "
            f"übrige Siedlungen: Raumwirkung 1.0 → 0.01)..."
        )

        if use_raster_patching:
            settle_bin = None
            if not apply_repair_geoms:
                ogr_info = self._get_direct_ogr_info(
                    parameters, self.INPUT_SETTLEMENT, cfg["INPUT_SETTLEMENT_TXT_LAYER"], target_crs, context
                )
                if ogr_info is not None:
                    settle_bin = self._rasterize_ogr_direct_binary(
                        ogr_info[0], ogr_info[1], p_cols, p_rows, p_gt, srs_wkt,
                        search_extent, feedback, "Siedlungskörper"
                    )

            if settle_bin is None:
                settle_geoms_stream = self._stream_source_polygons(
                    settle_src, target_crs, search_extent, apply_repair_geoms, context, feedback, "Siedlungskörper"
                )
                settle_bin = self._rasterize_geometries_binary(
                    settle_geoms_stream, p_cols, p_rows, p_gt, srs_wkt
                )

            t_cc = time.perf_counter()
            settle_grp_raster, total_s_patches, s_counts, small_settle_count = (
                self._classify_mask_connected_components(
                    settle_bin, resolution, small_settle_max_ha, True, settle_t1, settle_t2
                )
            )
            del settle_bin

            feedback.pushInfo(
                f"   → Siedlungskörper ({cc_engine}, {time.perf_counter() - t_cc:.2f}s): {total_s_patches} | "
                f"Kleinstsiedlungen (≤ {small_settle_max_ha} ha): {small_settle_count} | "
                f"Mit Raumwirkung (Kat. 1: {s_counts[0]}, Kat. 2: {s_counts[1]}, Kat. 3: {s_counts[2]})"
            )
        else:
            settle_fixed = self._prefilter_reproject_and_repair(
                settle_src, target_crs, search_extent, [], apply_repair_geoms, context, feedback, "Siedlungskörper"
            )
            settle_patches = self._dissolve_layer_to_singleparts(settle_fixed, context, feedback)

            settle_geoms_grouped = []
            small_settle_count = 0
            s_counts = [0, 0, 0]

            for patch in settle_patches:
                if feedback.isCanceled():
                    return {}
                area_ha = patch.area() / 10000.0
                if small_settle_max_ha > 0.0 and area_ha <= small_settle_max_ha:
                    small_settle_count += 1
                    settle_geoms_grouped.append((patch, 4))
                    continue

                if area_ha < settle_t1:
                    grp_idx = 0
                elif area_ha < settle_t2:
                    grp_idx = 1
                else:
                    grp_idx = 2
                s_counts[grp_idx] += 1
                settle_geoms_grouped.append((patch, grp_idx + 1))

            feedback.pushInfo(
                f"   → Siedlungskörper (Vektor): {len(settle_patches)} | "
                f"Kleinstsiedlungen (≤ {small_settle_max_ha} ha): {small_settle_count} | "
                f"Mit Raumwirkung (Kat. 1: {s_counts[0]}, Kat. 2: {s_counts[1]}, Kat. 3: {s_counts[2]})"
            )

            settle_grp_raster = self._rasterize_geometries_byte(
                settle_geoms_grouped, p_cols, p_rows, p_gt, srs_wkt, init_val=0
            )
            del settle_geoms_grouped, settle_patches

        is_large_settle_pad = (settle_grp_raster >= 1) & (settle_grp_raster <= 3)
        is_small_settle_pad = settle_grp_raster == 4
        is_any_settle_pad = settle_grp_raster > 0

        settle_buf_pad = np.full((p_rows, p_cols), np.nan, dtype=np.float32)
        for grp_idx in range(3):
            dist_limit = settle_dists[grp_idx]
            if dist_limit <= 0.0 or s_counts[grp_idx] == 0:
                continue
            mask_grp = settle_grp_raster == (grp_idx + 1)
            win, dist_sub = self._compute_proximity_cropped(mask_grp, dist_limit, resolution, srs_wkt)
            if win is None:
                continue
            r0, r1, c0, c1 = win
            in_zone = (dist_sub > 0.0) & (dist_sub <= dist_limit)
            if np.any(in_zone):
                vals = np.float32(1.0) - (dist_sub[in_zone] / np.float32(dist_limit)) * np.float32(0.99)
                buf_view = settle_buf_pad[r0:r1, c0:c1]
                buf_view[in_zone] = np.fmax(buf_view[in_zone], vals)
            del dist_sub

        del settle_grp_raster

        is_large_settle = is_large_settle_pad[s_r, s_c]
        is_small_settle = is_small_settle_pad[s_r, s_c]
        is_any_settle = is_any_settle_pad[s_r, s_c]
        settle_buf_study = settle_buf_pad[s_r, s_c]
        del is_large_settle_pad, is_small_settle_pad, is_any_settle_pad, settle_buf_pad

        interior_flags[is_large_settle] |= self.FLAG_SETTLE
        interior_flags[is_small_settle] |= self.FLAG_SMALL_SETTLE

        active_settle_effect = (~np.isnan(settle_buf_study)) & (~is_any_settle)
        sum_layers[active_settle_effect] += settle_buf_study[active_settle_effect]
        layer_count[active_settle_effect] += 1

        if out_settle_path:
            settle_out = np.where(active_settle_effect, settle_buf_study, np.float32(0.0))
            settle_out[is_small_settle] = np.float32(small_settle_val)
            settle_out[is_large_settle | outside_study] = np.nan
            self._write_geotiff(out_settle_path, settle_out, cols, rows, geotransform, srs_wkt)
            if apply_qml_style:
                qml_sub = self._write_qml_style(out_settle_path, is_sub_layer=True)
                self._register_qml_post_processor(out_settle_path, qml_sub, context)
            results[self.OUTPUT_SETTLE_LAYER] = out_settle_path
            del settle_out

        del settle_buf_study, active_settle_effect, is_large_settle, is_small_settle, is_any_settle
        feedback.pushInfo(f"   → Layer 2 abgeschlossen [{time.perf_counter() - t_step:.2f}s]")

        # -------------------------------------------------------------------------
        # SCHRITT 4/6: LAYER 3 - STRASSEN (KATEGORIE-DISTANZ & KATEGORIE-WIDERSTAND)
        # -------------------------------------------------------------------------
        t_step = time.perf_counter()
        feedback.setProgress(58)
        feedback.pushInfo(
            "4/6: Layer 3 (Straßen mit kategorieabhängiger Raumwirkung & individuellem Widerstandswert)..."
        )

        road_buf_pad = np.full((p_rows, p_cols), np.nan, dtype=np.float32)

        if road_field:
            # Eindeutige aktive (Distanz, Start-Widerstand)-Paare aufsteigend gruppieren
            def _buf_start(r_val):
                if np.isnan(r_val):
                    return 1.0
                return max(0.01, float(r_val))

            active_pairs = sorted(
                {
                    (float(d), _buf_start(r))
                    for (d, r) in road_mapping.values()
                    if d > 0.0
                }
            )
            if len(active_pairs) > 250:
                raise QgsProcessingException(
                    self.tr("Mehr als 250 unterschiedliche Straßen-Distanz/Widerstands-Gruppen werden nicht unterstützt.")
                )

            pair_to_code = {pair: idx + 1 for idx, pair in enumerate(active_pairs)}
            buf_buckets = {code: [] for code in pair_to_code.values()}
            interior_items = []

            for geom, r_key in self._stream_source_polygons_with_attr(
                road_src, target_crs, search_extent, road_field, apply_repair_geoms, context, feedback, "Straßen"
            ):
                d_val, r_val = road_mapping.get(r_key, (0.0, road_unselected_num))
                burn_r = self.NODATA_VAL if np.isnan(r_val) else float(r_val)
                sort_r = float("inf") if np.isnan(r_val) else float(r_val)
                interior_items.append((sort_r, geom, burn_r))

                if d_val > 0.0:
                    code = pair_to_code[(float(d_val), _buf_start(r_val))]
                    buf_buckets[code].append(geom)

            # Innen-Widerstandsraster auf Ausgabegitter (höherer Widerstand / NULL überschreibt niedrigeren)
            interior_items.sort(key=lambda item: item[0])
            road_interior_study = self._rasterize_geometries_float(
                [(g, val) for (_s, g, val) in interior_items],
                cols,
                rows,
                geotransform,
                srs_wkt,
                init_val=self.UNCOVERED_SENTINEL,
            )
            del interior_items

            is_road_interior = road_interior_study != np.float32(self.UNCOVERED_SENTINEL)
            road_interior_study[road_interior_study == np.float32(self.NODATA_VAL)] = np.nan

            # Raumwirkungs-Gruppen auf gepuffertem Arbeitsraster berechnen
            feedback.pushInfo(
                f"   → Aktive Straßen-Raumwirkungsgruppen: {len(active_pairs)} "
                + (
                    f"({', '.join(f'{d:g} m ab {sv:g}' for (d, sv) in active_pairs)})"
                    if active_pairs
                    else "(keine Kategorie selektiert – nur Innenwerte)"
                )
            )

            if active_pairs:
                ordered_buf_geoms = []
                for code in sorted(buf_buckets.keys()):
                    for g in buf_buckets[code]:
                        ordered_buf_geoms.append((g, code))
                del buf_buckets

                road_grp_raster = self._rasterize_geometries_byte(
                    ordered_buf_geoms, p_cols, p_rows, p_gt, srs_wkt, init_val=0
                )
                del ordered_buf_geoms

                for (d_val, start_val), code in pair_to_code.items():
                    mask_grp = road_grp_raster == code
                    win, dist_sub = self._compute_proximity_cropped(mask_grp, d_val, resolution, srs_wkt)
                    if win is None:
                        continue
                    r0, r1, c0, c1 = win
                    in_zone = (dist_sub > 0.0) & (dist_sub <= d_val)
                    if np.any(in_zone):
                        vals = np.float32(start_val) - (
                            dist_sub[in_zone] / np.float32(d_val)
                        ) * np.float32(start_val - 0.01)
                        buf_view = road_buf_pad[r0:r1, c0:c1]
                        buf_view[in_zone] = np.fmax(buf_view[in_zone], vals)
                    del dist_sub

                del road_grp_raster
            else:
                del buf_buckets
        else:
            road_mask_pad = None
            if not apply_repair_geoms:
                ogr_info = self._get_direct_ogr_info(
                    parameters, self.INPUT_ROADS, cfg["INPUT_ROADS_TXT_LAYER"], target_crs, context
                )
                if ogr_info is not None:
                    road_mask_pad = self._rasterize_ogr_direct_binary(
                        ogr_info[0], ogr_info[1], p_cols, p_rows, p_gt, srs_wkt,
                        search_extent, feedback, "Straßen"
                    )

            if road_mask_pad is None:
                road_geoms_stream = self._stream_source_polygons(
                    road_src, target_crs, search_extent, apply_repair_geoms, context, feedback, "Straßen"
                )
                road_mask_pad = self._rasterize_geometries_binary(
                    road_geoms_stream, p_cols, p_rows, p_gt, srs_wkt
                )

            is_road_pad = road_mask_pad == 1
            del road_mask_pad

            fallback_res = road_selected_num if road_dist_fallback > 0.0 else road_unselected_num
            is_road_interior = is_road_pad[s_r, s_c]
            road_interior_study = np.full((rows, cols), self.UNCOVERED_SENTINEL, dtype=np.float32)
            road_interior_study[is_road_interior] = np.float32(fallback_res)

            if road_dist_fallback > 0.0 and np.any(is_road_pad):
                start_val = 1.0 if np.isnan(fallback_res) else max(0.01, float(fallback_res))
                win, dist_sub = self._compute_proximity_cropped(
                    is_road_pad, road_dist_fallback, resolution, srs_wkt
                )
                if win is not None:
                    r0, r1, c0, c1 = win
                    in_zone = (dist_sub > 0.0) & (dist_sub <= road_dist_fallback)
                    if np.any(in_zone):
                        vals = np.float32(start_val) - (
                            dist_sub[in_zone] / np.float32(road_dist_fallback)
                        ) * np.float32(start_val - 0.01)
                        road_buf_pad[r0:r1, c0:c1][in_zone] = vals
                    del dist_sub
            del is_road_pad

        road_buf_study = road_buf_pad[s_r, s_c]
        del road_buf_pad

        interior_flags[is_road_interior] |= self.FLAG_ROAD
        active_road_effect = (~np.isnan(road_buf_study)) & (~is_road_interior)
        sum_layers[active_road_effect] += road_buf_study[active_road_effect]
        layer_count[active_road_effect] += 1

        if out_road_path:
            road_out = np.where(active_road_effect, road_buf_study, np.float32(0.0))
            road_out[is_road_interior] = road_interior_study[is_road_interior]
            road_out[outside_study] = np.nan
            self._write_geotiff(out_road_path, road_out, cols, rows, geotransform, srs_wkt)
            if apply_qml_style:
                qml_sub = self._write_qml_style(out_road_path, is_sub_layer=True)
                self._register_qml_post_processor(out_road_path, qml_sub, context)
            results[self.OUTPUT_ROAD_LAYER] = out_road_path
            del road_out

        del road_buf_study, active_road_effect, is_road_interior
        feedback.pushInfo(f"   → Layer 3 abgeschlossen [{time.perf_counter() - t_step:.2f}s]")

        # -------------------------------------------------------------------------
        # SCHRITT 5/6: LAYER 4 - SONSTIGE LANDBEDECKUNG (nur study_extent, 1 Pass)
        # -------------------------------------------------------------------------
        t_step = time.perf_counter()
        feedback.setProgress(75)
        feedback.pushInfo(
            f"5/6: Layer 4 (Sonstige Landbedeckung, {len(lc_mapping)} zugewiesene Klassen)..."
        )

        other_features = []
        for geom, key_str in self._stream_source_polygons_with_attr(
            other_lc_src, target_crs, study_extent, lc_field, apply_repair_geoms, context, feedback, "Sonstige Landbedeckung"
        ):
            assigned_val = lc_mapping.get(key_str, default_other_num)
            burn_val = self.NODATA_VAL if np.isnan(assigned_val) else assigned_val
            other_features.append((geom, burn_val))

        other_layer = self._rasterize_geometries_float(
            other_features, cols, rows, geotransform, srs_wkt, init_val=self.UNCOVERED_SENTINEL
        )
        del other_features

        has_other_poly = other_layer != np.float32(self.UNCOVERED_SENTINEL)
        explicit_null_other = other_layer == np.float32(self.NODATA_VAL)
        active_other_val = has_other_poly & (~explicit_null_other)

        sum_layers[active_other_val] += other_layer[active_other_val]
        layer_count[active_other_val] += 1
        interior_flags[explicit_null_other] |= self.FLAG_OTHER_NULL

        if out_other_path:
            other_layer[~has_other_poly] = np.float32(0.0)
            other_layer[explicit_null_other | outside_study] = np.nan
            self._write_geotiff(out_other_path, other_layer, cols, rows, geotransform, srs_wkt)
            if apply_qml_style:
                qml_sub = self._write_qml_style(out_other_path, is_sub_layer=True)
                self._register_qml_post_processor(out_other_path, qml_sub, context)
            results[self.OUTPUT_OTHER_LAYER] = out_other_path

        del other_layer, has_other_poly, explicit_null_other, active_other_val
        feedback.pushInfo(f"   → Layer 4 abgeschlossen [{time.perf_counter() - t_step:.2f}s]")

        # -------------------------------------------------------------------------
        # SCHRITT 6/6: MITTELWERT NACH ÜBERLAGERUNGSANZAHL, INNENWERTE & EXPORT
        # -------------------------------------------------------------------------
        t_step = time.perf_counter()
        feedback.setProgress(90)
        feedback.pushInfo("6/6: Arithmetisches Mittel nach Überlagerungsanzahl, Innenwerte und Export...")

        resistance = np.full((rows, cols), 0.5, dtype=np.float32)
        has_overlap = layer_count > 0
        resistance[has_overlap] = sum_layers[has_overlap] / layer_count[has_overlap].astype(np.float32)
        del sum_layers, has_overlap

        resistance[(interior_flags & self.FLAG_OTHER_NULL) != 0] = np.nan
        resistance[(interior_flags & self.FLAG_FOREST) != 0] = np.float32(0.01)

        is_road_final = (interior_flags & self.FLAG_ROAD) != 0
        resistance[is_road_final] = road_interior_study[is_road_final]
        del road_interior_study, is_road_final

        resistance[(interior_flags & self.FLAG_SETTLE) != 0] = np.float32(1.0)
        resistance[(interior_flags & self.FLAG_SMALL_SETTLE) != 0] = np.float32(small_settle_val)
        resistance[outside_study] = np.nan

        is_any_interior = (
            interior_flags
            & (self.FLAG_FOREST | self.FLAG_SETTLE | self.FLAG_SMALL_SETTLE | self.FLAG_ROAD)
        ) != 0
        inside_non_interior = (~outside_study) & (~is_any_interior)
        cnt_stats = []
        for c_val in range(0, 5):
            n_pix = int(np.sum(inside_non_interior & (layer_count == c_val)))
            if n_pix > 0:
                lbl = "0 Layer (Standard 0.5)" if c_val == 0 else f"{c_val} Layer"
                cnt_stats.append(f"{lbl}: {n_pix:,} px")
        if cnt_stats:
            feedback.pushInfo("   → Überlagerungsstatistik (außerhalb Wald≥0,5ha/Siedlung/Straße): " + ", ".join(cnt_stats))

        del layer_count, interior_flags, is_any_interior, inside_non_interior, outside_study

        self._write_geotiff(output_path, resistance, cols, rows, geotransform, srs_wkt)
        del resistance

        if apply_qml_style:
            qml_main = self._write_qml_style(output_path, is_sub_layer=False)
            self._register_qml_post_processor(output_path, qml_main, context)
            feedback.pushInfo(f"   → QML-Farbskala erstellt & angewendet: {qml_main}")

        results[self.OUTPUT_RASTER] = output_path
        feedback.pushInfo(
            f"Fertig! Export: {time.perf_counter() - t_step:.2f}s | Gesamtlaufzeit: {time.perf_counter() - t_total:.2f}s"
        )
        feedback.setProgress(100)
        return results