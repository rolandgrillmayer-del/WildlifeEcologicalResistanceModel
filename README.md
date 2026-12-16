# Wildlife Ecological Resistance Model (QGIS Processing Tool)
![License](https://img.shields.io/badge/License-GPL--3.0-blue.svg)
![QGIS](https://img.shields.io/badge/QGIS-3.x%20%7C%204.x-589632?logo=qgis&logoColor=white)
![Python](https://img.shields.io/badge/Python-PyQGIS%20%7C%20GDAL%20%7C%20NumPy-3776AB?logo=python&logoColor=white)
![Status](https://img.shields.io/badge/Toolbox-Landschafts--%20%26%20Wildtier%C3%B6kologie-2b5b84)

A performance- and memory-optimized Python script for the **QGIS Processing Toolbox** to compute a wildlife ecological resistance raster based on four separate vector input datasets (**Forests/Woodlands**, **Settlements**, **Roads**, and **Other Land Cover**).

## Table of Contents

* [Features & Highlights](#features--highlights)
* [Requirements](#requirements)
* [Installation in QGIS](#installation-in-qgis)
* [Methodology & Calculation Rules](#methodology--calculation-rules)
  * [1. Forests / Woodlands](#1-forests--woodlands)
  * [2. Settlements](#2-settlements)
  * [3. Roads (Category-Dependent)](#3-roads-category-dependent)
  * [4. Other Land Cover](#4-other-land-cover)
  * [5. Overlay & Dynamic Mean Calculation](#5-overlay--dynamic-mean-calculation)
* [Workflow & Usage](#workflow--usage)
* [Parameter Documentation (`.txt`)](#parameter-documentation-txt)
* [Outputs & QML Color Ramp](#outputs--qml-color-ramp)
* [Performance Notes](#performance-notes)

## Features & Highlights

* **4 Separate Input Datasets:** Forests/Woodlands, Settlements, Roads (with category field), and Other Land Cover (with class field).
* **Interactive Distinct Assignment (Step 2):** All unique road categories and land cover classes are automatically extracted from the selected attribute fields at runtime and assigned via a dedicated dialog.
* **Reproducible Parameter Documentation (`.txt`):** All file paths, thresholds, effect distances, and class assignments can be saved to a text file and reloaded upon restarting the tool.
* **High-Performance Processing (No SciPy Required):**
  * Built-in **NumPy-RLE Connected Components Analysis** (8-connectivity) replaces slow vector dissolve operations.
  * Direct **C++ rasterization (`OGR → GDAL`)** for very large datasets (400,000+ polygons).
  * Padded working raster (`±pad_px`) to accurately capture edge effects from adjacent features outside the study area boundary.
* **Automatic QML Styling:** Automatically generates a matching `.qml` color ramp (Dark Green $\rightarrow$ Yellow $\rightarrow$ Red) and applies it when loading the output raster in QGIS.

## Requirements

* **QGIS 3.x** (tested with QGIS 3.34+ / 3.40 LTR; compatible with PyQt5 and PyQt6)
* Standard libraries bundled with QGIS: `numpy`, `osgeo` (`gdal`, `ogr`, `osr`)
* *No additional Python packages (such as SciPy) required*
* **Coordinate Reference System (CRS):** The study area must be in a **projected CRS using meters** (e.g., `EPSG:31287`, `EPSG:31256`, `EPSG:25832`). Input datasets in other CRS are automatically reprojected on the fly.

## Installation in QGIS

1. Download the script `wildoekologisches_widerstandsmodell.py`.
2. Open the **Processing Toolbox** in QGIS (`Ctrl + Alt + T`).
3. Click the **Python icon** (*Scripts*) in the toolbar $\rightarrow$ **Add Script to Toolbox...** (or copy the file directly into your QGIS profile directory under `processing/scripts/`).
4. The tool will appear under:
   **Scripts** $\rightarrow$ **Landschafts- & Wildtierökologie** $\rightarrow$ **Wildökologisches Widerstandsmodell (4 Eingangsdatensätze)**

## Methodology & Calculation Rules

All four individual layers are first computed on a working raster padded by the maximum effect distance (background value outside own polygons and effect zones $= 0.0$) and then clipped exactly to the study area.

![Image Overlay Logic](./docs/images/Image_InputParameter_eng.jpeg)

### 1. Forests / Woodlands

Contiguous forest areas (patches) are classified directly by their area in hectares ($\text{ha}$):

* **Small Woods ($< 0.5\,\text{ha}$):** Buffered by $25\,\text{m}$ and assigned a fixed resistance value of $0.05$.
* **Forest Areas ($\ge 0.5\,\text{ha}$):** Divided into 3 area groups (default: Group 1 $< 5\,\text{ha}$, Group 2 $5\text{–}25\,\text{ha}$, Group 3 $\ge 25\,\text{ha}$) with user-defined positive spatial effect distances $D_{\text{Forest}}$ (default: $50\,\text{m}$, $150\,\text{m}$, $300\,\text{m}$).
  * **Interior Area:** $R = 0.01$
  * **Positive Spatial Effect ($0 < d \le D_{\text{Forest}}$):** Increases linearly from $0.01$ at the forest boundary to $1.0$ at the outer limit of the effect distance:
    $$
    R_{\text{Forest}}(d) = 0.01 + \frac{d}{D_{\text{Forest}}} \cdot (1.0 - 0.01)
    $$
  * Where multiple forest groups overlap, the lower resistance value (`min`) takes precedence.

### 2. Settlements

Contiguous settlement areas are classified by their area in hectares ($\text{ha}$):

* **Small Settlements ($\le 0.5\,\text{ha}$):** Have **no spatial effect** and receive a fixed default value of $1.0$.
* **Settlements ($> 0.5\,\text{ha}$):** Divided into 3 size categories (default: Cat. 1 $< 2\,\text{ha}$, Cat. 2 $2\text{–}25\,\text{ha}$, Cat. 3 $\ge 25\,\text{ha}$) with negative spatial effect distances $D_{\text{Settlement}}$ (default: $100\,\text{m}$, $300\,\text{m}$, $600\,\text{m}$).
  * **Interior Area:** $R = 1.0$
  * **Negative Spatial Effect ($0 < d \le D_{\text{Settlement}}$):** Decreases linearly from $1.0$ at the settlement boundary to $0.01$ at the outer limit of the effect distance:
    $$
    R_{\text{Settlement}}(d) = 1.0 - \frac{d}{D_{\text{Settlement}}} \cdot (1.0 - 0.01)
    $$
  * Where multiple settlement categories overlap, the higher resistance value (`max`) takes precedence.

### 3. Roads (Category-Dependent)

All unique categories are extracted from the selected **road category field** (e.g., `EDGECAT`):

* **Selected Categories (with Spatial Effect):** Both the **influence distance** $D_{\text{Road}}\,[\text{m}]$ and the **resistance value** $R_0$ (default: $1.0$) can be defined per category. The negative spatial effect decreases linearly from the road boundary to $0.01$:
  $$
  R_{\text{Road}}(d) = R_0 - \frac{d}{D_{\text{Road}}} \cdot (R_0 - 0.01)
  $$
* **Unselected Categories:** Have **no spatial effect** ($0\,\text{m}$) and receive a default resistance value of $0.8$ (customizable globally and per category, including `NULL`).

### 4. Other Land Cover

All unique class values (`distinct`) from the selected field are extracted and individually assigned resistance values ($0.0\text{–}1.0$) or `NULL` (`NoData`). Areas outside these polygons remain $0.0$ (inactive) in the individual layer.

### 5. Overlay & Dynamic Mean Calculation

![Image Overlay Logic](./docs/images/Image_OverlayLogic_eng.jpeg)

For every pixel $(x, y)$ within the study area, the number of actually active individual layers $k \in \{0, 1, 2, 3, 4\}$ is determined first:

$$
R_{\text{Mean}}(x, y) = \begin{cases} \dfrac{1}{k} \displaystyle\sum_{i \in \text{active}} R_i(x, y) & \text{if } k > 0 \\ 0.5 & \text{if } k = 0 \end{cases}
$$

Finally, the **interior values** are applied to the combined output raster:

| Area | Final Value in Output Raster |
| :--- | :--- |
| **Forests / Woodlands ($\ge 0.5\,\text{ha}$)** | `0.01` |
| **Roads** | Category-specific resistance value (default: `1.0` selected / `0.8` unselected) |
| **Settlements** | `1.0` |
| **Land Cover Classes explicitly set to `NULL`** | `NoData` (`-9999.0`) |
| **Outside Study Area** | `NoData` (`-9999.0`) |

## Workflow & Usage

1. **Step 1 (Main Dialog):**
   * Select the 4 input datasets, the fields for road category and land cover class, the study area, and the desired raster resolution in meters.
   * *Alternatively, when restarting:* Select an existing configuration file under **0. Optional: Load saved parameter text file (`.txt`)** and click **Run** directly.
2. **Step 2 (Interactive Assignment Dialog):**
   * In the upper section, check road categories that should exert a spatial effect and define their influence distance and resistance value.
   * In the lower section, assign a resistance value (`0.0–1.0` or `NULL`) to each land cover class.
   * Optionally click **Save parameters to text file...** to document all settings, then click **OK** to start processing.

## Parameter Documentation (`.txt`)

The saved text file documents all parameters in a human-readable INI format and can be reloaded directly upon restarting (supports UTF-8 and ANSI/cp1252):

```ini
[DATENSAETZE]
INPUT_FOREST = C:/Data/forest.gpkg|layername=forest
INPUT_SETTLEMENT = C:/Data/settlement.gpkg|layername=settlement
INPUT_ROADS = C:/Data/roads.gpkg|layername=roads
ROAD_FIELD = EDGECAT
INPUT_OTHER_LC = C:/Data/landcover.gpkg|layername=polygons
LC_FIELD = LC_CLASS
STUDY_AREA = C:/Data/study_area.gpkg

[RASTER_UND_AUSGABE]
RESOLUTION = 5.0
USE_RASTER_PATCHING = True
APPLY_REPAIR_GEOMS = False
APPLY_QML_STYLE = True

[WALD_GEHOELZE]
SMALL_FOREST_MAX_HA = 0.5
SMALL_FOREST_BUF_DIST = 25.0
SMALL_FOREST_VAL = 0.05
FOREST_T1 = 10
FOREST_T2 = 100
FOREST_DIST_1 = 150.00
FOREST_DIST_2 = 250.00
FOREST_DIST_3 = 500.00

[SIEDLUNGSKOERPER]
SMALL_SETTLE_MAX_HA = 1.0
SMALL_SETTLE_VAL = 0.99
SETTLE_T1 = 10.0
SETTLE_T2 = 100.00
SETTLE_DIST_1 = 150.00
SETTLE_DIST_2 = 250.00
SETTLE_DIST_3 = 500.00

[STRASSEN_KATEGORIEN_ZUWEISUNG]
# Format: Kategorie = Beeinflussungsdistanz [m] | Widerstandswert (0 = keine Raumwirkung)
A = 150.0 | 1.0
B = 100.0 | 0.9
BS = 0.0 | 0.8
EA = 0.0 | 0.8
EH = 0.0 | 0.8
EN = 0.0 | 0.8
ES = 0.0 | 0.8
FS = 0.0 | 0.8
FW = 0.0 | 0.8
G = 0.0 | 0.8
GS = 0.0 | 0.8
GW = 0.0 | 0.8
I = 0.0 | 0.8
IO = 0.0 | 0.8
KR = 0.0 | 0.8
L = 100.0 | 0.9
N = 0.0 | 0.8
OW = 0.0 | 0.8
P = 0.0 | 0.8
PO = 0.0 | 0.8
PS = 0.0 | 0.8
PW = 0.0 | 0.8
R = 0.0 | 0.8
RW = 0.0 | 0.8
S = 0.0 | 0.8
SB = 0.0 | 0.8
SD = 0.0 | 0.8
U = 0.0 | 0.8
UR = 0.0 | 0.8
W = 0.0 | 0.8
WA = 0.0 | 0.8
WW = 0.0 | 0.8

[SONSTIGE_LANDBEDECKUNG]
DEFAULT_OTHER_LC_VAL = 0.5

[LC_KLASSEN_ZUWEISUNG]
ACKERLAND = 0.5
ALMEN = 0.1
GEMEINSCHAFTSWEIDE = 0.1
GESCHÜTZTER ANBAU = 0.4
GRÜNLAND = 0.1
SPEZIALKULTUREN = 0.5
WEINGARTENFLÄCHEN IM ERTRAG INKL. JUNGANLAGEN UND SCHNITTWEINGÄRTEN = 0.4

## Outputs & QML Color Ramp

* **Required Output:** Compressed, tiled 32-bit float GeoTIFF (`LZW`, `PREDICTOR=3`, `NoData = -9999.0`).
* **Optional Outputs:** All 4 individual layers (Forest, Settlement, Roads, Other Land Cover) can be exported separately for quality control.
* **Automatic Color Ramp (`.qml`):** Saved with the same base filename next to the GeoTIFF:

| Resistance Value | Color | Meaning |
| :--- | :--- | :--- |
| **`0.01`** | `#1a9641` (Dark Green) | Very low resistance (Forest $\ge 0.5\,\text{ha}$) |
| **`0.05`** | `#38a852` (Green) | Small woods / $25\,\text{m}$ buffer |
| **`0.25`** | `#a6d96a` (Light Green) | Low resistance |
| **`0.50`** | `#ffffbf` (Yellow) | Medium resistance / Default value |
| **`0.75`** | `#fdae61` (Orange) | High resistance |
| **`1.00`** | `#d7191c` (Red) | Maximum resistance (Settlement / Major Road) |

## Performance Notes

* **Maximum Speed:** Keep `Use fast raster-based patching = True` and `Apply 'Repair geometries (Structure)' = False`. When input layers share the target CRS, OGR sources (GeoPackage, Shapefile) are rasterized directly in C++.
* **Small Woods Buffer ($25\,\text{m}$):** In fast raster mode, the raster resolution should be $\le 25\,\text{m}$ (e.g., $10\,\text{m}$) so that the $25\,\text{m}$ buffer extends across neighboring pixels. At coarser resolutions (e.g., $30\,\text{m}$), the small woods pixels themselves receive the value $0.05$.
* **Batch & Model Execution:** Using the advanced parameters (`ROAD_MAPPING_JSON`, `LC_MAPPING_JSON`) or a `.txt` parameter file, the tool can also be run completely headless in the QGIS Graphical Modeler or via `qgis_process`.

### License

This project is licensed under the **GNU General Public License v3.0 (GPL-3.0)**, matching QGIS plugin and Processing script licensing requirements. See the [`LICENSE`](LICENSE) file for full terms.
```
