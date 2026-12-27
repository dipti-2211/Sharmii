CREATE TABLE IF NOT EXISTS customers (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, do_not_call BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE IF NOT EXISTS technicians (
  id TEXT PRIMARY KEY, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS visits (
  service_date DATE NOT NULL, id TEXT NOT NULL, customer_id TEXT NOT NULL REFERENCES customers(id),
  original_tech TEXT REFERENCES technicians(id), original_slot TEXT,
  status TEXT NOT NULL CHECK (status IN ('scheduled','hold','cancelled','waiting')),
  reason TEXT NOT NULL,
  PRIMARY KEY(service_date,id), UNIQUE(service_date,customer_id),
  UNIQUE(service_date,original_tech,original_slot)
);
CREATE TABLE IF NOT EXISTS waiting_list (
  service_date DATE NOT NULL, visit_id TEXT NOT NULL, position INTEGER NOT NULL,
  wanted TEXT NOT NULL, promoted BOOLEAN NOT NULL,
  PRIMARY KEY(service_date,position), UNIQUE(service_date,visit_id),
  FOREIGN KEY(service_date,visit_id) REFERENCES visits(service_date,id)
);
CREATE TABLE IF NOT EXISTS call_responses (
  service_date DATE NOT NULL, visit_id TEXT NOT NULL, attempt INTEGER NOT NULL,
  raw_key TEXT, question TEXT, reply TEXT, outcome TEXT NOT NULL,
  PRIMARY KEY(service_date,visit_id,attempt),
  FOREIGN KEY(service_date,visit_id) REFERENCES visits(service_date,id)
);
-- Holds share this constraint with dispatches. A conflict aborts the whole plan.
CREATE TABLE IF NOT EXISTS schedule (
  service_date DATE NOT NULL, technician_id TEXT NOT NULL REFERENCES technicians(id),
  slot TEXT NOT NULL CHECK (slot IN ('09','11','14','16')), visit_id TEXT NOT NULL,
  PRIMARY KEY(service_date,technician_id,slot), UNIQUE(service_date,visit_id),
  FOREIGN KEY(service_date,visit_id) REFERENCES visits(service_date,id)
);
CREATE TABLE IF NOT EXISTS audit_outbox (
  document_id TEXT PRIMARY KEY, payload TEXT NOT NULL, delivered BOOLEAN NOT NULL DEFAULT FALSE
);
