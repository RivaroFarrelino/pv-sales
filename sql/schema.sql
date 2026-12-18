CREATE TABLE IF NOT EXISTS users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  username VARCHAR(50) NOT NULL,
  pin_hash VARCHAR(255) NOT NULL,
  name VARCHAR(120) NOT NULL,
  role ENUM('sales','atasan','kasir','super') NOT NULL DEFAULT 'sales',
  atasan_id INT NULL,
  sales_code VARCHAR(30) NULL,
  default_brand VARCHAR(30) NULL,
  default_dept VARCHAR(30) NULL,
  bank_name VARCHAR(60) NULL,
  bank_account VARCHAR(40) NULL,
  bank_holder VARCHAR(120) NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  must_change_pin TINYINT(1) NOT NULL DEFAULT 1,
  failed_logins INT NOT NULL DEFAULT 0,
  locked_until DATETIME NULL,
  last_login DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY ux_username (username),
  KEY ix_atasan (atasan_id),
  KEY ix_sales_code (sales_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS master_brand (
  code VARCHAR(30) NOT NULL PRIMARY KEY,
  name VARCHAR(150) NOT NULL DEFAULT '',
  active TINYINT(1) NOT NULL DEFAULT 1,
  run_id VARCHAR(40) NULL,
  synced_at DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS master_project (
  code VARCHAR(40) NOT NULL PRIMARY KEY,
  name VARCHAR(200) NOT NULL DEFAULT '',
  brand_code VARCHAR(30) NULL,
  active TINYINT(1) NOT NULL DEFAULT 1,
  run_id VARCHAR(40) NULL,
  synced_at DATETIME NULL,
  KEY ix_name (name),
  KEY ix_brand (brand_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS master_dept (
  code VARCHAR(30) NOT NULL PRIMARY KEY,
  name VARCHAR(150) NOT NULL DEFAULT '',
  active TINYINT(1) NOT NULL DEFAULT 1,
  run_id VARCHAR(40) NULL,
  synced_at DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS master_rekening (
  sales_code VARCHAR(30) NOT NULL PRIMARY KEY,
  bank_name VARCHAR(60) NULL,
  bank_account VARCHAR(40) NULL,
  bank_holder VARCHAR(120) NULL,
  run_id VARCHAR(40) NULL,
  synced_at DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS claims (
  id INT AUTO_INCREMENT PRIMARY KEY,
  claim_no VARCHAR(20) NULL,
  user_id INT NOT NULL,
  brand_code VARCHAR(30) NULL,
  project_code VARCHAR(40) NULL,
  project_name VARCHAR(200) NULL,
  dept_code VARCHAR(30) NULL,
  bank_name VARCHAR(60) NULL,
  bank_account VARCHAR(40) NULL,
  bank_holder VARCHAR(120) NULL,
  status ENUM('draft','menunggu_atasan','revisi','menunggu_kasir','siap_kirim','mengirim','terkirim','gagal_kirim','ditolak') NOT NULL DEFAULT 'draft',
  total_amount DECIMAL(18,2) NOT NULL DEFAULT 0,
  approved_amount DECIMAL(18,2) NOT NULL DEFAULT 0,
  receipt_count INT NOT NULL DEFAULT 0,
  atasan_id INT NULL,
  atasan_note VARCHAR(500) NULL,
  atasan_at DATETIME NULL,
  kasir_id INT NULL,
  kasir_at DATETIME NULL,
  sent_at DATETIME NULL,
  dingtalk_ref VARCHAR(120) NULL,
  send_error VARCHAR(500) NULL,
  send_attempts INT NOT NULL DEFAULT 0,
  submitted_at DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY ux_claim_no (claim_no),
  KEY ix_user_status (user_id, status),
  KEY ix_status (status, submitted_at),
  KEY ix_atasan_status (atasan_id, status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS receipts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  claim_id INT NOT NULL,
  user_id INT NOT NULL,
  file_name VARCHAR(80) NOT NULL,
  sha256 CHAR(64) NOT NULL,
  dhash BIGINT UNSIGNED NOT NULL DEFAULT 0,
  phash CHAR(64) NULL,
  width INT NULL,
  height INT NULL,
  ocr_status ENUM('pending','processing','done','failed') NOT NULL DEFAULT 'pending',
  ocr_started_at DATETIME NULL,
  ocr_error VARCHAR(300) NULL,
  ocr_json MEDIUMTEXT NULL,
  ocr_ms INT NULL,
  category VARCHAR(20) NULL,
  title VARCHAR(150) NULL,
  merchant VARCHAR(150) NULL,
  merchant_norm VARCHAR(150) NULL,
  receipt_no VARCHAR(80) NULL,
  receipt_no_norm VARCHAR(80) NULL,
  trx_code VARCHAR(80) NULL,
  trx_datetime DATETIME NULL,
  amount DECIMAL(18,2) NULL,
  ocr_amount DECIMAL(18,2) NULL,
  ocr_datetime DATETIME NULL,
  ocr_receipt_no VARCHAR(80) NULL,
  note VARCHAR(300) NULL,
  flags TEXT NULL,
  flag_level ENUM('ok','info','warn','block') NOT NULL DEFAULT 'ok',
  kasir_status ENUM('pending','confirmed','rejected') NOT NULL DEFAULT 'pending',
  kasir_note VARCHAR(300) NULL,
  kasir_by INT NULL,
  kasir_at DATETIME NULL,
  deleted TINYINT(1) NOT NULL DEFAULT 0,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  KEY ix_claim (claim_id, deleted),
  KEY ix_sha (sha256),
  KEY ix_rno (receipt_no_norm),
  KEY ix_trxno (trx_code),
  KEY ix_dt_amount (trx_datetime, amount),
  KEY ix_amount (amount),
  KEY ix_title (title),
  KEY ix_merchant (merchant_norm),
  KEY ix_created (created_at),
  KEY ix_ocr (ocr_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS etoll_rows (
  id INT AUTO_INCREMENT PRIMARY KEY,
  receipt_id INT NOT NULL,
  claim_id INT NOT NULL,
  card_no VARCHAR(40) NULL,
  trx_datetime DATETIME NULL,
  gate VARCHAR(120) NULL,
  gate_norm VARCHAR(120) NULL,
  kind VARCHAR(12) NULL,
  amount DECIMAL(18,2) NULL,
  balance DECIMAL(18,2) NULL,
  KEY ix_receipt (receipt_id),
  KEY ix_card_dt (card_no, trx_datetime),
  KEY ix_dt_gate (trx_datetime, gate_norm)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS counters (
  name VARCHAR(30) NOT NULL PRIMARY KEY,
  val INT NOT NULL DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS audit_log (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NULL,
  action VARCHAR(40) NOT NULL,
  entity VARCHAR(20) NOT NULL,
  entity_id INT NULL,
  detail TEXT NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  KEY ix_entity (entity, entity_id),
  KEY ix_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sync_runs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  entity VARCHAR(20) NOT NULL,
  run_id VARCHAR(40) NOT NULL,
  rows_in INT NOT NULL DEFAULT 0,
  deactivated INT NOT NULL DEFAULT 0,
  finished_at DATETIME NULL,
  created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY ux_entity_run (entity, run_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

ALTER TABLE users MODIFY role ENUM('sales','atasan','kasir','admin','super') NOT NULL DEFAULT 'sales';

UPDATE users SET role='super' WHERE role='admin';

ALTER TABLE users MODIFY role ENUM('sales','atasan','kasir','super') NOT NULL DEFAULT 'sales';