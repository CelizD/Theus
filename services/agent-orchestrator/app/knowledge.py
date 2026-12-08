from __future__ import annotations

from typing import Any

# Read-only failure mode catalog (mirrors infra/postgres/02_seed_pilot.sql)
FAILURE_MODE_CATALOG: dict[str, dict[str, Any]] = {
    "FM-BRG-001": {
        "code": "FM-BRG-001",
        "name": "Desgaste severo de rodamiento lado acople (DE)",
        "asset_type": "CENTRIFUGAL_PUMP",
        "requires_shutdown": True,
        "default_spare_parts": [
            {
                "part_code": "SKF-6308-2Z",
                "description": "Rodamiento rígido de bolas 6308-2Z",
                "quantity": 1,
                "in_stock": True,
                "available_qty": 4,
            }
        ],
        "recommended_action": "Programar inspección de espectro y reemplazo de rodamiento SKF-6308-2Z.",
    },
    "FM-MIS-002": {
        "code": "FM-MIS-002",
        "name": "Desalineación angular o paralela de acople",
        "asset_type": "CENTRIFUGAL_PUMP",
        "requires_shutdown": True,
        "default_spare_parts": [
            {
                "part_code": "CPL-ELAST-110",
                "description": "Elemento elastomérico de acople 110",
                "quantity": 1,
                "in_stock": True,
                "available_qty": 3,
            }
        ],
        "recommended_action": "Ejecutar alineación láser en caliente e inspeccionar el acople.",
    },
    "FM-UNB-003": {
        "code": "FM-UNB-003",
        "name": "Desbalanceo de impulsor",
        "asset_type": "CENTRIFUGAL_PUMP",
        "requires_shutdown": True,
        "default_spare_parts": [],
        "recommended_action": "Inspeccionar impulsor por erosión/incrustaciones y realizar balanceo dinámico.",
    },
    "FM-CAV-004": {
        "code": "FM-CAV-004",
        "name": "Cavitación por baja presión de succión (NPSH insuficiente)",
        "asset_type": "CENTRIFUGAL_PUMP",
        "requires_shutdown": False,
        "default_spare_parts": [],
        "recommended_action": "Verificar nivel de tanque de succión, filtro de entrada y apertura de válvula.",
    },
    "FM-LUB-005": {
        "code": "FM-LUB-005",
        "name": "Degradación o insuficiencia de lubricación en rodamientos",
        "asset_type": "CENTRIFUGAL_PUMP",
        "requires_shutdown": False,
        "default_spare_parts": [
            {
                "part_code": "OIL-ISO-VG68",
                "description": "Aceite sintético ISO VG 68 (litro)",
                "quantity": 2,
                "in_stock": True,
                "available_qty": 20,
            }
        ],
        "recommended_action": "Tomar muestra de aceite, verificar nivel y re-lubricar según especificación OEM.",
    },
}

# Read-only QSS historical work orders for corroborating evidence
QSS_HISTORICAL_WOS: dict[str, list[dict[str, Any]]] = {
    "FM-BRG-001": [
        {
            "source_type": "HISTORICAL_WO",
            "source_id": "QSS-WO-2025-1142",
            "excerpt": "Falla previa en PMP-101A con vibración RMS > 7.1 mm/s y temperatura de chumacera > 85 C; resuelta cambiando rodamiento SKF-6308-2Z.",
            "timestamp": "2025-09-14T11:20:00Z",
        }
    ],
    "FM-MIS-002": [
        {
            "source_type": "HISTORICAL_WO",
            "source_id": "QSS-WO-2025-0871",
            "excerpt": "Vibración elevada en 1X/2X RPM sin alza térmica severa en PMP-101A; corregida mediante alineación láser de acople.",
            "timestamp": "2025-06-03T09:15:00Z",
        }
    ],
    "FM-LUB-005": [
        {
            "source_type": "MANUAL_DOC",
            "source_id": "OEM-SULZER-CPT40-SEC7.3",
            "excerpt": "Manual OEM Sulzer CPT-40-200: incremento térmico sostenido > 75 C con vibración moderada indica degradación de lubricante ISO VG 68.",
            "timestamp": "2024-01-15T00:00:00Z",
        }
    ],
    "FM-CAV-004": [
        {
            "source_type": "MANUAL_DOC",
            "source_id": "OEM-SULZER-CPT40-SEC9.1",
            "excerpt": "Manual OEM Sulzer CPT-40-200: vibración errática de alta frecuencia con temperatura estable sugiere cavitación por bajo NPSH.",
            "timestamp": "2024-01-15T00:00:00Z",
        }
    ],
}
