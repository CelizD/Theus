-- Seed data for Sprint 0 / Pilot Asset & Initial Failure Modes

INSERT INTO assets (
    asset_id, code, name, plant, area, asset_type, criticality, has_redundancy, sensors, metadata
) VALUES (
    '11111111-1111-4111-8111-111111111101',
    'PMP-101A',
    'Bomba Centrífuga de Proceso 101-A',
    'PLANTA-NORTE',
    'HIDROTRATAMIENTO',
    'CENTRIFUGAL_PUMP',
    'CRITICAL',
    FALSE,
    '[
      {"sensor_id": "VIB-101A-DE-H", "metric": "vibration_rms_mm_s", "unit": "mm/s", "protocol": "MQTT", "axis": "H"},
      {"sensor_id": "VIB-101A-NDE-V", "metric": "vibration_rms_mm_s", "unit": "mm/s", "protocol": "OPC_UA", "axis": "V"},
      {"sensor_id": "TMP-101A-BRG-DE", "metric": "bearing_temp_c", "unit": "C", "protocol": "OPC_UA", "axis": "NA"}
    ]'::jsonb,
    '{"manufacturer": "Sulzer", "model": "CPT-40-200", "rated_rpm": 1780}'::jsonb
) ON CONFLICT (asset_id) DO NOTHING;

INSERT INTO failure_modes (
    code, name, asset_type, iso_14224_code, symptoms, recommended_actions, default_spare_parts, requires_shutdown
) VALUES
(
    'FM-BRG-001',
    'Desgaste severo de rodamiento lado acople (DE)',
    'CENTRIFUGAL_PUMP',
    'BEA-WEA',
    '["Incremento sostenido de vibración RMS > 7.1 mm/s", "Aumento de temperatura en chumacera DE > 85 C", "Armónicos de frecuencia de paso de bolas (BPFO/BPFI)"]'::jsonb,
    '["Inspección termográfica y análisis de espectro", "Programar reemplazo de rodamiento SKF-6308-2Z", "Verificar alineación láser post-reemplazo"]'::jsonb,
    '["SKF-6308-2Z", "SEAL-MEC-40"]'::jsonb,
    TRUE
),
(
    'FM-MIS-002',
    'Desalineación angular o paralela de acople',
    'CENTRIFUGAL_PUMP',
    'ALI-MIS',
    '["Vibración axial elevada en 1X y 2X RPM", "Temperatura moderadamente alta en acople"]'::jsonb,
    '["Ejecutar alineación láser en caliente", "Inspeccionar elemento elastomérico del acople"]'::jsonb,
    '["CPL-ELAST-110"]'::jsonb,
    TRUE
),
(
    'FM-UNB-003',
    'Desbalanceo de impulsor',
    'CENTRIFUGAL_PUMP',
    'ROT-UNB',
    '["Pico dominante en 1X RPM en dirección radial", "Incremento proporcional a la carga"]'::jsonb,
    '["Inspeccionar impulsor por erosión o incrustaciones", "Balanceo dinámico en taller"]'::jsonb,
    '["IMP-40-200"]'::jsonb,
    TRUE
),
(
    'FM-CAV-004',
    'Cavitación por baja presión de succión (NPSH insuficiente)',
    'CENTRIFUGAL_PUMP',
    'HYD-CAV',
    '["Ruido de banda ancha en alta frecuencia", "Fluctuación de presión de descarga", "Vibración errática"]'::jsonb,
    '["Verificar nivel de tanque de succión y filtro de entrada", "Revisar válvula de succión parcialmente cerrada"]'::jsonb,
    '[]'::jsonb,
    FALSE
),
(
    'FM-LUB-005',
    'Degradación o insuficiencia de lubricación en rodamientos',
    'CENTRIFUGAL_PUMP',
    'LUB-DEF',
    '["Aumento gradual de temperatura en rodamiento sin pico 1X", "Incremento de energía ultrasónica / alta frecuencia"]'::jsonb,
    '["Tomar muestra de aceite y verificar nivel", "Re-lubricar según especificación OEM sin parada"]'::jsonb,
    '["OIL-ISO-VG68"]'::jsonb,
    FALSE
)
ON CONFLICT (code) DO NOTHING;
