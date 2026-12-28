-- Lo que necesita el indicador de riesgo de abandono y no estaba en la ficha
ALTER TABLE clientes
    ADD COLUMN sector text NOT NULL DEFAULT ''
        CHECK (sector IN ('', 'comercio', 'hosteleria', 'salud', 'servicios', 'taller')),
    ADD COLUMN cliente_desde date NOT NULL DEFAULT current_date CHECK (cliente_desde >= '1990-01-01');
UPDATE clientes SET cliente_desde = creado::date;

-- Clientes ficticios de la demostración, también en los CRM que ya estaban en marcha
UPDATE clientes c SET sector = d.sector, cliente_desde = d.desde::date
FROM (VALUES ('pedidos@laespiga.example', 'hosteleria', '2023-03-01'), ('taller@motorsur.example', 'taller', '2021-10-15'),
             ('admin@clinicamar.example', 'salud', '2019-05-20'), ('hola@librerianorte.example', 'comercio', '2026-11-02'),
             ('info@alameda.example', 'servicios', '2020-01-10')) AS d (correo, sector, desde)
WHERE c.correo = d.correo;
