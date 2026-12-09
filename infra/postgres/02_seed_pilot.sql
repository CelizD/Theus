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
),
(
    'FM-BRG-006',
    'Desgaste de rodamiento lado libre (NDE)',
    'CENTRIFUGAL_PUMP',
    'BEA-WEA',
    '["Vibración elevada en sensor NDE > 7.1 mm/s", "Ruido metálico en carcasa trasera"]'::jsonb,
    '["Programar reemplazo de rodamiento NDE", "Verificar holgura axial de eje"]'::jsonb,
    '["SKF-6307-2Z"]'::jsonb,
    TRUE
),
(
    'FM-SEL-007',
    'Fuga o desgaste de sello mecánico',
    'CENTRIFUGAL_PUMP',
    'SEA-LEA',
    '["Incremento térmico localizado en caja de sello", "Goteo visible o pérdida de presión de barrera"]'::jsonb,
    '["Inspeccionar plan API de sello", "Reemplazar cartucho de sello mecánico"]'::jsonb,
    '["SEAL-MEC-40"]'::jsonb,
    TRUE
),
(
    'FM-LOO-008',
    'Soltura mecánica en base o pernos de anclaje',
    'CENTRIFUGAL_PUMP',
    'MEC-LOO',
    '["Múltiples armónicos 1X, 2X, 3X, 4X en dirección vertical", "Vibración direccional en base"]'::jsonb,
    '["Verificar torque de pernos de anclaje", "Inspeccionar grout y planitud de base"]'::jsonb,
    '["BOLT-M16-88"]'::jsonb,
    FALSE
),
(
    'FM-BFT-009',
    'Eje flexionado o deformado',
    'CENTRIFUGAL_PUMP',
    'SHA-BEN',
    '["Alta vibración axial 1X con diferencia de fase de 180 grados", "Desgaste prematuro de sellos"]'::jsonb,
    '["Medir run-out de eje con reloj comparador", "Reemplazar o rectificar eje"]'::jsonb,
    '["SHAFT-CPT40"]'::jsonb,
    TRUE
),
(
    'FM-IMP-010',
    'Erosión o desgaste de anillos de desgaste del impulsor',
    'CENTRIFUGAL_PUMP',
    'IMP-WEA',
    '["Pérdida progresiva de presión de descarga", "Aumento de vibración a frecuencia de paso de álabes (BPF)"]'::jsonb,
    '["Evaluar curva hidráulica", "Programar reemplazo de anillos de desgaste"]'::jsonb,
    '["RING-WEAR-40"]'::jsonb,
    TRUE
),
(
    'FM-CPL-011',
    'Fatiga o fractura del elemento flexible de acople',
    'CENTRIFUGAL_PUMP',
    'CPL-FAI',
    '["Golpeteo intermitente en arranque", "Picos de vibración 2X y 3X en ambos lados del acople"]'::jsonb,
    '["Inspección estroboscópica del acople", "Reemplazar inserto elastomérico"]'::jsonb,
    '["CPL-ELAST-110"]'::jsonb,
    TRUE
),
(
    'FM-RES-012',
    'Resonancia estructural de tubería o soporte',
    'CENTRIFUGAL_PUMP',
    'STR-RES',
    '["Pico agudo de vibración sensible a pequeños cambios de RPM", "Amplificación en brida de descarga"]'::jsonb,
    '["Realizar prueba de impacto (bump test)", "Reforzar soportería de tubería"]'::jsonb,
    '[]'::jsonb,
    FALSE
),
(
    'FM-REC-013',
    'Recirculación interna por operación debajo de flujo mínimo',
    'CENTRIFUGAL_PUMP',
    'HYD-REC',
    '["Vibración subsíncrona aleatoria < 1X", "Incremento de temperatura de carcasa"]'::jsonb,
    '["Verificar válvula de flujo mínimo", "Ajustar punto de operación con operaciones"]'::jsonb,
    '[]'::jsonb,
    FALSE
),
(
    'FM-AIR-014',
    'Ingreso de aire o gas en línea de succión',
    'CENTRIFUGAL_PUMP',
    'HYD-AIR',
    '["Oscilación de corriente de motor", "Fluctuación de caudal y vibración errática"]'::jsonb,
    '["Revisar empaquetaduras y bridas de succión", "Purgar línea de succión"]'::jsonb,
    '["GSK-DN100"]'::jsonb,
    FALSE
),
(
    'FM-MOT-015',
    'Desbalanceo de fases o caída de voltaje en motor',
    'ELECTRIC_MOTOR',
    'ELC-UNB',
    '["Pico de vibración a 2x frecuencia de línea (120 Hz)", "Aumento de corriente y temperatura de estator"]'::jsonb,
    '["Medir desbalanceo de fases con analizador de calidad eléctrica", "Revisar conexiones en caja de bornes"]'::jsonb,
    '[]'::jsonb,
    FALSE
),
(
    'FM-MOT-016',
    'Barras de rotor rotas o agrietadas',
    'ELECTRIC_MOTOR',
    'ROT-BAR',
    '["Bandas laterales de frecuencia de paso de polos alrededor de 1X", "Modulación de corriente de motor"]'::jsonb,
    '["Ejecutar análisis MCSA (firma de corriente)", "Programar cambio de motor"]'::jsonb,
    '["MTR-30KW-4P"]'::jsonb,
    TRUE
),
(
    'FM-MOT-017',
    'Excentricidad de entrehierro en estator/rotor',
    'ELECTRIC_MOTOR',
    'ELC-ECC',
    '["Vibración a 2x frecuencia de línea que desaparece al desenergizar", "Calentamiento asimétrico"]'::jsonb,
    '["Inspección eléctrica y termográfica", "Verificar alojamientos de rodamientos"]'::jsonb,
    '["SKF-6308-2Z"]'::jsonb,
    TRUE
),
(
    'FM-MOT-018',
    'Obstrucción de ventilación y sobrecalentamiento de motor',
    'ELECTRIC_MOTOR',
    'THE-OVH',
    '["Temperatura de carcasa y rodamientos elevada sin cambio de vibración", "Aletas de enfriamiento sucias"]'::jsonb,
    '["Limpiar rejilla y aletas de ventilación", "Verificar giro de ventilador"]'::jsonb,
    '[]'::jsonb,
    FALSE
),
(
    'FM-GBX-019',
    'Desgaste de dientes de engranaje (pitting/spalling)',
    'GEARBOX',
    'GEA-WEA',
    '["Aumento de amplitud en frecuencia de engrane (GMF) con bandas laterales", "Partículas metálicas en aceite"]'::jsonb,
    '["Análisis ferrogáfico de aceite", "Inspección boroscópica de dientes"]'::jsonb,
    '["OIL-ISO-VG220"]'::jsonb,
    TRUE
),
(
    'FM-SEN-020',
    'Falla o desprendimiento de sensor de vibración/temperatura',
    'CENTRIFUGAL_PUMP',
    'INS-FAI',
    '["Lectura congelada, cero absoluto o saturación súbita fuera de rango físico", "Calidad de señal BAD/UNCERTAIN"]'::jsonb,
    '["Inspeccionar montaje y cableado del sensor", "Recalibrar o reemplazar sensor sin detener el activo"]'::jsonb,
    '["SENS-VIB-420"]'::jsonb,
    FALSE
)
ON CONFLICT (code) DO NOTHING;
