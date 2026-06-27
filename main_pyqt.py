import sys
import re
import os
import shutil
import json
import logging
import threading
import time
import platform
import subprocess
import csv
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP

import pandas as pd
import numpy as np
import pyodbc

from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QFormLayout,
    QLabel, QLineEdit, QPushButton, QComboBox, QTableWidget, QTableWidgetItem,
    QHeaderView, QMessageBox, QFileDialog, QTabWidget, QScrollArea, QFrame,
    QDialog, QGridLayout, QDateEdit, QSizePolicy, QGroupBox, QStackedWidget,
    QAbstractItemView, QProgressBar, QTextEdit, QCheckBox, QRadioButton,
    QSpinBox, QDoubleSpinBox, QSplitter
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal, QDate, QTimer, QSize, QPropertyAnimation, QEasingCurve
from PyQt6.QtGui import QFont, QDoubleValidator, QIntValidator, QIcon, QColor, QPalette, QLinearGradient, QPainter, QBrush

try:
    from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
    from matplotlib.figure import Figure
    import matplotlib.pyplot as plt
    import warnings as _mpl_warnings
    _mpl_warnings.filterwarnings("ignore", category=UserWarning, module="matplotlib")
    _mpl_warnings.filterwarnings("ignore", category=RuntimeWarning, module="matplotlib")
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False

# ─────────────────────────────────────────────────────────────
# GLOBAL CONSTANTS — Premium Light Theme
# ─────────────────────────────────────────────────────────────
BG_COLOR        = "#F5F7FA"
SIDEBAR_COLOR   = "#FFFFFF"
CARD_COLOR      = "#FFFFFF"

PRIMARY         = "#2563EB"
PRIMARY_DARK    = "#1D4ED8"
PRIMARY_LIGHT   = "#DBEAFE"
PRIMARY_HOVER   = "#3B82F6"
PRIMARY_ACTIVE  = "#1E40AF"

ACCENT          = "#0EA5E9"
ACCENT_LIGHT    = "#E0F2FE"
ACCENT_HOVER    = "#0284C7"

SECONDARY       = "#059669"
SUCCESS         = "#059669"
SUCCESS_HOVER   = "#047857"
DANGER          = "#DC2626"
DANGER_HOVER    = "#B91C1C"
WARNING         = "#D97706"
SIDEBAR_NAV_HOVER = "#F1F5F9"
CARD_RADIUS     = "14px"
SHADOW_COLOR    = "rgba(0,0,0,0.06)"

TEXT_PRIMARY    = "#0F172A"
TEXT_SECONDARY  = "#334155"
TEXT_MUTED      = "#64748B"

BORDER_COLOR    = "#E2E8F0"
INPUT_BG        = "#F8FAFC"
ROW_ALT         = "#F8FAFD"
SIDEBAR_ACTIVE_BG = "#DBEAFE"

SIDEBAR_BG      = "#FFFFFF"
HEADER_GRAD_1   = "#1E3A8A"
HEADER_GRAD_2   = "#0EA5E9"
FONT_FAMILY     = "Segoe UI"
FONT_FAMILY_CSS = "Segoe UI, Arial, sans-serif"
MONTH_NAMES     = ["January","February","March","April","May","June",
                   "July","August","September","October","November","December"]

# ─────────────────────────────────────────────────────────────
# LOGGING
# ─────────────────────────────────────────────────────────────
logging.basicConfig(
    filename="carbon_app.log",
    level=logging.INFO,
    format="%(asctime)s:%(levelname)s:%(message)s"
)

# ─────────────────────────────────────────────────────────────
# GLOBAL STATE
# ─────────────────────────────────────────────────────────────
emission_records  = []
document_logs     = []
record_id_counter = 0
_last_load_time   = 0
_cache_duration   = 60
_global_workers   = []

# ─────────────────────────────────────────────────────────────
# SYSTEM CONFIG
# ─────────────────────────────────────────────────────────────
system_config = {
    "company_name": "RMX Joss",
    "document_base": r"C:\Users\Public\RMXJoss",
    "units": ["C-49", "B-37", "C-91", "2B-4"],
    "scope_factors": {
        "Fuel":         {"Diesel": 2.54603, "Petrol": 2.296, "PNG": 2.02266, "LPG": 1.55537},
        "Refrigerants": {"R-22": 1810, "R-410A": 2088, "R32": 675},
        "Electricity":  {"Electricity": 0.6727}
    },
    "users": {
        "admin": {"email": "a", "password": "a", "role": "Admin"},
        "manager": [],
        "employee": []
    },
    "database": {
        "type": "MSSQL",
        "mssql": {
            "server":   "STANDBYSERVER",
            "database": "RMXCarbonDB",
            "user":     "sa",
            "password": "rmx@2017"
        }
    }
}

CONFIG_FILE = os.path.join(system_config["document_base"], "config.json")

def save_config():
    try:
        os.makedirs(system_config["document_base"], exist_ok=True)
        with open(CONFIG_FILE, "w") as f:
            json.dump(system_config, f, indent=4)
    except Exception as e:
        logging.error("Error saving config: " + str(e))

def load_config():
    try:
        if os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "r") as f:
                loaded = json.load(f)
            system_config.update(loaded)
            system_config["scope_factors"].setdefault("Refrigerants", {}).setdefault("R32", 675)
        else:
            save_config()
    except Exception as e:
        logging.error("Error loading config: " + str(e))

# ─────────────────────────────────────────────────────────────
# DATABASE
# ─────────────────────────────────────────────────────────────
def connect_mssql(server, database, user, password):
    drivers = [
        "ODBC Driver 18 for SQL Server",
        "ODBC Driver 17 for SQL Server",
        "ODBC Driver 13 for SQL Server",
        "SQL Server Native Client 11.0",
        "SQL Server"
    ]
    last_err = None
    for drv in drivers:
        for srv in [server, f"{server},1433"]:
            try:
                cs = (f"DRIVER={{{drv}}};SERVER={srv};DATABASE={database};"
                      f"UID={user};PWD={password};TrustServerCertificate=yes;"
                      f"Connection Timeout=10;")
                conn = pyodbc.connect(cs)
                logging.info(f"DB connected via {drv}")
                return conn
            except pyodbc.Error as e:
                last_err = str(e)
    logging.error(f"DB all drivers failed: {last_err}")
    return None

def get_db_connection():
    cfg = system_config["database"]["mssql"]
    return connect_mssql(cfg["server"], cfg["database"], cfg["user"], cfg["password"])

def to_date_str(val):
    if isinstance(val, str):  return val
    if hasattr(val, "strftime"): return val.strftime("%Y-%m-%d")
    return str(val)

def reset_connection_pool():
    pass

def update_total_value(factor, value_str):
    try:
        v = float(value_str)
        return f"{factor * v:.2f}"
    except:
        return "0.00"

def init_db():
    conn = get_db_connection()
    if not conn:
        return
    sqls = [
        """IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='EmissionRecords_scope_1_2' AND xtype='U')
           CREATE TABLE EmissionRecords_scope_1_2 (
             record_id INT IDENTITY(1,1) PRIMARY KEY,
             email NVARCHAR(255), entry_date DATE, month NVARCHAR(50),
             year NVARCHAR(10), company_unit NVARCHAR(50),
             emission_category NVARCHAR(50), emission_name NVARCHAR(50),
             emission_type NVARCHAR(50), sub_emission_name NVARCHAR(100),
             factor NUMERIC(18,4), value NUMERIC(18,4), total NUMERIC(18,4),
             remarks NVARCHAR(500), document NVARCHAR(500),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='solar_energy_data' AND xtype='U')
           CREATE TABLE solar_energy_data (
             id INT IDENTITY(1,1) PRIMARY KEY,
             gmail NVARCHAR(255), entry_date DATE, month NVARCHAR(50),
             year NVARCHAR(10), company_unit NVARCHAR(50), date DATE,
             inverter1 NUMERIC(18,4) DEFAULT 0, inverter2 NUMERIC(18,4) DEFAULT 0,
             inverter3 NUMERIC(18,4) DEFAULT 0, inverter4 NUMERIC(18,4) DEFAULT 0,
             old_total NUMERIC(18,4) DEFAULT 0, new_solar_inverter NUMERIC(18,4) DEFAULT 0,
             total_generated NUMERIC(18,4) DEFAULT 0,
             unit_type NVARCHAR(50) DEFAULT 'Kwh', remark NVARCHAR(500),
             document NVARCHAR(500), created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM sysobjects WHERE name='Users' AND xtype='U')
           BEGIN
             CREATE TABLE Users (
               id INT IDENTITY(1,1) PRIMARY KEY, Role NVARCHAR(50),
               Username NVARCHAR(255) UNIQUE, Password NVARCHAR(255),
               company_unit NVARCHAR(50), created_at DATETIME DEFAULT GETDATE()
             );
             INSERT INTO Users (Role,Username,Password,company_unit)
             VALUES ('Admin','admin@rmxjoss.com','admin123','Head Office');
           END""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='WaterWasteRecords')
           CREATE TABLE WaterWasteRecords (
             id INT IDENTITY(1,1) PRIMARY KEY, email NVARCHAR(255),
             entry_date DATETIME, month NVARCHAR(10), year NVARCHAR(10),
             company_unit NVARCHAR(255), category NVARCHAR(255),
             name NVARCHAR(255), type NVARCHAR(255), sub_type NVARCHAR(255),
             unit NVARCHAR(50), value NUMERIC(18,4), remarks NVARCHAR(500),
             document NVARCHAR(500), created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF COL_LENGTH('WaterWasteRecords','remarks') IS NULL
           ALTER TABLE WaterWasteRecords ADD remarks NVARCHAR(500)""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='water_wastewater_records')
           CREATE TABLE water_wastewater_records (
             id INT IDENTITY(1,1) PRIMARY KEY, email NVARCHAR(255),
             entry_date DATE, month NVARCHAR(50), year NVARCHAR(10),
             company_unit NVARCHAR(255), category NVARCHAR(255),
             name NVARCHAR(255), type NVARCHAR(255), sub_type NVARCHAR(255),
             unit NVARCHAR(50), value NUMERIC(18,4), remarks NVARCHAR(500),
             document NVARCHAR(500), created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='ProductionData')
           CREATE TABLE ProductionData (
             record_id INT IDENTITY(1,1) PRIMARY KEY, email NVARCHAR(255),
             entry_date DATE, month NVARCHAR(50), year NVARCHAR(10),
             unit NVARCHAR(50), num_pieces INT, prod_unit NVARCHAR(50),
             value NUMERIC(18,4), document NVARCHAR(500),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='purchase_good_and_service')
           CREATE TABLE purchase_good_and_service (
             id INT IDENTITY(1,1) PRIMARY KEY, company_unit NVARCHAR(50),
             Month NVARCHAR(50), Year NVARCHAR(10), ItemName NVARCHAR(255),
             Emission_Name NVARCHAR(100), Sub_Emission_Name NVARCHAR(100),
             Emission_Type NVARCHAR(100), Unit NVARCHAR(50),
             QTY NUMERIC(18,4), Factor NUMERIC(18,6), total NUMERIC(18,4),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='employees_commute_emission')
           CREATE TABLE employees_commute_emission (
             EMPCODE VARCHAR(20), EMPNAME VARCHAR(100), ADDRESS VARCHAR(200),
             DISTANCE DECIMAL(10,2), VEHICLE VARCHAR(50), WORKUNIT VARCHAR(50),
             FUELTYPE VARCHAR(50), MONTH TINYINT, YEAR SMALLINT,
             PRESENTDAYS INT, FACTOR DECIMAL(18,6), TOTAL_EMISSION DECIMAL(18,4),
             Emission_Name NVARCHAR(100) DEFAULT 'Employee Commute',
             PRIMARY KEY (EMPCODE, YEAR, MONTH)
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='emission_master_data')
           CREATE TABLE emission_master_data (
             id INT IDENTITY(1,1) PRIMARY KEY,
             Emission_Category NVARCHAR(100), Emission_Name NVARCHAR(100),
             Emission_Type NVARCHAR(100), Sub_Emission_Name NVARCHAR(100),
             Unit NVARCHAR(50), Factor NUMERIC(18,6), Year NVARCHAR(10),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF COL_LENGTH('emission_master_data','Year') IS NULL
           ALTER TABLE emission_master_data ADD Year NVARCHAR(10)""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='BusinessTravelRecords')
           CREATE TABLE BusinessTravelRecords (
             id INT IDENTITY(1,1) PRIMARY KEY, email NVARCHAR(255),
             entry_date DATETIME, month NVARCHAR(50), year NVARCHAR(10),
             company_unit NVARCHAR(50), category NVARCHAR(100),
             section NVARCHAR(50),
             origin NVARCHAR(255), destination NVARCHAR(255),
             travel_class NVARCHAR(100), trip_type NVARCHAR(100),
             flight_co2e NUMERIC(18,4),
             country NVARCHAR(255), rooms INT, nights INT,
             hotel_factor NUMERIC(18,6), hotel_co2e NUMERIC(18,4),
             vehicle NVARCHAR(100), vehicle_type NVARCHAR(100),
             fuel NVARCHAR(100), unit NVARCHAR(50),
             vehicle_factor NUMERIC(18,6), distance NUMERIC(18,4),
             vehicle_co2e NUMERIC(18,4), document NVARCHAR(500),
             created_at DATETIME DEFAULT GETDATE(),
             updated_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='refrigerant_records')
           CREATE TABLE refrigerant_records (
             id INT IDENTITY(1,1) PRIMARY KEY,
             email NVARCHAR(255), entry_date DATE, month NVARCHAR(50),
             year NVARCHAR(10), company_unit NVARCHAR(255),
             item NVARCHAR(50), unit NVARCHAR(50) DEFAULT 'kg',
             quantity NUMERIC(18,4),
             remarks NVARCHAR(500), document NVARCHAR(500),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='waste_records')
           CREATE TABLE waste_records (
             id INT IDENTITY(1,1) PRIMARY KEY,
             email NVARCHAR(255), entry_date DATE, month NVARCHAR(50),
             year NVARCHAR(10), company_unit NVARCHAR(255),
             category NVARCHAR(100), type NVARCHAR(100),
             unit NVARCHAR(50) DEFAULT 'kg',
             quantity NUMERIC(18,4),
             remarks NVARCHAR(500), document NVARCHAR(500),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='country_emission_factors')
           CREATE TABLE country_emission_factors (
             id INT IDENTITY(1,1) PRIMARY KEY,
             country NVARCHAR(100), emission_factor NUMERIC(18,6),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='energy_records')
           CREATE TABLE energy_records (
             id INT IDENTITY(1,1) PRIMARY KEY,
             email NVARCHAR(255), entry_date DATE, month NVARCHAR(50),
             year NVARCHAR(10), company_unit NVARCHAR(255),
             category NVARCHAR(50), energy_type NVARCHAR(50),
             vehicle_name NVARCHAR(255), unit NVARCHAR(50),
             value NUMERIC(18,4), conversion_factor NUMERIC(18,6),
             value_gj NUMERIC(18,4), remarks NVARCHAR(500),
             document NVARCHAR(500), created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF COL_LENGTH('energy_records','energy_subtype') IS NULL
           ALTER TABLE energy_records ADD energy_subtype NVARCHAR(100)""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='production_records')
           CREATE TABLE production_records (
             id INT IDENTITY(1,1) PRIMARY KEY,
             email NVARCHAR(255), entry_date DATE, month NVARCHAR(50),
             year NVARCHAR(10), company_unit NVARCHAR(255),
             comp_c NVARCHAR(100),
             ship_no NVARCHAR(100), qty NUMERIC(18,4),
             net_wt NUMERIC(18,4), gross_wt NUMERIC(18,4),
             remarks NVARCHAR(500), document NVARCHAR(500),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF COL_LENGTH('production_records','comp_c') IS NULL
           ALTER TABLE production_records ADD comp_c NVARCHAR(100)""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='Business_travel_emission_factors')
           CREATE TABLE Business_travel_emission_factors (
             id INT IDENTITY(1,1) PRIMARY KEY,
             vehicle NVARCHAR(255),
             type NVARCHAR(255),
             fuel NVARCHAR(255),
             factor NUMERIC(18,6),
             created_at DATETIME DEFAULT GETDATE()
           )""",
        """IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME='vehicle_master')
           BEGIN
             CREATE TABLE vehicle_master (
               id INT IDENTITY(1,1) PRIMARY KEY,
               vehicle_name NVARCHAR(255),
               company_unit NVARCHAR(255),
               created_at DATETIME DEFAULT GETDATE()
             );
             INSERT INTO vehicle_master (vehicle_name, company_unit) VALUES
             ('DL12CM5150 (Eco Van)', 'C-49'),
             ('DL1LAF9486 (Super Carry -Cargo)', 'C-91'),
             ('DL1LAG8250 (Super Carry- Cargo)', '2B-4'),
             ('DL1LAH9903 (Super Carry - Cargo)', '2B-4'),
             ('DL1LAM4185 (Super Carry - Cargo)', 'B-37'),
             ('DL12CT9264 (Ertiga Car)', 'C-49'),
             ('DL5CV2507 (Ertiga Car)', 'C-49');
           END"""
    ]
    try:
        cur = conn.cursor()
        for s in sqls:
            try:
                cur.execute(s)
            except Exception as e:
                logging.warning(f"Init SQL warning: {e}")
        conn.commit()
        logging.info("DB initialized")
    except Exception as e:
        logging.error(f"DB init error: {e}")
    finally:
        conn.close()

def authenticate_user(email, password):
    try:
        conn = get_db_connection()
        if not conn:
            return None
        cur = conn.cursor()
        cur.execute("SELECT Role, Username, company_unit FROM Users WHERE Username=? AND Password=?",
                    (email, password))
        r = cur.fetchone()
        conn.close()
        if r:
            return {"role": r[0], "username": r[1], "company_unit": r[2]}
        return None
    except Exception as e:
        logging.error(f"Auth error: {e}")
        return None

def load_emission_records(force=False):
    global emission_records, _last_load_time
    if not force and emission_records and (time.time()-_last_load_time) < _cache_duration:
        return
    conn = get_db_connection()
    if not conn: return
    try:
        cur = conn.cursor()
        cur.execute("""SELECT email,entry_date,month,year,company_unit,emission_category,
                              emission_name,emission_type,sub_emission_name,factor,value,total,remarks,document
                       FROM EmissionRecords_scope_1_2 ORDER BY entry_date DESC""")
        rows = cur.fetchall()
        emission_records.clear()
        for row in rows:
            try:
                emission_records.append((
                    row[0],
                    row[1].strftime("%Y-%m-%d") if hasattr(row[1],"strftime") else str(row[1]),
                    row[2],row[3],row[4],row[5],row[6],row[7],row[8],
                    str(row[9]) if row[9] is not None else "",
                    str(row[10]) if row[10] is not None else "",
                    str(row[11]) if row[11] is not None else "",
                    row[12] or "", row[13] or ""
                ))
            except: continue
        _last_load_time = time.time()
    except Exception as e:
        logging.error(f"Load records: {e}")
    finally:
        conn.close()

def save_business_travel_rows(rows):
    conn = get_db_connection()
    if not conn:
        raise Exception("DB connection not available")
    cur = conn.cursor()
    insert_sql = """
    INSERT INTO BusinessTravelRecords
    (email, entry_date, month, year, company_unit, category, section,
     origin, destination, travel_class, trip_type, flight_co2e,
     country, rooms, nights, hotel_factor, hotel_co2e,
     vehicle, vehicle_type, fuel, unit, vehicle_factor, distance, vehicle_co2e,
     document, created_at, updated_at)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, GETDATE(), GETDATE());
    """
    for r in rows:
        cur.execute(insert_sql, (
            r.get("email"), r.get("entry_date"), r.get("month"), r.get("year"),
            r.get("company_unit"), r.get("category"), r.get("section"),
            r.get("origin"), r.get("destination"), r.get("travel_class"), r.get("trip_type"),
            r.get("flight_co2e"),
            r.get("country"), r.get("rooms"), r.get("nights"),
            r.get("hotel_factor"), r.get("hotel_co2e"),
            r.get("vehicle"), r.get("vehicle_type"), r.get("fuel"), r.get("unit"),
            r.get("vehicle_factor"), r.get("distance"), r.get("vehicle_co2e"),
            r.get("document")
        ))
    conn.commit(); cur.close(); conn.close()

class DBLoadWorker(QThread):
    finished = pyqtSignal()
    def run(self):
        try:
            init_db()
            load_emission_records()
            self.finished.emit()
        except: pass

def load_emission_records_async(callback=None):
    w = DBLoadWorker()
    _global_workers.append(w)
    def done():
        if w in _global_workers: _global_workers.remove(w)
        if callback: callback()
    w.finished.connect(done)
    w.start()

# ─────────────────────────────────────────────────────────────
# DOCUMENT MANAGEMENT
# ─────────────────────────────────────────────────────────────
class DocumentManagementSystem:
    def __init__(self):
        self.base_dir = system_config["document_base"]

    def save_document(self, fp, unit, date_str, em_name, em_type, uploader):
        try:
            try:
                dt = datetime.strptime(date_str, "%Y-%m-%d")
            except:
                dt = datetime.now()
            folder = os.path.join(self.base_dir, unit, dt.strftime("%Y"), dt.strftime("%m_%B"))
            os.makedirs(folder, exist_ok=True)
            code = f"{unit}_{dt.strftime('%d_%m_%Y')}_{em_name}_{em_type}"
            ext  = os.path.splitext(fp)[1]
            dest = os.path.join(folder, f"{code}{ext}")
            ver  = 1
            while os.path.exists(dest):
                ver += 1
                dest = os.path.join(folder, f"{code}_v{ver}{ext}")
            shutil.copy(fp, dest)
            logging.info(f"Doc saved: {dest}")
            return dest
        except Exception as e:
            logging.error(f"Doc save error: {e}")
            return fp

doc_manager = DocumentManagementSystem()

def open_file(path):
    if not path or not os.path.exists(path):
        return False
    try:
        if platform.system() == "Windows": os.startfile(path)
        elif platform.system() == "Darwin": subprocess.call(["open", path])
        else: subprocess.call(["xdg-open", path])
        return True
    except: return False

# ─────────────────────────────────────────────────────────────
# CUSTOM WIDGETS
# ─────────────────────────────────────────────────────────────
class NumericLineEdit(QLineEdit):
    def __init__(self, val="", parent=None):
        super().__init__(val, parent)
        self.setValidator(QDoubleValidator())

class GradientHeader(QWidget):
    def __init__(self, title, subtitle="", parent=None):
        super().__init__(parent)
        self.title    = title
        self.subtitle = subtitle
        self.setMinimumHeight(80)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Rich blue gradient
        grad = QLinearGradient(0, 0, self.width(), self.height())
        grad.setColorAt(0,   QColor("#1E40AF"))
        grad.setColorAt(0.5, QColor("#2563EB"))
        grad.setColorAt(1,   QColor("#0EA5E9"))
        p.fillRect(self.rect(), grad)
        # Subtle white dot-grid overlay
        p.setPen(QColor(255, 255, 255, 18))
        for x in range(0, self.width(), 22):
            for y in range(0, self.height(), 22):
                p.drawPoint(x, y)
        # Bottom highlight line
        hi = QLinearGradient(0, 0, self.width(), 0)
        hi.setColorAt(0, QColor(255,255,255,0))
        hi.setColorAt(0.4, QColor(255,255,255,60))
        hi.setColorAt(1, QColor(255,255,255,0))
        p.fillRect(0, self.height()-2, self.width(), 2, hi)
        # White left accent bar
        p.fillRect(0, 16, 4, self.height()-32, QColor(255,255,255,180))
        # Title
        p.setPen(QColor("#FFFFFF"))
        if self.subtitle:
            p.setFont(QFont(FONT_FAMILY, 17, QFont.Weight.Bold))
            p.drawText(24, 36, self.title)
            p.setFont(QFont(FONT_FAMILY, 10))
            p.setPen(QColor("#BFDBFE"))
            p.drawText(24, 56, self.subtitle)
        else:
            p.setFont(QFont(FONT_FAMILY, 17, QFont.Weight.Bold))
            p.drawText(24, 47, self.title)

class StatCard(QFrame):
    def __init__(self, label, value, color=PRIMARY, parent=None):
        super().__init__(parent)
        self._color = color
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.setStyleSheet(f"""
            QFrame {{
                background: {CARD_COLOR};
                border-radius: 10px;
                border: 1.5px solid {BORDER_COLOR};
            }}
        """)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 16, 14, 12)
        lay.setSpacing(3)
        self.val_lbl = QLabel(str(value))
        self.val_lbl.setFont(QFont(FONT_FAMILY, 17, QFont.Weight.Bold))
        self.val_lbl.setStyleSheet(f"color: {color}; border: none;")
        lbl = QLabel(label)
        lbl.setFont(QFont(FONT_FAMILY, 9))
        lbl.setStyleSheet(f"color: {TEXT_MUTED}; border: none; font-weight: 700; letter-spacing: 0.4px;")
        lbl.setWordWrap(True)
        lay.addWidget(self.val_lbl)
        lay.addWidget(lbl)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._color))
        p.drawRoundedRect(0, 0, self.width(), 3, 2, 2)

    def set_value(self, v):
        self.val_lbl.setText(str(v))

def create_card(parent_layout=None):
    f = QFrame()
    f.setObjectName("card")
    f.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
    f.setStyleSheet(f"""
        QFrame#card {{
            background: {CARD_COLOR};
            border-radius: {CARD_RADIUS};
            border: 1px solid {BORDER_COLOR};
        }}
    """)
    if parent_layout is not None:
        parent_layout.addWidget(f)
    return f

def make_btn(text, color=PRIMARY, hover=PRIMARY_HOVER):
    b = QPushButton(text)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setStyleSheet(f"""
        QPushButton {{
            background: {color};
            color: white;
            border-radius: 8px;
            padding: 9px 22px;
            font-weight: 700;
            font-size: 12px;
            border: none;
            letter-spacing: 0.2px;
        }}
        QPushButton:hover {{ background: {hover}; }}
        QPushButton:pressed {{ background: {hover}; margin-top: 1px; }}
    """)
    return b

def make_section_label(text):
    l = QLabel(text)
    l.setFont(QFont(FONT_FAMILY, 12, QFont.Weight.Bold))
    l.setStyleSheet(f"color: {PRIMARY}; padding: 2px 0; letter-spacing: 0.2px;")
    return l

def make_label_header(text):
    l = QLabel(text)
    l.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold))
    l.setStyleSheet(f"color: {TEXT_MUTED}; letter-spacing: 0.5px; text-transform: uppercase;")
    return l

# ─────────────────────────────────────────────────────────────
# GLOBAL STYLESHEET
# ─────────────────────────────────────────────────────────────
APP_STYLESHEET = f"""
QMainWindow, QDialog, QWidget {{
    background-color: {BG_COLOR};
    color: {TEXT_PRIMARY};
    font-family: {FONT_FAMILY_CSS};
    font-size: 13px;
}}
QLabel {{
    background: transparent;
    color: {TEXT_PRIMARY};
}}
QLineEdit, QComboBox, QDateEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {INPUT_BG};
    border: 1.5px solid {BORDER_COLOR};
    border-radius: 8px;
    padding: 9px 13px;
    min-height: 22px;
    color: {TEXT_PRIMARY};
    font-size: 13px;
    selection-background-color: {PRIMARY_LIGHT};
    selection-color: {PRIMARY};
}}
QTextEdit {{
    background-color: {INPUT_BG};
    border: 1.5px solid {BORDER_COLOR};
    border-radius: 8px;
    padding: 10px 14px;
    color: {TEXT_PRIMARY};
    font-size: 13px;
}}
QLineEdit:focus, QComboBox:focus, QDateEdit:focus,
QSpinBox:focus, QDoubleSpinBox:focus, QTextEdit:focus {{
    border: 2px solid {PRIMARY};
    background-color: #FFFFFF;
}}
QLineEdit:hover, QComboBox:hover, QDateEdit:hover {{
    border-color: #94A3B8;
}}
QLineEdit:read-only {{
    background-color: {INPUT_BG};
    color: {TEXT_MUTED};
    border-color: {BORDER_COLOR};
}}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{
    image: none;
    border-left: 5px solid transparent;
    border-right: 5px solid transparent;
    border-top: 5px solid {TEXT_MUTED};
    margin-right: 10px;
}}
QComboBox QAbstractItemView {{
    background: {CARD_COLOR};
    border: 1px solid {BORDER_COLOR};
    selection-background-color: {PRIMARY_LIGHT};
    selection-color: {PRIMARY};
    outline: none;
    padding: 4px;
    border-radius: 8px;
    color: {TEXT_PRIMARY};
}}
QPushButton {{
    background-color: {PRIMARY};
    color: white;
    border: none;
    border-radius: 8px;
    padding: 9px 20px;
    font-weight: 700;
    font-size: 12px;
    min-height: 32px;
    letter-spacing: 0.2px;
}}
QPushButton:hover {{ background-color: {PRIMARY_HOVER}; }}
QPushButton:pressed {{ background-color: {PRIMARY_DARK}; }}
QPushButton:disabled {{ background-color: {BORDER_COLOR}; color: {TEXT_MUTED}; }}
QPushButton[objectName="DangerBtn"] {{
    background-color: transparent;
    color: {DANGER};
    border: 1.5px solid {DANGER};
}}
QPushButton[objectName="DangerBtn"]:hover {{
    background-color: {DANGER};
    color: white;
}}
QPushButton[objectName="AccentBtn"] {{
    background-color: {ACCENT};
    color: white;
}}
QPushButton[objectName="AccentBtn"]:hover {{ background-color: {ACCENT_HOVER}; }}
QPushButton[objectName="NeutralBtn"] {{
    background-color: white;
    color: {TEXT_SECONDARY};
    border: 1.5px solid {BORDER_COLOR};
}}
QPushButton[objectName="NeutralBtn"]:hover {{
    background-color: {PRIMARY_LIGHT};
    color: {PRIMARY};
    border-color: {PRIMARY};
}}
QTabWidget::pane {{
    border: 1.5px solid {BORDER_COLOR};
    background: {CARD_COLOR};
    border-radius: 12px;
    margin-top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {TEXT_MUTED};
    padding: 10px 22px;
    font-weight: 600;
    font-size: 12px;
    border-bottom: 2px solid transparent;
    margin-right: 2px;
}}
QTabBar::tab:selected {{
    color: {PRIMARY};
    border-bottom: 2px solid {PRIMARY};
    background: transparent;
}}
QTabBar::tab:hover {{ color: {TEXT_PRIMARY}; }}
QTableWidget {{
    background: {CARD_COLOR};
    border: 1.5px solid {BORDER_COLOR};
    border-radius: 10px;
    gridline-color: #F1F5F9;
    selection-background-color: {PRIMARY_LIGHT};
    selection-color: {PRIMARY};
    alternate-background-color: {ROW_ALT};
    outline: none;
    font-size: 12px;
}}
QTableWidget::item {{ padding: 9px 12px; border: none; color: {TEXT_PRIMARY}; }}
QTableWidget::item:selected {{ color: {PRIMARY}; background: {PRIMARY_LIGHT}; }}
QHeaderView::section {{
    background-color: #F8FAFC;
    color: {TEXT_MUTED};
    font-weight: 700;
    font-size: 11px;
    padding: 10px 12px;
    border: none;
    border-bottom: 1.5px solid {BORDER_COLOR};
    letter-spacing: 0.4px;
}}
QScrollArea {{ border: none; background: transparent; }}
QScrollBar:vertical {{
    background: transparent;
    width: 6px;
    border-radius: 3px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: #CBD5E1;
    border-radius: 3px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {PRIMARY}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{
    background: transparent;
    height: 6px;
    border-radius: 3px;
}}
QScrollBar::handle:horizontal {{
    background: #CBD5E1;
    border-radius: 3px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{ background: {PRIMARY}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QGroupBox {{
    border: 1.5px solid {BORDER_COLOR};
    border-radius: 10px;
    margin-top: 14px;
    padding-top: 18px;
    font-weight: 600;
    color: {TEXT_PRIMARY};
    background: {CARD_COLOR};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 0 10px;
    color: {PRIMARY};
    font-size: 11px;
    font-weight: 700;
    letter-spacing: 0.3px;
}}
QFrame#card {{
    background: {CARD_COLOR};
    border-radius: {CARD_RADIUS};
    border: 1.5px solid {BORDER_COLOR};
}}
QCheckBox {{
    color: {TEXT_PRIMARY};
    spacing: 8px;
}}
QCheckBox::indicator {{
    width: 16px; height: 16px;
    border: 1.5px solid {BORDER_COLOR};
    border-radius: 4px;
    background: {INPUT_BG};
}}
QCheckBox::indicator:checked {{
    background: {PRIMARY};
    border-color: {PRIMARY};
}}
"""

# ─────────────────────────────────────────────────────────────
# LOGIN PAGE
# ─────────────────────────────────────────────────────────────
class LoginPage(QWidget):
    login_success = pyqtSignal()

    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.setStyleSheet(f"background: {BG_COLOR};")
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        outer = QFrame()
        outer.setFixedWidth(440)
        outer.setStyleSheet("background: transparent;")
        ol = QVBoxLayout(outer); ol.setContentsMargins(0,0,0,0); ol.setSpacing(0)

        card = QFrame()
        card.setFixedWidth(440)
        card.setStyleSheet(f"""
            QFrame {{
                background: {CARD_COLOR};
                border-radius: 20px;
                border: 1.5px solid {BORDER_COLOR};
            }}
        """)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(48, 44, 48, 44)
        cl.setSpacing(16)

        # Top blue accent bar
        accent_bar = QFrame()
        accent_bar.setFixedHeight(4)
        accent_bar.setStyleSheet(f"""
            background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                stop:0 {PRIMARY_DARK}, stop:0.5 {PRIMARY}, stop:1 {ACCENT});
            border: none; border-radius: 2px;
        """)
        cl.addWidget(accent_bar)
        cl.addSpacing(6)

        logo = QLabel("🌿")
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet("font-size: 46px; border: none;")
        cl.addWidget(logo)

        title = QLabel("RMX Joss")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setFont(QFont(FONT_FAMILY, 22, QFont.Weight.Bold))
        title.setStyleSheet(f"color: {TEXT_PRIMARY}; border: none; letter-spacing: 0.5px;")
        cl.addWidget(title)

        sub = QLabel("Carbon Tracking System")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 12px; border: none; font-weight: 600; letter-spacing: 0.3px;")
        cl.addWidget(sub)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"background: {BORDER_COLOR}; border: none; max-height: 1px;")
        cl.addWidget(sep)
        cl.addSpacing(2)

        user_lbl = QLabel("USERNAME")
        user_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:10px;font-weight:700;letter-spacing:0.8px;border:none;")
        cl.addWidget(user_lbl)
        self.email_inp = QLineEdit()
        self.email_inp.setPlaceholderText("Enter your username or email")
        self.email_inp.setFixedHeight(44)
        cl.addWidget(self.email_inp)

        pass_lbl = QLabel("PASSWORD")
        pass_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:10px;font-weight:700;letter-spacing:0.8px;border:none;")
        cl.addWidget(pass_lbl)
        self.pass_inp = QLineEdit()
        self.pass_inp.setPlaceholderText("Enter your password")
        self.pass_inp.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_inp.setFixedHeight(44)
        cl.addWidget(self.pass_inp)

        cl.addSpacing(4)
        self.login_btn = QPushButton("SIGN IN")
        self.login_btn.setFixedHeight(46)
        self.login_btn.setStyleSheet(f"""
            QPushButton {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 {PRIMARY_DARK}, stop:1 {PRIMARY});
                color: white;
                font-weight: 800;
                font-size: 13px;
                border-radius: 8px;
                border: none;
                letter-spacing: 1.2px;
            }}
            QPushButton:hover {{ background: {PRIMARY_HOVER}; }}
            QPushButton:pressed {{ background: {PRIMARY_DARK}; margin-top: 1px; }}
            QPushButton:disabled {{ background: {BORDER_COLOR}; color: {TEXT_MUTED}; }}
        """)
        self.login_btn.clicked.connect(self.do_login)
        cl.addWidget(self.login_btn)

        self.status_lbl = QLabel("")
        self.status_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_lbl.setStyleSheet(f"color: {DANGER}; border: none; font-size: 12px;")
        cl.addWidget(self.status_lbl)

        self.pass_inp.returnPressed.connect(self.do_login)
        ol.addWidget(card)

        ver_lbl = QLabel("RMX Joss Environmental Solutions")
        ver_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ver_lbl.setStyleSheet(f"color: {TEXT_MUTED}; font-size: 10px; border: none; padding-top: 14px;")
        ol.addWidget(ver_lbl)

        lay.addWidget(outer)

    def do_login(self):
        email = self.email_inp.text().strip()
        pwd   = self.pass_inp.text().strip()
        if not email or not pwd:
            self.status_lbl.setText("Please enter credentials.")
            return
        self.login_btn.setEnabled(False)
        self.login_btn.setText("Signing in…")
        result = authenticate_user(email, pwd)
        self.login_btn.setEnabled(True)
        self.login_btn.setText("Sign In")
        if result:
            self.controller.current_user = result["username"]
            self.controller.user_role    = result["role"]
            self.controller.company_unit = result.get("company_unit", "")
            self.controller.email        = result["username"]
            self.login_success.emit()
        else:
            self.status_lbl.setText("Invalid credentials. Please try again.")

    def reset(self):
        self.email_inp.clear(); self.pass_inp.clear(); self.status_lbl.clear()

# ─────────────────────────────────────────────────────────────
# SIDEBAR BUTTON
# ─────────────────────────────────────────────────────────────
class SidebarButton(QPushButton):
    def __init__(self, icon_text, label, page_key, controller):
        super().__init__()
        self.page_key   = page_key
        self.controller = controller
        self.setCheckable(True)
        self.setText(f"  {icon_text}  {label}")
        self.setFixedHeight(40)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._update_style(False)
        self.clicked.connect(lambda: controller.show_frame(page_key))

    def set_active(self, active):
        self.setChecked(active)
        self._update_style(active)

    def _update_style(self, active):
        if active:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: {PRIMARY_LIGHT};
                    color: {PRIMARY};
                    border: none;
                    border-left: 3px solid {PRIMARY};
                    border-radius: 0px;
                    border-top-right-radius: 8px;
                    border-bottom-right-radius: 8px;
                    text-align: left;
                    padding: 0 14px 0 11px;
                    font-weight: 700;
                    font-size: 12px;
                }}
            """)
        else:
            self.setStyleSheet(f"""
                QPushButton {{
                    background: transparent;
                    color: {TEXT_SECONDARY};
                    border: none;
                    border-radius: 8px;
                    text-align: left;
                    padding: 0 14px;
                    font-weight: 500;
                    font-size: 12px;
                }}
                QPushButton:hover {{
                    background: {SIDEBAR_NAV_HOVER};
                    color: {TEXT_PRIMARY};
                }}
            """)

# ─────────────────────────────────────────────────────────────
# HOME PAGE
# ─────────────────────────────────────────────────────────────
class HomePage(QWidget):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.cards = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0,0,0,0); lay.setSpacing(0)

        hdr = GradientHeader("Carbon Emission Data Management System")
        hdr.setFixedHeight(80)
        lay.addWidget(hdr)

        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background: {BG_COLOR};")
        lay.addWidget(scroll, stretch=1)
        self._home_sc = QWidget(); sc = self._home_sc; scroll.setWidget(sc)
        sc.setStyleSheet(f"background: {BG_COLOR};")
        inner_lay = QVBoxLayout(sc); inner_lay.setContentsMargins(32,28,32,28); inner_lay.setSpacing(24)

        # Welcome row
        welcome_frame = QFrame()
        welcome_frame.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 {PRIMARY_LIGHT}, stop:1 #EFF6FF);
                border-radius: 12px;
                border: 1.5px solid #BFDBFE;
            }}
        """)
        wf_lay = QHBoxLayout(welcome_frame); wf_lay.setContentsMargins(24,18,24,18)
        welcome_col = QVBoxLayout(); welcome_col.setSpacing(3)
        self.user_label = QLabel("Welcome!")
        self.user_label.setFont(QFont(FONT_FAMILY, 16, QFont.Weight.Bold))
        self.user_label.setStyleSheet(f"color:{PRIMARY_DARK}; background:transparent; border:none;")
        sub_lbl = QLabel("Select a module below to get started")
        sub_lbl.setStyleSheet(f"color:{TEXT_MUTED}; font-size:12px; background:transparent; border:none;")
        welcome_col.addWidget(self.user_label); welcome_col.addWidget(sub_lbl)
        wf_lay.addLayout(welcome_col); wf_lay.addStretch()
        badge = QLabel("🌿 Carbon Tracking")
        badge.setStyleSheet(f"""
            color: {PRIMARY}; background: white;
            border: 1.5px solid {PRIMARY_LIGHT};
            border-radius: 20px; padding: 6px 14px;
            font-size: 11px; font-weight: 700;
        """)
        wf_lay.addWidget(badge)
        inner_lay.addWidget(welcome_frame)

        def add_card(row_layout, icon, name, desc, target, color):
            btn = QFrame()
            btn.setStyleSheet(f"""
                QFrame {{
                    background: white;
                    border-radius: 14px;
                    border: 1.5px solid {BORDER_COLOR};
                }}
                QFrame:hover {{
                    border: 2px solid {color};
                    background: white;
                }}
            """)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            bl = QVBoxLayout(btn)
            bl.setContentsMargins(20, 18, 20, 18); bl.setSpacing(6)

            # Colored top accent bar
            accent = QFrame(); accent.setFixedHeight(4)
            accent.setStyleSheet(f"""
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 {color}, stop:1 {color}AA);
                border-radius: 2px; border: none;
            """)
            bl.addWidget(accent)
            bl.addSpacing(4)

            icon_lbl = QLabel(icon)
            icon_lbl.setFont(QFont(FONT_FAMILY, 26))
            icon_lbl.setStyleSheet("border:none; background:transparent;")

            name_lbl = QLabel(name)
            name_lbl.setFont(QFont(FONT_FAMILY, 12, QFont.Weight.Bold))
            name_lbl.setStyleSheet(f"color:{TEXT_PRIMARY}; border:none; background:transparent;")

            desc_lbl = QLabel(desc)
            desc_lbl.setFont(QFont(FONT_FAMILY, 10))
            desc_lbl.setStyleSheet(f"color:{TEXT_MUTED}; border:none; background:transparent;")
            desc_lbl.setWordWrap(True)

            bl.addWidget(icon_lbl); bl.addWidget(name_lbl); bl.addWidget(desc_lbl)
            btn.setFixedSize(210, 140)
            btn.mousePressEvent = lambda e, t=target: controller.show_frame(t)
            row_layout.addWidget(btn)
            self.cards[target] = btn

        # Section: Dashboard
        sec1 = QLabel("📊  Dashboard")
        sec1.setFont(QFont(FONT_FAMILY, 11, QFont.Weight.Bold))
        sec1.setStyleSheet(f"color:{TEXT_SECONDARY}; letter-spacing:0.3px; border:none;")
        inner_lay.addWidget(sec1)

        dash_w = QWidget(); dash_w.setStyleSheet("background:transparent;")
        dash_row = QHBoxLayout(dash_w); dash_row.setContentsMargins(0,0,0,0); dash_row.setSpacing(16)
        dash_cards = [
            ("⚡", "Energy Consumption", "Fuel, refrigerant & electricity", "EnergyPage",          PRIMARY),
            ("❄️", "Refrigerant",        "R-410 A, R-22 & R-32 emissions", "RefrigerantPage",     "#8B5CF6"),
            ("💧", "Water & Wastewater",  "Abstraction, consumption & WW",  "WaterWastewaterPage",  ACCENT),
            ("🗑", "Waste", "Non-hazardous & hazardous waste", "WastePage", WARNING),
            ("📈", "GHG Emissions",       "Charts, KPIs & insights",         "AnalysisPage",         SUCCESS),
        ]
        for i, e, d, t, c in dash_cards: add_card(dash_row, i, e, d, t, c)
        dash_row.addStretch()
        inner_lay.addWidget(dash_w)

        # Divider
        div = QFrame(); div.setFrameShape(QFrame.Shape.HLine)
        div.setStyleSheet(f"background:{BORDER_COLOR}; border:none; max-height:1px;")
        inner_lay.addWidget(div)

        # Section: Administration
        self.adm_lbl = QLabel("⚙️  Administration")
        self.adm_lbl.setFont(QFont(FONT_FAMILY, 11, QFont.Weight.Bold))
        self.adm_lbl.setStyleSheet(f"color:{TEXT_SECONDARY}; letter-spacing:0.3px; border:none;")
        inner_lay.addWidget(self.adm_lbl)

        self.adm_w = QWidget(); self.adm_w.setStyleSheet("background:transparent;")
        adm_row = QHBoxLayout(self.adm_w); adm_row.setContentsMargins(0,0,0,0)
        add_card(adm_row, "🔐", "Admin Panel", "Users, DB & master data", "AdminPage", DANGER)
        adm_row.addStretch()
        inner_lay.addWidget(self.adm_w)
        inner_lay.addStretch()

    def about_to_show(self):
        role = getattr(self.controller, 'user_role', 'Employee')
        self.user_label.setText(f"Welcome, {getattr(self.controller,'current_user','—')} ({role})")
        for target, card in self.cards.items():
            if role == "Admin": card.setVisible(True)
            elif role == "Manager" and target != "AdminPage": card.setVisible(True)
            elif role == "Employee" and target in ("EnergyPage", "RefrigerantPage", "WaterWastewaterPage", "WastePage"): card.setVisible(True)
            else: card.setVisible(False)
        self.adm_lbl.setVisible(role == "Admin")
        self.adm_w.setVisible(role == "Admin")

# ─────────────────────────────────────────────────────────────
# ADMIN PAGE
# ─────────────────────────────────────────────────────────────
class AdminPage(QWidget):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0,0,0,0); lay.setSpacing(0)

        hdr = GradientHeader("Admin Panel", "System configuration & user management")
        hdr.setFixedHeight(80)
        lay.addWidget(hdr)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, stretch=1)

        self._build_company_tab()
        self._build_users_tab()
        self._build_db_tab()
        self._build_master_tab()
        self._build_country_tab()
        self._build_business_travel_tab()
        self._build_vehicle_tab()

        blay = QHBoxLayout()
        blay.setContentsMargins(20,10,20,10)
        save_btn = QPushButton("💾  Save Settings")
        save_btn.setFixedHeight(36)
        save_btn.clicked.connect(self.save_settings)
        home_btn = QPushButton("← Back to Home")
        home_btn.setFixedHeight(36)
        home_btn.setObjectName("NeutralBtn")
        home_btn.clicked.connect(lambda: controller.show_frame("HomePage"))
        blay.addWidget(home_btn); blay.addWidget(save_btn); blay.addStretch()
        lay.addLayout(blay)

    def _build_company_tab(self):
        w = QWidget(); self.tabs.addTab(w, "Company Setup")
        lay = QVBoxLayout(w)
        self.comp_card = create_card(lay)
        g = QGridLayout(self.comp_card); g.setContentsMargins(20,20,20,20); g.setSpacing(12)
        g.addWidget(make_label_header("Company Name"), 0, 0)
        self.company_name_inp = QLineEdit(system_config["company_name"])
        g.addWidget(self.company_name_inp, 0, 1)
        g.addWidget(make_label_header("Document Storage Path"), 1, 0)
        self.doc_base_inp = QLineEdit(system_config["document_base"])
        g.addWidget(self.doc_base_inp, 1, 1)
        g.setColumnStretch(1,1)
        lay.addStretch()

    def _build_users_tab(self):
        w = QWidget(); self.tabs.addTab(w, "Roles & Users")
        lay = QVBoxLayout(w); lay.setContentsMargins(12, 12, 12, 12); lay.setSpacing(10)
        self.u_add_card = create_card(lay)
        add_lay = QGridLayout(self.u_add_card); add_lay.setContentsMargins(16,16,16,16); add_lay.setSpacing(10)
        add_lay.addWidget(make_section_label("Add New User"), 0, 0, 1, 8)
        fields = [("Role","role",None),("Email","email",None),("Password","password","*"),("Company Unit","unit",None)]
        self.user_inputs = {}
        col = 0
        for lbl, key, echo in fields:
            add_lay.addWidget(QLabel(lbl+":"), 1, col)
            w2 = QComboBox() if key=="role" else QLineEdit()
            if key == "role": w2.addItems(["Admin","Manager","Employee"])
            elif echo: w2.setEchoMode(QLineEdit.EchoMode.Password)
            add_lay.addWidget(w2, 1, col+1); self.user_inputs[key] = w2; col += 2
        add_btn = QPushButton("Add User"); add_btn.clicked.connect(self.add_user)
        add_lay.addWidget(add_btn, 1, col)
        lay.addWidget(self.u_add_card)

        self.u_tbl_card = create_card(lay); tbl_lay = QVBoxLayout(self.u_tbl_card)
        tbl_lay.addWidget(make_section_label("Current Users"))
        self.users_tbl = QTableWidget(0, 4)
        self.users_tbl.setHorizontalHeaderLabels(["Role","Email","Password","Company Unit"])
        self.users_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.users_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl_lay.addWidget(self.users_tbl)
        btn_lay = QHBoxLayout()
        for lbl, fn in [("Edit Selected","edit_user"),("Delete Selected","delete_user"),("Refresh","refresh_users")]:
            b = QPushButton(lbl)
            if "Delete" in lbl: b.setObjectName("DangerBtn")
            b.clicked.connect(getattr(self, fn)); btn_lay.addWidget(b)
        btn_lay.addStretch(); tbl_lay.addLayout(btn_lay)

    def add_user(self):
        role = self.user_inputs["role"].currentText()
        email = self.user_inputs["email"].text().strip()
        pwd = self.user_inputs["password"].text().strip()
        unit = self.user_inputs["unit"].text().strip()
        if not email or not pwd or not unit:
            QMessageBox.warning(self, "Error", "All fields required."); return
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.execute("SELECT Username FROM Users WHERE Username=?", (email,))
            if cur.fetchone(): QMessageBox.warning(self,"Error","User already exists."); return
            cur.execute("INSERT INTO Users (Role,Username,Password,company_unit) VALUES (?,?,?,?)",(role,email,pwd,unit))
            conn.commit(); conn.close()
            QMessageBox.information(self,"Success","User added.")
            self.refresh_users()
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def refresh_users(self):
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute("SELECT Role,Username,Password,company_unit FROM Users ORDER BY Role,Username")
            rows = cur.fetchall(); conn.close()
            self.users_tbl.setRowCount(0)
            for ri, r in enumerate(rows):
                self.users_tbl.insertRow(ri)
                for ci, v in enumerate(r):
                    self.users_tbl.setItem(ri, ci, QTableWidgetItem(str(v) if v else ""))
        except: pass

    def edit_user(self):
        r = self.users_tbl.currentRow()
        if r < 0: return
        old_email = self.users_tbl.item(r, 1).text()
        dlg = QDialog(self); dlg.setWindowTitle("Edit User")
        g = QGridLayout(dlg); inputs = {}
        fields = [("Role","role",True),("Email","email",False),("Password","password",False),("Company Unit","unit",False)]
        for i, (lbl, key, is_combo) in enumerate(fields):
            g.addWidget(QLabel(lbl+":"), i, 0)
            if is_combo:
                w = QComboBox(); w.addItems(["Admin","Manager","Employee"])
                w.setCurrentText(self.users_tbl.item(r, 0).text())
            else:
                w = QLineEdit(self.users_tbl.item(r, i).text() if key!="password" else "")
            g.addWidget(w, i, 1); inputs[key] = w
        save_btn = QPushButton("Save"); g.addWidget(save_btn, len(fields), 0, 1, 2)
        def do_save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("UPDATE Users SET Role=?,Username=?,Password=?,company_unit=? WHERE Username=?",
                            (inputs["role"].currentText(), inputs["email"].text().strip(),
                             inputs["password"].text().strip(), inputs["unit"].text().strip(), old_email))
                conn.commit(); conn.close(); dlg.accept(); self.refresh_users()
            except Exception as e: QMessageBox.critical(dlg,"Error",str(e))
        save_btn.clicked.connect(do_save); dlg.exec()

    def delete_user(self):
        r = self.users_tbl.currentRow()
        if r < 0: return
        email = self.users_tbl.item(r, 1).text()
        if QMessageBox.question(self,"Confirm",f"Delete user {email}?") == QMessageBox.StandardButton.Yes:
            try:
                conn = get_db_connection(); conn.cursor().execute("DELETE FROM Users WHERE Username=?",(email,))
                conn.commit(); conn.close(); self.refresh_users()
            except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def _build_db_tab(self):
        w = QWidget(); self.tabs.addTab(w, "Database Connection")

        main_lay = QVBoxLayout(w)
        main_lay.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea {{ border: none; background: {BG_COLOR}; }}")
        main_lay.addWidget(scroll)

        scroll_content = QWidget()
        scroll_content.setStyleSheet(f"background: {BG_COLOR};")
        scroll_lay = QVBoxLayout(scroll_content)
        scroll_lay.setContentsMargins(28, 28, 28, 32)
        scroll_lay.setSpacing(22)
        scroll.setWidget(scroll_content)

        # ── SECTION LABEL: top ───────────────────────────────────────────────
        top_section_lbl = QLabel("CONNECTION SETTINGS & LIVE STATUS")
        top_section_lbl.setFont(QFont(FONT_FAMILY, 8, QFont.Weight.Bold))
        top_section_lbl.setStyleSheet(f"color: {TEXT_MUTED}; letter-spacing: 1.2px;")
        scroll_lay.addWidget(top_section_lbl)

        # ── TOP ROW: Settings + Stats ─────────────────────────────────────────
        top_row = QHBoxLayout()
        top_row.setSpacing(20)

        # ── Connection Settings Card ──────────────────────────────────────────
        self.db_card = QFrame()
        self.db_card.setObjectName("dbConnCard")
        self.db_card.setStyleSheet(f"""
            QFrame#dbConnCard {{
                background: {CARD_COLOR};
                border-radius: {CARD_RADIUS};
                border: 1px solid {BORDER_COLOR};
            }}
        """)
        top_row.addWidget(self.db_card, stretch=1)

        conn_outer = QVBoxLayout(self.db_card)
        conn_outer.setContentsMargins(0, 0, 0, 0)
        conn_outer.setSpacing(0)

        # Card header band
        conn_hdr_band = QFrame()
        conn_hdr_band.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 {PRIMARY}, stop:1 {PRIMARY_DARK});
                border-radius: 14px 14px 0 0;
                border: none;
            }}
        """)
        conn_hdr_band.setFixedHeight(52)
        hdr_band_lay = QHBoxLayout(conn_hdr_band)
        hdr_band_lay.setContentsMargins(20, 0, 20, 0)
        hdr_band_lay.setSpacing(10)
        conn_icon_lbl = QLabel("🔗")
        conn_icon_lbl.setStyleSheet("font-size: 18px; background: transparent; border: none;")
        conn_title_lbl = QLabel("MSSQL Connection Settings")
        conn_title_lbl.setFont(QFont(FONT_FAMILY, 11, QFont.Weight.Bold))
        conn_title_lbl.setStyleSheet("color: white; background: transparent; border: none;")
        conn_sub_lbl = QLabel("RMXCarbonDB · SQL Server Auth")
        conn_sub_lbl.setFont(QFont(FONT_FAMILY, 9))
        conn_sub_lbl.setStyleSheet("color: rgba(255,255,255,0.72); background: transparent; border: none;")
        hdr_band_lay.addWidget(conn_icon_lbl)
        hdr_band_lay.addWidget(conn_title_lbl)
        hdr_band_lay.addSpacing(6)
        hdr_band_lay.addWidget(conn_sub_lbl)
        hdr_band_lay.addStretch()
        conn_outer.addWidget(conn_hdr_band)

        conn_body = QWidget()
        conn_body.setStyleSheet("background: transparent;")
        conn_body_lay = QVBoxLayout(conn_body)
        conn_body_lay.setContentsMargins(22, 18, 22, 20)
        conn_body_lay.setSpacing(12)

        _input_style = f"""
            QLineEdit {{
                border: 1.5px solid {BORDER_COLOR};
                border-radius: 8px;
                padding: 5px 12px;
                background: #F8FAFC;
                color: {TEXT_PRIMARY};
                font-size: 13px;
            }}
            QLineEdit:focus {{
                border-color: {PRIMARY};
                background: #FFFFFF;
            }}
        """
        self.db_inputs = {}
        fields = [
            ("Server",   "server",   False, "e.g. RMXSERVER\\SQLEXPRESS"),
            ("Database", "database", False, "e.g. RMXCarbonDB"),
            ("Username", "user",     False, "SQL login username"),
            ("Password", "password", True,  "SQL login password"),
        ]
        g = QGridLayout()
        g.setSpacing(10)
        g.setColumnMinimumWidth(0, 88)
        g.setColumnStretch(1, 1)
        for i, (lbl_txt, key, is_pass, ph) in enumerate(fields):
            lbl_w = QLabel(lbl_txt + ":")
            lbl_w.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
            lbl_w.setStyleSheet(f"color: {TEXT_SECONDARY};")
            g.addWidget(lbl_w, i, 0)
            inp = QLineEdit(system_config["database"]["mssql"].get(key, ""))
            inp.setMinimumHeight(40)
            inp.setPlaceholderText(ph)
            inp.setStyleSheet(_input_style)
            if is_pass:
                inp.setEchoMode(QLineEdit.EchoMode.Password)
            g.addWidget(inp, i, 1)
            self.db_inputs[key] = inp
        conn_body_lay.addLayout(g)

        test_btn = QPushButton("  🔌   Test Database Connection")
        test_btn.setObjectName("AccentBtn")
        test_btn.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
        test_btn.setMinimumHeight(44)
        test_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        test_btn.clicked.connect(self.test_db)
        conn_body_lay.addWidget(test_btn)

        conn_outer.addWidget(conn_body)

        # ── DB Health & Metrics Card ──────────────────────────────────────────
        self.db_stats_card = QFrame()
        self.db_stats_card.setObjectName("dbStatsCard")
        self.db_stats_card.setStyleSheet(f"""
            QFrame#dbStatsCard {{
                background: {CARD_COLOR};
                border-radius: {CARD_RADIUS};
                border: 1px solid {BORDER_COLOR};
            }}
        """)
        top_row.addWidget(self.db_stats_card, stretch=1)

        stats_outer = QVBoxLayout(self.db_stats_card)
        stats_outer.setContentsMargins(0, 0, 0, 0)
        stats_outer.setSpacing(0)

        stats_hdr_band = QFrame()
        stats_hdr_band.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 {SECONDARY}, stop:1 #047857);
                border-radius: 14px 14px 0 0;
                border: none;
            }}
        """)
        stats_hdr_band.setFixedHeight(52)
        shdr_lay = QHBoxLayout(stats_hdr_band)
        shdr_lay.setContentsMargins(20, 0, 20, 0)
        shdr_lay.setSpacing(10)
        stats_icon_lbl = QLabel("📊")
        stats_icon_lbl.setStyleSheet("font-size: 18px; background: transparent; border: none;")
        stats_title_lbl = QLabel("Database Health & Metrics")
        stats_title_lbl.setFont(QFont(FONT_FAMILY, 11, QFont.Weight.Bold))
        stats_title_lbl.setStyleSheet("color: white; background: transparent; border: none;")
        stats_sub_lbl = QLabel("Live statistics from active connection")
        stats_sub_lbl.setFont(QFont(FONT_FAMILY, 9))
        stats_sub_lbl.setStyleSheet("color: rgba(255,255,255,0.72); background: transparent; border: none;")
        shdr_lay.addWidget(stats_icon_lbl)
        shdr_lay.addWidget(stats_title_lbl)
        shdr_lay.addSpacing(6)
        shdr_lay.addWidget(stats_sub_lbl)
        shdr_lay.addStretch()
        stats_outer.addWidget(stats_hdr_band)

        stats_body = QWidget()
        stats_body.setStyleSheet("background: transparent;")
        stats_body_lay = QVBoxLayout(stats_body)
        stats_body_lay.setContentsMargins(22, 16, 22, 20)
        stats_body_lay.setSpacing(14)

        # Status pill row
        status_row_w = QFrame()
        status_row_w.setStyleSheet(f"""
            QFrame {{
                background: #F0FDF4;
                border-radius: 8px;
                border: 1px solid #BBF7D0;
            }}
        """)
        status_row_w.setFixedHeight(40)
        status_row_lay = QHBoxLayout(status_row_w)
        status_row_lay.setContentsMargins(14, 0, 14, 0)
        status_row_lay.setSpacing(8)
        conn_status_lbl = QLabel("Connection Status:")
        conn_status_lbl.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
        conn_status_lbl.setStyleSheet("color: #14532D; background: transparent;")
        self.status_badge = QFrame()
        self.status_badge.setFixedSize(10, 10)
        self.status_badge.setStyleSheet("background: #DC2626; border-radius: 5px; border: none;")
        self.status_text = QLabel("CHECKING...")
        self.status_text.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
        self.status_text.setStyleSheet(f"color: {TEXT_MUTED}; background: transparent;")
        status_row_lay.addWidget(conn_status_lbl)
        status_row_lay.addWidget(self.status_badge)
        status_row_lay.addWidget(self.status_text)
        status_row_lay.addStretch()
        stats_body_lay.addWidget(status_row_w)

        # 2×2 metric tiles
        self.metrics_widgets = {}
        metrics_data = [
            ("🗄️", "Schema Tables",      "tables_lbl",  "N/A", PRIMARY,   PRIMARY_LIGHT),
            ("📋", "Emission Records",   "records_lbl", "N/A", ACCENT,    ACCENT_LIGHT),
            ("👤", "User Accounts",      "users_lbl",   "N/A", SECONDARY, "#DCFCE7"),
            ("🏭", "Units Registered",   "units_lbl",   "N/A", WARNING,   "#FEF3C7"),
        ]
        tiles_grid = QGridLayout()
        tiles_grid.setSpacing(10)
        for idx, (icon, label, key, default, fg, bg) in enumerate(metrics_data):
            tile = QFrame()
            tile.setStyleSheet(f"""
                QFrame {{
                    background: {bg};
                    border-radius: 10px;
                    border: 1px solid {fg}30;
                }}
            """)
            tile_lay = QVBoxLayout(tile)
            tile_lay.setContentsMargins(14, 10, 14, 10)
            tile_lay.setSpacing(2)
            tile_top = QLabel(f"{icon}  {label}")
            tile_top.setFont(QFont(FONT_FAMILY, 9))
            tile_top.setStyleSheet(f"color: {fg}; background: transparent; font-weight: 600;")
            tile_val = QLabel(default)
            tile_val.setFont(QFont(FONT_FAMILY, 13, QFont.Weight.Bold))
            tile_val.setStyleSheet(f"color: {TEXT_PRIMARY}; background: transparent;")
            tile_lay.addWidget(tile_top)
            tile_lay.addWidget(tile_val)
            self.metrics_widgets[key] = tile_val
            tiles_grid.addWidget(tile, idx // 2, idx % 2)
        stats_body_lay.addLayout(tiles_grid)

        refresh_btn = QPushButton("🔄   Refresh Stats")
        refresh_btn.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold))
        refresh_btn.setFixedHeight(36)
        refresh_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        refresh_btn.setStyleSheet(f"""
            QPushButton {{
                background: white;
                color: {PRIMARY};
                border: 1.5px solid {PRIMARY}50;
                border-radius: 8px;
                padding: 0 18px;
            }}
            QPushButton:hover {{ background: {PRIMARY_LIGHT}; border-color: {PRIMARY}; }}
        """)
        refresh_btn.clicked.connect(self.refresh_db_stats)
        stats_body_lay.addWidget(refresh_btn, alignment=Qt.AlignmentFlag.AlignLeft)

        stats_outer.addWidget(stats_body)
        scroll_lay.addLayout(top_row)

        # ── SECTION LABEL: mappings ───────────────────────────────────────────
        map_section_row = QHBoxLayout()
        map_section_row.setSpacing(0)
        map_col = QVBoxLayout()
        map_col.setSpacing(2)
        map_eyebrow = QLabel("APPLICATION  ↔  DATABASE")
        map_eyebrow.setFont(QFont(FONT_FAMILY, 8, QFont.Weight.Bold))
        map_eyebrow.setStyleSheet(f"color: {TEXT_MUTED}; letter-spacing: 1.2px;")
        map_title = QLabel("Page → Table Integration Directory")
        map_title.setFont(QFont(FONT_FAMILY, 14, QFont.Weight.Bold))
        map_title.setStyleSheet(f"color: {TEXT_PRIMARY};")
        map_sub = QLabel("Verified from source code — exactly which tables each page reads from or writes to, and how data flows.")
        map_sub.setFont(QFont(FONT_FAMILY, 10))
        map_sub.setStyleSheet(f"color: {TEXT_MUTED};")
        map_col.addWidget(map_eyebrow)
        map_col.addWidget(map_title)
        map_col.addWidget(map_sub)
        map_section_row.addLayout(map_col)
        map_section_row.addStretch()
        scroll_lay.addLayout(map_section_row)

        self.populate_db_mappings_cards(scroll_lay)

    def test_db(self):
        conn = get_db_connection()
        if conn:
            conn.close()
            QMessageBox.information(self,"Success","Database connected successfully!")
            self.refresh_db_stats()
        else:
            QMessageBox.critical(self,"Failed","Could not connect to database.")
            self.set_offline_status()

    def refresh_db_stats(self):
        try:
            conn = get_db_connection()
            if conn:
                cur = conn.cursor()
                cur.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_type='BASE TABLE'")
                table_count = cur.fetchone()[0]
                
                cur.execute("SELECT COUNT(*) FROM EmissionRecords_scope_1_2")
                records_count = cur.fetchone()[0]

                cur.execute("SELECT COUNT(*) FROM Users")
                users_count = cur.fetchone()[0]
                
                cur.close()
                conn.close()

                self.status_badge.setStyleSheet("background-color: #059669; border-radius: 6px; border: 1px solid #047857;")
                self.status_text.setText("ONLINE")
                self.status_text.setStyleSheet("color: #059669; font-weight: bold; font-size: 13px;")
                
                self.metrics_widgets["tables_lbl"].setText(f"{table_count} tables initialized")
                self.metrics_widgets["records_lbl"].setText(f"{records_count} emission entries")
                self.metrics_widgets["users_lbl"].setText(f"{users_count} accounts active")
                self.metrics_widgets["units_lbl"].setText(f"{len(system_config['units'])} units registered")
            else:
                self.set_offline_status()
        except Exception as e:
            logging.warning(f"Failed to fetch DB stats: {e}")
            self.set_offline_status()

    def set_offline_status(self):
        self.status_badge.setStyleSheet("background-color: #DC2626; border-radius: 6px; border: 1px solid #B91C1C;")
        self.status_text.setText("OFFLINE / DISCONNECTED")
        self.status_text.setStyleSheet("color: #DC2626; font-weight: bold; font-size: 13px;")
        
        self.metrics_widgets["tables_lbl"].setText("N/A")
        self.metrics_widgets["records_lbl"].setText("N/A")
        self.metrics_widgets["users_lbl"].setText("N/A")
        self.metrics_widgets["units_lbl"].setText(f"{len(system_config['units'])} units (local config)")

    def populate_db_mappings_cards(self, parent_layout):

        # ── op-badge colour map ───────────────────────────────────────────────
        OP_CFG = {
            "READ":    ("#DBEAFE", "#1D4ED8", "READ"),
            "WRITE":   ("#DCFCE7", "#15803D", "WRITE"),
            "UPDATE":  ("#FEF9C3", "#92400E", "UPDATE"),
            "DELETE":  ("#FEE2E2", "#B91C1C", "DELETE"),
            "CROSS-DB":("#F3E8FF", "#7C3AED", "CROSS-DB"),
        }

        def _op_badge(op):
            bg, fg, label = OP_CFG.get(op, ("#F1F5F9", "#475569", op))
            b = QLabel(f" {label} ")
            b.setFont(QFont(FONT_FAMILY, 8, QFont.Weight.Bold))
            b.setFixedHeight(20)
            b.setStyleSheet(f"""
                QLabel {{
                    background: {bg};
                    color: {fg};
                    border-radius: 4px;
                    padding: 0 5px;
                }}
            """)
            return b

        def _table_chip(name, op):
            bg, fg, _ = OP_CFG.get(op, ("#F1F5F9", "#475569", op))
            is_view = name.startswith("vw_") or "(view)" in name.lower()
            prefix = "⊞ " if is_view else "⊟ "
            lbl = QLabel(f"{prefix}{name}")
            lbl.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold))
            lbl.setStyleSheet(f"""
                QLabel {{
                    background: {bg};
                    color: {fg};
                    border: 1px solid {fg}50;
                    border-radius: 5px;
                    padding: 3px 9px;
                }}
            """)
            return lbl

        # ── header table-name chip (small, monospace style) ──────────────────
        def _hdr_chip(name):
            lbl = QLabel(name)
            lbl.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
            lbl.setStyleSheet(f"""
                QLabel {{
                    background: {PRIMARY_LIGHT};
                    color: {PRIMARY_DARK};
                    border: 1px solid {PRIMARY}50;
                    border-radius: 4px;
                    padding: 1px 7px;
                }}
            """)
            return lbl

        # ── scope badge ───────────────────────────────────────────────────────
        _SCOPE_CLR = {
            "Scope 1":     ("#FEE2E2", "#B91C1C"),
            "Scope 2":     ("#FEF9C3", "#92400E"),
            "Scope 3":     ("#F3E8FF", "#7C3AED"),
            "Scope 1 & 2": ("#FFEDD5", "#C2410C"),
            "All Scopes":  ("#DCFCE7", "#15803D"),
        }
        def _scope_badge(scope_txt):
            bg, fg = _SCOPE_CLR.get(scope_txt, ("#F1F5F9", "#475569"))
            b = QLabel(f"  {scope_txt}  ")
            b.setFont(QFont(FONT_FAMILY, 8, QFont.Weight.Bold))
            b.setFixedHeight(20)
            b.setStyleSheet(f"""
                QLabel {{
                    background: {bg};
                    color: {fg};
                    border-radius: 4px;
                    padding: 0 4px;
                }}
            """)
            return b

        # ── card accent colours (one per page, cycling) ───────────────────────
        _ACCENTS = [PRIMARY, ACCENT, SECONDARY, WARNING, "#7C3AED", "#C2410C",
                    "#0284C7", "#047857", "#B45309", "#6D28D9", "#DB2777"]

        # ── VERIFIED MAPPINGS FROM SOURCE CODE ───────────────────────────────
        mappings = [
            {
                "page":    "Login",
                "class":   "LoginPage",
                "icon":    "🔑",
                "scope":   None,
                "data_in": "Username & password typed by the user at the login screen.",
                "tables":  [
                    ("Users", "READ",
                     "SELECT Role, Username, company_unit WHERE Username=? AND Password=? — authentication & session setup"),
                ],
                "notes": [
                    "Fetches Role (Admin / Manager / Employee) and company_unit from the same row to establish session scope.",
                    "No writes happen at login — account creation & edits are done exclusively in the Admin Panel.",
                ],
            },
            {
                "page":    "Energy Consumption",
                "class":   "EnergyPage",
                "icon":    "⚡",
                "scope":   "Scope 1 & 2",
                "data_in": "Manual entry per company unit — grid electricity (kWh), solar (kWh), PNG gas (SCM), diesel (Litres), vehicle fuel. Conversion factors are hard-coded per energy type in the app config, not pulled from the DB.",
                "tables":  [
                    ("vehicle_master",  "READ",
                     "SELECT vehicle_name WHERE company_unit=? — populates vehicle dropdown on form"),
                    ("energy_records",  "WRITE",
                     "INSERT email, entry_date, month, year, company_unit, category, energy_type, energy_subtype, vehicle_name, unit, value, conversion_factor, value_gj, remarks, document"),
                    ("energy_records",  "READ",
                     "SELECT all columns with optional unit / date filters — Data View tab & Analysis charts"),
                    ("energy_records",  "UPDATE",
                     "UPDATE category, energy_type, energy_subtype, vehicle_name, value, remarks WHERE id=?"),
                    ("energy_records",  "DELETE",
                     "DELETE WHERE id=?"),
                ],
                "notes": [
                    "Conversion factors (0.0036 GJ/kWh, 0.038 GJ/SCM, etc.) are built into the app config — emission_master_data is NOT queried.",
                    "Excel bulk-import also writes to energy_records via executemany INSERT.",
                    "Nothing is written to EmissionRecords_scope_1_2 from this page — the GHG view aggregates server-side.",
                ],
            },
            {
                "page":    "Waste Management",
                "class":   "WastePage",
                "icon":    "🗑️",
                "scope":   "Scope 3",
                "data_in": "Manual entry — waste category (Non-Hazardous / Hazardous), waste type (Fabric, Paper, ETP Sludge, etc.), quantity in kg, optional remarks and PDF attachment.",
                "tables":  [
                    ("waste_records", "WRITE",
                     "INSERT email, entry_date, month, year, company_unit, category, type, unit, quantity, remarks, document, created_at"),
                    ("waste_records", "READ",
                     "SELECT all columns with optional unit / month / year filters — Data View tab"),
                    ("waste_records", "DELETE",
                     "DELETE WHERE id=?"),
                ],
                "notes": [
                    "Waste types and categories are hard-coded in WastePage.WASTE_DATA — emission_master_data is NOT queried.",
                    "Raw quantities only are stored; no emission factors are applied at entry time.",
                    "Nothing is written to EmissionRecords_scope_1_2 from this page.",
                ],
            },
            {
                "page":    "Water & Wastewater",
                "class":   "WaterWastewaterPage",
                "icon":    "💧",
                "scope":   "Scope 3",
                "data_in": "Manual entry — abstraction, consumption and wastewater discharge volumes in m³, grouped by category and type (municipal supply, borewell, STP, ETP, etc.).",
                "tables":  [
                    ("water_wastewater_records", "WRITE",
                     "INSERT email, entry_date, month, year, company_unit, category, name, type, sub_type, unit, value, remarks, document, created_at"),
                    ("water_wastewater_records", "READ",
                     "SELECT all columns with filters — Data View tab"),
                    ("water_wastewater_records", "UPDATE",
                     "UPDATE multiple columns WHERE id=?"),
                    ("water_wastewater_records", "DELETE",
                     "DELETE WHERE id=?"),
                    ("WaterWasteRecords",        "WRITE",
                     "INSERT same columns — used only by the Excel bulk-import path"),
                ],
                "notes": [
                    "water_wastewater_records is the primary table for manual entry and view / edit.",
                    "WaterWasteRecords is a separate table written to only during Excel file import.",
                    "No emission factors applied; nothing written to EmissionRecords_scope_1_2.",
                ],
            },
            {
                "page":    "Refrigerant Leakage",
                "class":   "RefrigerantPage",
                "icon":    "❄️",
                "scope":   "Scope 1",
                "data_in": "Manual entry — refrigerant type (R-22, R-32, R-410A, etc.), location/item, quantity refilled in kg, remarks and document attachment.",
                "tables":  [
                    ("refrigerant_records", "WRITE",
                     "INSERT email, entry_date, month, year, company_unit, item, refrigerant_type, quantity, unit, remarks, document, created_at"),
                    ("refrigerant_records", "READ",
                     "SELECT all columns with filters — Data View tab"),
                    ("refrigerant_records", "UPDATE",
                     "UPDATE refrigerant_type, item, quantity, remarks WHERE id=?"),
                    ("refrigerant_records", "DELETE",
                     "DELETE WHERE id=?"),
                ],
                "notes": [
                    "GWP coefficients (R-22: 1810, R-32: 675, R-410A: 2088 …) are hard-coded in app config — NO DB lookup.",
                    "CO₂e = quantity × GWP / 1000 is computed in-memory before display.",
                    "Excel bulk-import also writes to refrigerant_records via executemany INSERT.",
                    "Nothing is written to EmissionRecords_scope_1_2 from this page.",
                ],
            },
            {
                "page":    "Production Records",
                "class":   "ProductionPage",
                "icon":    "🏭",
                "scope":   None,
                "data_in": "Manual entry — company unit, shipment number, component code, quantity (pcs), net weight (kg), gross weight (kg), remarks and document attachment.",
                "tables":  [
                    ("production_records", "WRITE",
                     "INSERT email, entry_date, month, year, company_unit, comp_c, ship_no, qty, net_wt, gross_wt, remarks, document"),
                    ("production_records", "READ",
                     "SELECT all columns with unit / date / month / year filters — Data View & Analysis tabs"),
                    ("production_records", "UPDATE",
                     "UPDATE comp_c, ship_no, qty, net_wt, gross_wt, remarks WHERE id=?"),
                    ("production_records", "DELETE",
                     "DELETE WHERE id=?"),
                ],
                "notes": [
                    "Purely a production logistics ledger — no emission factors or carbon calculations.",
                    "Analysis tab reads production_records to compute intensity ratios (CO₂e per piece, CO₂e per kg).",
                    "Excel bulk-import also writes to production_records via executemany INSERT.",
                ],
            },
            {
                "page":    "Business Travel",
                "class":   "BusinessTravelPage",
                "icon":    "✈️",
                "scope":   "Scope 3",
                "data_in": "Manual entry per trip — flights (distance), hotel stays (country, nights), vehicle trips (type, fuel, distance), per company unit and month.",
                "tables":  [
                    ("country_emission_factors",       "READ",
                     "SELECT DISTINCT country — dropdown; SELECT emission_factor WHERE country=? — hotel CO₂e factor"),
                    ("Business_travel_emission_factors","READ",
                     "SELECT DISTINCT vehicle, type, fuel, factor — vehicle form population & CO₂e calculation"),
                    ("BusinessTravelRecords",           "WRITE",
                     "INSERT company_unit, month, year, flight_co2e, hotel_co2e, vehicle_co2e, trip detail JSON"),
                    ("BusinessTravelRecords",           "READ",
                     "SELECT all columns — Data View tab"),
                    ("BusinessTravelRecords",           "UPDATE",
                     "UPDATE company_unit, month, year, flight/hotel/vehicle co2e WHERE id=?"),
                    ("BusinessTravelRecords",           "DELETE",
                     "DELETE WHERE id=?"),
                ],
                "notes": [
                    "Hotel factor: looked up from country_emission_factors, matched by selected country.",
                    "Vehicle factor: looked up from Business_travel_emission_factors, matched by vehicle + type + fuel.",
                    "Flight CO₂e uses a hard-coded radiative forcing multiplier — no DB lookup for flights.",
                    "Aggregated totals stored in BusinessTravelRecords; nothing pushed to EmissionRecords_scope_1_2.",
                ],
            },
            {
                "page":    "Employee Commute",
                "class":   "EmployeeCommutePage",
                "icon":    "🚗",
                "scope":   "Scope 3",
                "data_in": "Auto-sourced from the COMBINE HR database — no manual entry. Employee master and monthly attendance are read from COMBINE.dbo and processed automatically on trigger.",
                "tables":  [
                    ("COMBINE.dbo.CATTENDANCE",    "CROSS-DB",
                     "SELECT DISTINCT MONTH, YEAR — determines which periods to process"),
                    ("COMBINE.dbo.CEMPLOYEEMASTER","CROSS-DB",
                     "SELECT EMPCODE, EMPNAME, ADDRESS, DISTANCE, VEHICLE, WORKUNIT, FUELTYPE — employee master"),
                    ("COMBINE.dbo.CATTENDANCE",    "CROSS-DB",
                     "SELECT EMPCODE, PRESENTDAYS WHERE MONTH=? AND YEAR=? — per-period attendance"),
                    ("emission_master_data",        "READ",
                     "OUTER APPLY SELECT TOP 1 Factor WHERE Emission_Category='Scope3', Emission_Name='Employee Commute', matched by VEHICLE & FUELTYPE"),
                    ("employees_commute_emission",  "DELETE",
                     "DELETE WHERE MONTH=? AND YEAR=? — clears stale data before reprocessing"),
                    ("employees_commute_emission",  "WRITE",
                     "INSERT EMPCODE, EMPNAME, ADDRESS, DISTANCE, VEHICLE, WORKUNIT, FUELTYPE, MONTH, YEAR, PRESENTDAYS, FACTOR, TOTAL_EMISSION, Emission_Name"),
                    ("employees_commute_emission",  "READ",
                     "SELECT all columns — Data View display"),
                ],
                "notes": [
                    "Reads employee master & attendance from COMBINE.dbo — a separate HR SQL Server database (cross-DB query).",
                    "Emission factors fetched from emission_master_data via OUTER APPLY, matched by vehicle type & fuel type.",
                    "Formula: TOTAL_EMISSION = PRESENTDAYS × 2 × DISTANCE × FACTOR (daily round-trip).",
                    "Processing clears then rewrites employees_commute_emission for every month/year period found.",
                ],
            },
            {
                "page":    "Purchased Goods & Services",
                "class":   "PurchaseGoodsPage",
                "icon":    "🛒",
                "scope":   "Scope 3",
                "data_in": "Auto-sourced from ERP via SQL view dbo.Purchase_Good_and_Services — no manual entry. Triggered by a Process button in the app.",
                "tables":  [
                    ("dbo.Purchase_Good_and_Services (VIEW)", "READ",
                     "SELECT company_unit, Month, Year, ItemName, Standard Item Group, Material Category, Standard UOM, QTY — ERP-backed SQL view"),
                    ("emission_master_data",                  "READ",
                     "LEFT JOIN on Standard Item Group ↔ Sub_Emission_Name + Material Category ↔ Emission_Type + UOM ↔ Unit — fetches emission factor"),
                    ("purchase_good_and_service",             "DELETE",
                     "DELETE (full table clear before every reprocessing run)"),
                    ("purchase_good_and_service",             "WRITE",
                     "INSERT company_unit, Month, Year, ItemName, Emission_Name, Sub_Emission_Name, Emission_Type, Unit, QTY, Factor, total"),
                    ("purchase_good_and_service",             "READ",
                     "SELECT all columns — Data View display"),
                ],
                "notes": [
                    "Requires SQL view dbo.Purchase_Good_and_Services to exist — raises an error dialog if missing.",
                    "Joins ERP view against emission_master_data to map each item to an emission factor (3-column match).",
                    "Total = QTY × Factor calculated with Python Decimal for precision.",
                    "Full DELETE + re-INSERT on every run — not incremental.",
                ],
            },
            {
                "page":    "Admin Panel",
                "class":   "AdminPage",
                "icon":    "⚙️",
                "scope":   None,
                "data_in": "Administrator-only inputs: user forms, emission factor rows (manual or Excel import), country hotel factors, business travel vehicle factors, vehicle master list.",
                "tables":  [
                    ("Users",                            "READ",   "SELECT Role, Username, Password, company_unit ORDER BY Role, Username"),
                    ("Users",                            "WRITE",  "INSERT new user (Role, Username, Password, company_unit)"),
                    ("Users",                            "UPDATE", "UPDATE Role, Username, Password, company_unit WHERE Username=?"),
                    ("Users",                            "DELETE", "DELETE WHERE Username=?"),
                    ("emission_master_data",              "READ",   "SELECT Emission_Category, Emission_Name, Sub_Emission_Name, Emission_Type, Unit, Factor, Year"),
                    ("emission_master_data",              "WRITE",  "INSERT new factor row; also bulk INSERT via Excel import (executemany)"),
                    ("emission_master_data",              "DELETE", "DELETE WHERE Category + Name + Sub_Name + Type + Unit match"),
                    ("country_emission_factors",          "READ",   "SELECT country, emission_factor ORDER BY country"),
                    ("country_emission_factors",          "WRITE",  "INSERT country, emission_factor; also bulk INSERT via Excel import"),
                    ("country_emission_factors",          "DELETE", "DELETE WHERE country=?"),
                    ("Business_travel_emission_factors",  "READ",   "SELECT vehicle, type, fuel, factor ORDER BY vehicle, type"),
                    ("Business_travel_emission_factors",  "WRITE",  "INSERT vehicle, type, fuel, factor"),
                    ("Business_travel_emission_factors",  "DELETE", "DELETE WHERE vehicle=? AND type=? AND fuel=?"),
                    ("vehicle_master",                    "READ",   "SELECT vehicle_name, company_unit ORDER BY company_unit, vehicle_name"),
                    ("vehicle_master",                    "WRITE",  "INSERT vehicle_name, company_unit"),
                    ("vehicle_master",                    "UPDATE", "UPDATE vehicle_name, company_unit WHERE old values match"),
                    ("vehicle_master",                    "DELETE", "DELETE WHERE vehicle_name=? AND company_unit=?"),
                ],
                "notes": [
                    "Manages all reference/master data used by other pages — changes here immediately affect factor lookups app-wide.",
                    "vehicle_master drives the vehicle dropdown in EnergyPage.",
                    "Business_travel_emission_factors drives vehicle CO₂e in BusinessTravelPage.",
                    "Excel import for emission_master_data and country_emission_factors uses pandas + executemany.",
                ],
            },
            {
                "page":    "GHG Analysis & Charts",
                "class":   "AnalysisPage",
                "icon":    "📈",
                "scope":   "All Scopes",
                "data_in": "No data entry — read-only analytics dashboard. Reads from the SQL Server view vw_GHG_Emissions_Detail which aggregates across all underlying emission tables.",
                "tables":  [
                    ("vw_GHG_Emissions_Detail (VIEW)", "READ",
                     "SELECT * with dynamic WHERE clause built from filter dropdowns (unit, year, month, scope, category)"),
                    ("vw_GHG_Emissions_Detail (VIEW)", "READ",
                     "SELECT DISTINCT [column] — separate query per filter dropdown to populate options"),
                ],
                "notes": [
                    "vw_GHG_Emissions_Detail is a SQL Server database view — aggregates and joins underlying tables server-side.",
                    "Data loaded on background QThread (GHGDataWorker) to keep the UI responsive during large fetches.",
                    "Charts (trend, pie, bar) and KPI cards rendered in-memory with Matplotlib — nothing written back to DB.",
                ],
            },
        ]

        # ── Divider line helper ───────────────────────────────────────────────
        def _divider():
            f = QFrame()
            f.setFrameShape(QFrame.Shape.HLine)
            f.setStyleSheet(f"color: {BORDER_COLOR}; background: {BORDER_COLOR}; max-height: 1px; border: none;")
            return f

        # ── Render cards ──────────────────────────────────────────────────────
        for idx, m in enumerate(mappings):
            accent = _ACCENTS[idx % len(_ACCENTS)]

            card = QFrame()
            card.setObjectName(f"mapCard{idx}")
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            card.setStyleSheet(f"""
                QFrame#mapCard{idx} {{
                    background: {CARD_COLOR};
                    border-radius: {CARD_RADIUS};
                    border: 1px solid {BORDER_COLOR};
                    border-left: 4px solid {accent};
                }}
            """)
            outer = QVBoxLayout(card)
            outer.setContentsMargins(0, 0, 0, 0)
            outer.setSpacing(0)

            # ── Card header ───────────────────────────────────────────────────
            hdr_w = QWidget()
            hdr_w.setStyleSheet(f"""
                QWidget {{
                    background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                        stop:0 {accent}12, stop:1 transparent);
                    border-radius: 14px 14px 0 0;
                    border: none;
                }}
            """)
            hdr_lay = QVBoxLayout(hdr_w)
            hdr_lay.setContentsMargins(22, 14, 22, 14)
            hdr_lay.setSpacing(6)

            # Row 1: icon + page name + class badge + scope badge
            row1 = QHBoxLayout()
            row1.setSpacing(8)
            icon_lbl = QLabel(m["icon"])
            icon_lbl.setStyleSheet(f"font-size: 20px; background: transparent; border: none;")
            icon_lbl.setFixedWidth(30)
            page_lbl = QLabel(m["page"])
            page_lbl.setFont(QFont(FONT_FAMILY, 12, QFont.Weight.Bold))
            page_lbl.setStyleSheet(f"color: {accent}; background: transparent; border: none;")
            class_lbl = QLabel(m["class"])
            class_lbl.setFont(QFont("Consolas", 9))
            class_lbl.setFixedHeight(20)
            class_lbl.setStyleSheet(f"""
                QLabel {{
                    background: {accent}18;
                    color: {accent};
                    border: 1px solid {accent}40;
                    border-radius: 4px;
                    padding: 0 7px;
                }}
            """)
            row1.addWidget(icon_lbl)
            row1.addWidget(page_lbl)
            row1.addWidget(class_lbl)
            if m.get("scope"):
                row1.addWidget(_scope_badge(m["scope"]))
            row1.addStretch()
            hdr_lay.addLayout(row1)

            # Row 2: table/view name chips
            row2 = QHBoxLayout()
            row2.setSpacing(6)
            seen_chips = []
            for (tbl, op, _) in m["tables"]:
                # deduplicate chip names in header
                chip_name = tbl.split(" (")[0]   # strip "(VIEW)" suffix for header chip
                if chip_name not in seen_chips:
                    seen_chips.append(chip_name)
                    row2.addWidget(_hdr_chip(chip_name))
            row2.addStretch()
            hdr_lay.addLayout(row2)

            outer.addWidget(hdr_w)
            outer.addWidget(_divider())

            # ── Body ──────────────────────────────────────────────────────────
            body_w = QWidget()
            body_w.setStyleSheet("background: transparent;")
            body_lay = QVBoxLayout(body_w)
            body_lay.setContentsMargins(22, 14, 22, 16)
            body_lay.setSpacing(14)

            # Data source
            src_row = QHBoxLayout()
            src_row.setSpacing(10)
            src_ico = QLabel("📥")
            src_ico.setStyleSheet("font-size: 14px; background: transparent;")
            src_ico.setFixedWidth(20)
            src_col = QVBoxLayout()
            src_col.setSpacing(1)
            src_hdr_lbl = QLabel("Data Source / Input")
            src_hdr_lbl.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold))
            src_hdr_lbl.setStyleSheet(f"color: {TEXT_MUTED}; background: transparent; letter-spacing: 0.4px;")
            src_val_lbl = QLabel(m["data_in"])
            src_val_lbl.setFont(QFont(FONT_FAMILY, 10))
            src_val_lbl.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
            src_val_lbl.setWordWrap(True)
            src_col.addWidget(src_hdr_lbl)
            src_col.addWidget(src_val_lbl)
            src_row.addWidget(src_ico, 0, Qt.AlignmentFlag.AlignTop)
            src_row.addLayout(src_col)
            body_lay.addLayout(src_row)

            body_lay.addWidget(_divider())

            # DB operations section label
            ops_lbl = QLabel("🗄️  Database Tables & Operations")
            ops_lbl.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
            ops_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; background: transparent;")
            body_lay.addWidget(ops_lbl)

            # One row per table operation
            for (tbl_name, op, detail) in m["tables"]:
                op_row_w = QFrame()
                op_row_w.setStyleSheet(f"""
                    QFrame {{
                        background: #F8FAFC;
                        border-radius: 8px;
                        border: 1px solid {BORDER_COLOR};
                    }}
                """)
                op_row_lay = QVBoxLayout(op_row_w)
                op_row_lay.setContentsMargins(12, 8, 12, 8)
                op_row_lay.setSpacing(4)

                top_line = QHBoxLayout()
                top_line.setSpacing(8)
                top_line.addWidget(_table_chip(tbl_name, op))
                top_line.addWidget(_op_badge(op))
                top_line.addStretch()
                op_row_lay.addLayout(top_line)

                detail_lbl = QLabel(detail)
                detail_lbl.setFont(QFont(FONT_FAMILY, 9))
                detail_lbl.setStyleSheet(f"color: {TEXT_MUTED}; background: transparent; border: none;")
                detail_lbl.setWordWrap(True)
                op_row_lay.addWidget(detail_lbl)

                body_lay.addWidget(op_row_w)

            body_lay.addWidget(_divider())

            # Integration notes
            notes_lbl = QLabel("💡  Integration Notes")
            notes_lbl.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
            notes_lbl.setStyleSheet(f"color: {TEXT_PRIMARY}; background: transparent;")
            body_lay.addWidget(notes_lbl)

            for note in m["notes"]:
                note_row = QHBoxLayout()
                note_row.setSpacing(8)
                dot = QLabel("•")
                dot.setFont(QFont(FONT_FAMILY, 13, QFont.Weight.Bold))
                dot.setStyleSheet(f"color: {accent}; background: transparent;")
                dot.setFixedWidth(12)
                note_txt = QLabel(note)
                note_txt.setFont(QFont(FONT_FAMILY, 10))
                note_txt.setStyleSheet(f"color: {TEXT_SECONDARY}; background: transparent;")
                note_txt.setWordWrap(True)
                note_row.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)
                note_row.addWidget(note_txt)
                body_lay.addLayout(note_row)

            outer.addWidget(body_w)
            parent_layout.addWidget(card)

        parent_layout.addStretch()

    def _build_master_tab(self):
        w = QWidget(); self.tabs.addTab(w,"Emission Master Data")
        lay = QVBoxLayout(w)
        self.m_form_card = create_card(lay); form_lay = QGridLayout(self.m_form_card)
        form_lay.setContentsMargins(16,16,16,16); form_lay.setSpacing(10)
        form_lay.addWidget(make_section_label("Add Emission Factor"), 0, 0, 1, 7)
        self.mf = {}
        for i, f in enumerate(["Emission Category","Emission Name","Sub Emission Name","Emission Type","Unit","Factor","Year"]):
            form_lay.addWidget(QLabel(f+":"), 1, i)
            inp = NumericLineEdit() if f=="Factor" else QLineEdit()
            form_lay.addWidget(inp, 2, i); self.mf[f] = inp
        ab = QPushButton("Add Record"); ab.clicked.connect(self.add_master); form_lay.addWidget(ab, 3, 0)
        cb = QPushButton("Clear"); cb.setObjectName("NeutralBtn")
        cb.clicked.connect(lambda: [i.clear() for i in self.mf.values()]); form_lay.addWidget(cb, 3, 1)
        lay.addWidget(self.m_form_card)
        self.m_tbl_card = create_card(lay); tbl_lay = QVBoxLayout(self.m_tbl_card)
        self.master_tbl = QTableWidget(0, 7)
        self.master_tbl.setHorizontalHeaderLabels(["Category","Name","Sub Name","Type","Unit","Factor","Year"])
        self.master_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.master_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl_lay.addWidget(self.master_tbl)
        btn_bar = QHBoxLayout()
        for lbl, fn, oid in [("Refresh","refresh_master",None),("Delete Selected","delete_master","DangerBtn"),("Export Excel","export_master",None),("Import Excel","import_master",None)]:
            b = QPushButton(lbl)
            if oid: b.setObjectName(oid)
            b.clicked.connect(getattr(self,fn)); btn_bar.addWidget(b)
        btn_bar.addStretch(); tbl_lay.addLayout(btn_bar)

    def add_master(self):
        vals = {k: v.text().strip() for k,v in self.mf.items()}
        if not all(vals.values()): QMessageBox.warning(self,"Error","All fields required."); return
        try:
            conn = get_db_connection()
            conn.cursor().execute("INSERT INTO emission_master_data (Emission_Category,Emission_Name,Sub_Emission_Name,Emission_Type,Unit,Factor,Year) VALUES (?,?,?,?,?,?,?)",
                (vals["Emission Category"],vals["Emission Name"],vals["Sub Emission Name"],vals["Emission Type"],vals["Unit"],float(vals["Factor"]),vals["Year"]))
            conn.commit(); conn.close()
            QMessageBox.information(self,"Success","Record added.")
            for v in self.mf.values(): v.clear()
            self.refresh_master()
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def refresh_master(self):
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute("SELECT Emission_Category,Emission_Name,Sub_Emission_Name,Emission_Type,Unit,Factor,Year FROM emission_master_data ORDER BY Emission_Category,Emission_Name")
            rows = cur.fetchall(); conn.close()
            self.master_tbl.setRowCount(0)
            for ri, r in enumerate(rows):
                self.master_tbl.insertRow(ri)
                for ci, v in enumerate(r):
                    self.master_tbl.setItem(ri, ci, QTableWidgetItem(str(v) if v is not None else ""))
        except: pass

    def delete_master(self):
        r = self.master_tbl.currentRow()
        if r < 0: return
        if QMessageBox.question(self,"Confirm","Delete?") == QMessageBox.StandardButton.Yes:
            try:
                vals = [self.master_tbl.item(r,c).text() for c in range(5)]
                conn = get_db_connection()
                conn.cursor().execute("DELETE FROM emission_master_data WHERE Emission_Category=? AND Emission_Name=? AND Sub_Emission_Name=? AND Emission_Type=? AND Unit=?",tuple(vals))
                conn.commit(); conn.close(); self.refresh_master()
            except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def export_master(self):
        p, _ = QFileDialog.getSaveFileName(self,"Export","","Excel (*.xlsx)")
        if not p: return
        data = [[self.master_tbl.item(i,j).text() if self.master_tbl.item(i,j) else "" for j in range(7)] for i in range(self.master_tbl.rowCount())]
        pd.DataFrame(data,columns=["Category","Name","Sub Name","Type","Unit","Factor","Year"]).to_excel(p,index=False)
        QMessageBox.information(self,"Done","Exported.")

    def import_master(self):
        p, _ = QFileDialog.getOpenFileName(self,"Import Excel","","Excel (*.xlsx)")
        if not p: return
        try:
            df = pd.read_excel(p); conn = get_db_connection(); cur = conn.cursor()
            for _, r in df.iterrows():
                year_val = str(r['Year']) if 'Year' in df.columns and pd.notna(r['Year']) else ''
                cur.execute("INSERT INTO emission_master_data (Emission_Category,Emission_Name,Sub_Emission_Name,Emission_Type,Unit,Factor,Year) VALUES (?,?,?,?,?,?,?)",
                            (r['Category'],r['Name'],r['Sub Name'],r['Type'],r['Unit'],float(r['Factor']),year_val))
            conn.commit(); conn.close(); self.refresh_master()
            QMessageBox.information(self,"Success","Imported successfully.")
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def _build_country_tab(self):
        w = QWidget(); self.tabs.addTab(w,"Country Factors")
        lay = QVBoxLayout(w)
        self.c_form_card = create_card(lay); form_lay = QGridLayout(self.c_form_card)
        form_lay.setContentsMargins(16,16,16,16); form_lay.setSpacing(10)
        form_lay.addWidget(make_section_label("Add Country Factor"), 0, 0, 1, 2)
        self.cf = {}
        for i, f in enumerate(["Country","Emission Factor"]):
            form_lay.addWidget(QLabel(f+":"), 1, i)
            inp = NumericLineEdit() if f=="Emission Factor" else QLineEdit()
            form_lay.addWidget(inp, 2, i); self.cf[f] = inp
        ab = QPushButton("Add Record"); ab.clicked.connect(self.add_country); form_lay.addWidget(ab, 3, 0)
        cb = QPushButton("Clear"); cb.setObjectName("NeutralBtn"); cb.clicked.connect(lambda: [i.clear() for i in self.cf.values()]); form_lay.addWidget(cb, 3, 1)
        tbl_card = create_card(lay); tbl_lay = QVBoxLayout(tbl_card)
        self.country_tbl = QTableWidget(0, 2)
        self.country_tbl.setHorizontalHeaderLabels(["Country","Emission Factor"])
        self.country_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.country_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl_lay.addWidget(self.country_tbl)
        btn_bar = QHBoxLayout()
        for lbl, fn, oid in [("Refresh","refresh_country",None),("Delete Selected","delete_country","DangerBtn"),("Export","export_country",None),("Import","import_country",None)]:
            b = QPushButton(lbl)
            if oid: b.setObjectName(oid)
            b.clicked.connect(getattr(self,fn)); btn_bar.addWidget(b)
        btn_bar.addStretch(); tbl_lay.addLayout(btn_bar)

    def add_country(self):
        vals = {k: v.text().strip() for k,v in self.cf.items()}
        if not all(vals.values()): QMessageBox.warning(self,"Error","All fields required."); return
        try:
            conn = get_db_connection()
            conn.cursor().execute("INSERT INTO country_emission_factors (country,emission_factor) VALUES (?,?)",(vals["Country"],float(vals["Emission Factor"])))
            conn.commit(); conn.close()
            QMessageBox.information(self,"Success","Record added.")
            for v in self.cf.values(): v.clear()
            self.refresh_country()
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def refresh_country(self):
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute("SELECT country,emission_factor FROM country_emission_factors ORDER BY country")
            rows = cur.fetchall(); conn.close()
            self.country_tbl.setRowCount(0)
            for ri, r in enumerate(rows):
                self.country_tbl.insertRow(ri)
                for ci, v in enumerate(r): self.country_tbl.setItem(ri,ci,QTableWidgetItem(str(v) if v is not None else ""))
        except: pass

    def delete_country(self):
        r = self.country_tbl.currentRow()
        if r < 0: return
        if QMessageBox.question(self,"Confirm","Delete?") == QMessageBox.StandardButton.Yes:
            try:
                c = self.country_tbl.item(r,0).text()
                conn = get_db_connection()
                conn.cursor().execute("DELETE FROM country_emission_factors WHERE country=?",(c,))
                conn.commit(); conn.close(); self.refresh_country()
            except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def export_country(self):
        p, _ = QFileDialog.getSaveFileName(self,"Export","","Excel (*.xlsx)")
        if not p: return
        data = [[self.country_tbl.item(i,j).text() for j in range(2)] for i in range(self.country_tbl.rowCount())]
        pd.DataFrame(data,columns=["Country","Emission Factor"]).to_excel(p,index=False)
        QMessageBox.information(self,"Done","Exported.")

    def import_country(self):
        p, _ = QFileDialog.getOpenFileName(self,"Import Excel","","Excel (*.xlsx)")
        if not p: return
        try:
            df = pd.read_excel(p); conn = get_db_connection(); cur = conn.cursor()
            for _, r in df.iterrows():
                cur.execute("INSERT INTO country_emission_factors (country,emission_factor) VALUES (?,?)",(r['Country'],float(r['Emission Factor'])))
            conn.commit(); conn.close(); self.refresh_country()
            QMessageBox.information(self,"Success","Imported successfully.")
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def _build_business_travel_tab(self):
        w = QWidget(); self.tabs.addTab(w,"Business Travel Factors")
        lay = QVBoxLayout(w)
        form_card = create_card(lay); form_lay = QGridLayout(form_card)
        form_lay.setContentsMargins(16,16,16,16); form_lay.setSpacing(10)
        form_lay.addWidget(make_section_label("Add Travel Factor"), 0, 0, 1, 4)
        self.btf = {}
        for i, f in enumerate(["Vehicle","Type","Fuel","Factor"]):
            form_lay.addWidget(QLabel(f+":"), 1, i)
            inp = NumericLineEdit() if f=="Factor" else QLineEdit()
            form_lay.addWidget(inp, 2, i); self.btf[f] = inp
        ab = QPushButton("Add Record"); ab.clicked.connect(self.add_bt_factor); form_lay.addWidget(ab, 3, 0)
        cb = QPushButton("Clear"); cb.setObjectName("NeutralBtn"); cb.clicked.connect(lambda: [i.clear() for i in self.btf.values()]); form_lay.addWidget(cb, 3, 1)
        tbl_card = create_card(lay); tbl_lay = QVBoxLayout(tbl_card)
        self.btf_tbl = QTableWidget(0, 4)
        self.btf_tbl.setHorizontalHeaderLabels(["Vehicle","Type","Fuel","Factor"])
        self.btf_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.btf_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl_lay.addWidget(self.btf_tbl)
        btn_bar = QHBoxLayout()
        for lbl, fn, oid in [("Refresh","refresh_bt_factors",None),("Delete Selected","delete_bt_factor","DangerBtn")]:
            b = QPushButton(lbl)
            if oid: b.setObjectName(oid)
            b.clicked.connect(getattr(self,fn)); btn_bar.addWidget(b)
        btn_bar.addStretch(); tbl_lay.addLayout(btn_bar)

    def add_bt_factor(self):
        vals = {k: v.text().strip() for k,v in self.btf.items()}
        if not all(vals.values()): QMessageBox.warning(self,"Error","All fields required."); return
        try:
            conn = get_db_connection()
            conn.cursor().execute("INSERT INTO Business_travel_emission_factors (vehicle, type, fuel, factor) VALUES (?,?,?,?)",
                (vals["Vehicle"], vals["Type"], vals["Fuel"], float(vals["Factor"])))
            conn.commit(); conn.close()
            QMessageBox.information(self,"Success","Factor added to Business_travel_emission_factors.")
            for v in self.btf.values(): v.clear()
            self.refresh_bt_factors()
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def refresh_bt_factors(self):
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute("SELECT vehicle, type, fuel, factor FROM Business_travel_emission_factors ORDER BY vehicle, type")
            rows = cur.fetchall(); conn.close()
            self.btf_tbl.setRowCount(0)
            for ri, r in enumerate(rows):
                self.btf_tbl.insertRow(ri)
                for ci, v in enumerate(r): self.btf_tbl.setItem(ri,ci,QTableWidgetItem(str(v) if v is not None else ""))
        except: pass

    def delete_bt_factor(self):
        r = self.btf_tbl.currentRow()
        if r < 0: return
        if QMessageBox.question(self,"Confirm","Delete selected record?") == QMessageBox.StandardButton.Yes:
            try:
                v = self.btf_tbl.item(r,0).text()
                t = self.btf_tbl.item(r,1).text()
                f = self.btf_tbl.item(r,2).text()
                conn = get_db_connection()
                conn.cursor().execute("DELETE FROM Business_travel_emission_factors WHERE vehicle=? AND type=? AND fuel=?", (v, t, f))
                conn.commit(); conn.close(); self.refresh_bt_factors()
            except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def _build_vehicle_tab(self):
        w = QWidget(); self.tabs.addTab(w,"Vehicle Master")
        lay = QVBoxLayout(w)
        self.v_form_card = create_card(lay); form_lay = QGridLayout(self.v_form_card)
        form_lay.setContentsMargins(16,16,16,16); form_lay.setSpacing(10)
        form_lay.addWidget(make_section_label("Add New Vehicle"), 0, 0, 1, 3)
        self.vf = {}
        for i, f in enumerate(["Vehicle Name", "Company Unit"]):
            form_lay.addWidget(QLabel(f+":"), 1, i)
            if f == "Company Unit":
                inp = QComboBox()
                inp.addItems(system_config["units"])
            else:
                inp = QLineEdit()
            form_lay.addWidget(inp, 2, i); self.vf[f] = inp
        ab = QPushButton("Add Vehicle"); ab.clicked.connect(self.add_vehicle); form_lay.addWidget(ab, 3, 0)
        cb = QPushButton("Clear"); cb.setObjectName("NeutralBtn"); cb.clicked.connect(lambda: [i.clear() if isinstance(i, QLineEdit) else i.setCurrentIndex(0) for i in self.vf.values()]); form_lay.addWidget(cb, 3, 1)
        
        tbl_card = create_card(lay); tbl_lay = QVBoxLayout(tbl_card)
        self.vehicle_master_tbl = QTableWidget(0, 2)
        self.vehicle_master_tbl.setHorizontalHeaderLabels(["Vehicle Name", "Company Unit"])
        self.vehicle_master_tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.vehicle_master_tbl.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        tbl_lay.addWidget(self.vehicle_master_tbl)
        
        btn_bar = QHBoxLayout()
        for lbl, fn, oid in [("Refresh","refresh_vehicles_master",None),("Edit Selected","edit_vehicle",None),("Delete Selected","delete_vehicle","DangerBtn")]:
            b = QPushButton(lbl)
            if oid: b.setObjectName(oid)
            b.clicked.connect(getattr(self,fn)); btn_bar.addWidget(b)
        btn_bar.addStretch(); tbl_lay.addLayout(btn_bar)

    def add_vehicle(self):
        name = self.vf["Vehicle Name"].text().strip()
        unit = self.vf["Company Unit"].currentText()
        if not name: QMessageBox.warning(self,"Error","Vehicle name required."); return
        try:
            conn = get_db_connection()
            conn.cursor().execute("INSERT INTO vehicle_master (vehicle_name, company_unit) VALUES (?,?)", (name, unit))
            conn.commit(); conn.close()
            QMessageBox.information(self,"Success","Vehicle added.")
            self.vf["Vehicle Name"].clear()
            self.refresh_vehicles_master()
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def refresh_vehicles_master(self):
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute("SELECT vehicle_name, company_unit FROM vehicle_master ORDER BY company_unit, vehicle_name")
            rows = cur.fetchall(); conn.close()
            self.vehicle_master_tbl.setRowCount(0)
            for ri, r in enumerate(rows):
                self.vehicle_master_tbl.insertRow(ri)
                for ci, v in enumerate(r): self.vehicle_master_tbl.setItem(ri,ci,QTableWidgetItem(str(v) if v else ""))
        except: pass

    def edit_vehicle(self):
        r = self.vehicle_master_tbl.currentRow()
        if r < 0: return
        old_name = self.vehicle_master_tbl.item(r, 0).text()
        old_unit = self.vehicle_master_tbl.item(r, 1).text()
        dlg = QDialog(self); dlg.setWindowTitle("Edit Vehicle")
        g = QGridLayout(dlg); inputs = {}
        g.addWidget(QLabel("Vehicle Name:"), 0, 0)
        name_inp = QLineEdit(old_name); g.addWidget(name_inp, 0, 1); inputs["name"] = name_inp
        g.addWidget(QLabel("Company Unit:"), 1, 0)
        unit_inp = QComboBox(); unit_inp.addItems(system_config["units"]); unit_inp.setCurrentText(old_unit)
        g.addWidget(unit_inp, 1, 1); inputs["unit"] = unit_inp
        save_btn = QPushButton("Save"); g.addWidget(save_btn, 2, 0, 1, 2)
        def do_save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("UPDATE vehicle_master SET vehicle_name=?, company_unit=? WHERE vehicle_name=? AND company_unit=?",
                            (inputs["name"].text().strip(), inputs["unit"].currentText(), old_name, old_unit))
                conn.commit(); conn.close(); dlg.accept(); self.refresh_vehicles_master()
            except Exception as e: QMessageBox.critical(dlg,"Error",str(e))
        save_btn.clicked.connect(do_save); dlg.exec()

    def delete_vehicle(self):
        r = self.vehicle_master_tbl.currentRow()
        if r < 0: return
        if QMessageBox.question(self,"Confirm","Delete vehicle?") == QMessageBox.StandardButton.Yes:
            try:
                name = self.vehicle_master_tbl.item(r,0).text()
                unit = self.vehicle_master_tbl.item(r,1).text()
                conn = get_db_connection()
                conn.cursor().execute("DELETE FROM vehicle_master WHERE vehicle_name=? AND company_unit=?", (name, unit))
                conn.commit(); conn.close(); self.refresh_vehicles_master()
            except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def save_settings(self):
        system_config["company_name"] = self.company_name_inp.text().strip()
        system_config["document_base"] = self.doc_base_inp.text().strip()
        for key, inp in self.db_inputs.items():
            system_config["database"]["mssql"][key] = inp.text().strip()
        save_config()
        QMessageBox.information(self,"Saved","Settings saved successfully.")

    def about_to_show(self):
        self.refresh_users(); self.refresh_master(); self.refresh_country(); self.refresh_bt_factors(); self.refresh_vehicles_master()
        self.refresh_db_stats()

# ─────────────────────────────────────────────────────────────
# ANALYSIS PAGE
# ─────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────
# GHG DATA VIEW WORKER THREAD
# ─────────────────────────────────────────────────────────────
class GHGDataWorker(QThread):
    """Background thread to load data from vw_GHG_Emissions_Detail."""
    finished   = pyqtSignal(list)   # emits list of row-tuples
    error      = pyqtSignal(str)
    filter_opts = pyqtSignal(dict)  # emits {field: [distinct values]}

    # Map every variant a month value can be stored as → canonical full name
    _MONTH_CANON = {}
    for _i, _m in enumerate(MONTH_NAMES, 1):
        for _v in [_m, _m.upper(), _m.lower(), _m[:3], _m[:3].upper(), _m[:3].lower(),
                   str(_i), f"{_i:02d}"]:
            _MONTH_CANON[_v] = _m

    @classmethod
    def normalise_month(cls, raw):
        if raw is None:
            return str(raw)
        s = str(raw).strip()
        return cls._MONTH_CANON.get(s, s.capitalize())

    def __init__(self, conditions=None, params=None, load_filters=False, parent=None):
        super().__init__(parent)
        self.conditions   = conditions or []
        self.params       = params or []
        self.load_filters = load_filters

    def run(self):
        try:
            conn = get_db_connection()
            if not conn:
                self.error.emit("Cannot connect to database.")
                return
            cur = conn.cursor()

            if self.load_filters:
                opts = {}
                for col in ["company_unit", "year", "month", "emission_scope", "item_name"]:
                    try:
                        cur.execute(
                            f"SELECT DISTINCT [{col}] FROM dbo.vw_GHG_Emissions_Detail "
                            f"WHERE [{col}] IS NOT NULL ORDER BY [{col}]"
                        )
                        raw_vals = [str(r[0]) for r in cur.fetchall()]
                        if col == "month":
                            # Deduplicate after canonicalisation, preserve order by month index
                            seen, canon = set(), []
                            for v in raw_vals:
                                c = self.normalise_month(v)
                                if c not in seen:
                                    seen.add(c)
                                    canon.append(c)
                            # Sort by calendar order
                            month_idx = {m: i for i, m in enumerate(MONTH_NAMES)}
                            canon.sort(key=lambda m: month_idx.get(m, 99))
                            opts[col] = canon
                        else:
                            opts[col] = raw_vals
                    except Exception as fe:
                        logging.warning(f"GHGDataWorker filter load error ({col}): {fe}")
                        opts[col] = []
                self.filter_opts.emit(opts)

            where = ""
            if self.conditions:
                where = " WHERE " + " AND ".join(self.conditions)

            sql = (
                "SELECT [emission_scope],[company_unit],[month],[year],"
                "[item_name],[quantity],[unit],[emission_factor],[emission_tco2e] "
                f"FROM dbo.vw_GHG_Emissions_Detail{where}"
            )
            cur.execute(sql, self.params)
            raw_rows = cur.fetchall()
            conn.close()
            # Normalise month column (index 2) in every row
            rows = []
            for r in raw_rows:
                r = tuple(r)
                rows.append(r[:2] + (self.normalise_month(r[2]),) + r[3:])
            self.finished.emit(rows)
        except Exception as e:
            logging.error(f"GHGDataWorker error: {e}")
            self.error.emit(str(e))


# ─────────────────────────────────────────────────────────────
# DATA VIEW TAB  (inner widget)
# ─────────────────────────────────────────────────────────────
class GHGDataViewTab(QWidget):
    """The 'Data View' tab that loads from dbo.vw_GHG_Emissions_Detail."""

    COL_HEADERS = [
        "Emission Scope", "Company Unit", "Month", "Year",
        "Item Name", "Quantity", "Unit", "Emission Factor", "Emission (tCO₂e)"
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._workers = []
        self._all_data = []
        self._build_ui()

    # ── UI construction ──────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        # ── Filter card ──────────────────────────────────────
        filt_card = create_card()
        filt_card.setMinimumHeight(70)
        fl = QVBoxLayout(filt_card)
        fl.setContentsMargins(16, 12, 16, 12)
        fl.setSpacing(8)

        row1 = QHBoxLayout(); row1.setSpacing(10)

        def _combo(placeholder):
            cb = QComboBox()
            cb.addItem(placeholder)
            cb.setMinimumWidth(130)
            return cb

        self.f_unit  = _combo("All Units")
        self.f_year  = _combo("All Years")
        self.f_month = _combo("All Months")
        self.f_scope = _combo("All Scopes")
        self.f_item  = _combo("All Items")

        for label_text, widget in [
            ("Company Unit", self.f_unit),
            ("Year",         self.f_year),
            ("Month",        self.f_month),
            ("Scope",        self.f_scope),
            ("Item",         self.f_item),
        ]:
            col = QVBoxLayout(); col.setSpacing(3)
            lbl = QLabel(label_text.upper())
            lbl.setStyleSheet(
                f"color:{TEXT_MUTED};font-size:9px;font-weight:700;"
                f"letter-spacing:0.8px;border:none;"
            )
            col.addWidget(lbl); col.addWidget(widget)
            row1.addLayout(col)

        row1.addSpacing(16)

        self.search_btn = QPushButton("🔍  Search")
        self.search_btn.setMinimumHeight(40)
        self.search_btn.setObjectName("AccentBtn")
        self.search_btn.clicked.connect(self.do_search)

        self.reset_btn = QPushButton("Reset")
        self.reset_btn.setMinimumHeight(40)
        self.reset_btn.setObjectName("NeutralBtn")
        self.reset_btn.clicked.connect(self.do_reset)

        self.export_btn = QPushButton("📥  Export Excel")
        self.export_btn.setMinimumHeight(40)
        self.export_btn.clicked.connect(self.do_export)
        self.export_btn.setStyleSheet(
            f"QPushButton{{background:{SUCCESS};color:white;border-radius:8px;"
            f"padding:9px 18px;font-weight:700;font-size:12px;border:none;}}"
            f"QPushButton:hover{{background:{SUCCESS_HOVER};}}"
        )

        for btn in (self.search_btn, self.reset_btn, self.export_btn):
            row1.addWidget(btn)

        row1.addStretch()
        fl.addLayout(row1)
        root.addWidget(filt_card)

        # ── KPI cards ────────────────────────────────────────
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)

        self.kpi_s1       = self._make_kpi_card("Scope 1 Emissions",      "— tCO₂e", SUCCESS)
        self.kpi_s2       = self._make_kpi_card("Scope 2 Emissions",      "— tCO₂e", ACCENT)
        self.kpi_avoided  = self._make_kpi_card("Avoided Emissions",       "— tCO₂e", "#8B5CF6")
        self.kpi_s1s2     = self._make_kpi_card("Total Scope 1+2",         "— tCO₂e", WARNING)
        self.kpi_net      = self._make_kpi_card("Net Emissions (1+2−Avoid)","— tCO₂e", PRIMARY)

        for card in (self.kpi_s1, self.kpi_s2, self.kpi_avoided, self.kpi_s1s2, self.kpi_net):
            kpi_row.addWidget(card)

        root.addLayout(kpi_row)

        # ── Status bar ───────────────────────────────────────
        status_row = QHBoxLayout()
        self.status_lbl = QLabel("Loading data…")
        self.status_lbl.setStyleSheet(
            f"color:{TEXT_MUTED};font-size:11px;border:none;"
        )
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)   # indeterminate
        self.progress.setFixedHeight(6)
        self.progress.setFixedWidth(140)
        self.progress.setTextVisible(False)
        self.progress.setStyleSheet(
            f"QProgressBar{{background:{BORDER_COLOR};border-radius:3px;border:none;}}"
            f"QProgressBar::chunk{{background:{PRIMARY};border-radius:3px;}}"
        )
        self.progress.hide()
        status_row.addWidget(self.status_lbl)
        status_row.addWidget(self.progress)
        status_row.addStretch()
        root.addLayout(status_row)

        # ── Data table ───────────────────────────────────────
        self.table = QTableWidget(0, len(self.COL_HEADERS))
        self.table.setHorizontalHeaderLabels(self.COL_HEADERS)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSortIndicatorShown(True)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.verticalHeader().setVisible(False)
        root.addWidget(self.table, stretch=1)

    # ── KPI card helper ──────────────────────────────────────
    def _make_kpi_card(self, label, value, color):
        card = StatCard(label, value, color)
        card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        card.setFixedHeight(90)
        return card

    # ── Filter population ────────────────────────────────────
    def _populate_filter_opts(self, opts):
        mapping = {
            "company_unit": self.f_unit,
            "year":         self.f_year,
            "month":        self.f_month,
            "emission_scope": self.f_scope,
            "item_name":    self.f_item,
        }
        placeholder = {
            "company_unit": "All Units",
            "year":         "All Years",
            "month":        "All Months",
            "emission_scope": "All Scopes",
            "item_name":    "All Items",
        }
        for key, combo in mapping.items():
            combo.blockSignals(True)
            combo.clear()
            combo.addItem(placeholder[key])
            for v in opts.get(key, []):
                combo.addItem(v)
            combo.blockSignals(False)

    # ── Load (with optional WHERE) ───────────────────────────
    def _start_load(self, conditions=None, params=None, load_filters=False):
        self.progress.show()
        self.search_btn.setEnabled(False)
        self.reset_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        self.status_lbl.setText("Loading…")

        w = GHGDataWorker(
            conditions=conditions,
            params=params,
            load_filters=load_filters,
        )
        self._workers.append(w)
        w.finished.connect(self._on_data_loaded)
        w.filter_opts.connect(self._populate_filter_opts)
        w.error.connect(self._on_load_error)
        w.finished.connect(lambda _: self._workers.remove(w) if w in self._workers else None)
        w.start()

    def _on_data_loaded(self, rows):
        self.progress.hide()
        self.search_btn.setEnabled(True)
        self.reset_btn.setEnabled(True)
        self.export_btn.setEnabled(True)
        self._all_data = rows
        self._populate_table(rows)
        self._update_kpis(rows)
        total = len(rows)
        self.status_lbl.setText(
            f"Showing {total:,} record{'s' if total != 1 else ''}"
        )

    def _on_load_error(self, msg):
        self.progress.hide()
        self.search_btn.setEnabled(True)
        self.reset_btn.setEnabled(True)
        self.export_btn.setEnabled(True)
        self.status_lbl.setText(f"Error: {msg}")
        QMessageBox.critical(self, "Database Error", f"Failed to load data:\n{msg}")

    # ── Table population ─────────────────────────────────────
    def _populate_table(self, rows):
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        if not rows:
            self.table.setRowCount(0)
            self.table.setSortingEnabled(True)
            return
        self.table.setRowCount(len(rows))
        for ri, row in enumerate(rows):
            for ci, val in enumerate(row):
                if val is None:
                    text = ""
                elif isinstance(val, float):
                    text = f"{val:,.4f}" if ci in (5, 7, 8) else str(val)
                else:
                    text = str(val)
                item = QTableWidgetItem(text)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                # Right-align numeric columns
                if ci in (5, 7, 8):
                    item.setTextAlignment(
                        Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
                    )
                self.table.setItem(ri, ci, item)
        self.table.setSortingEnabled(True)

    # ── KPI calculation ──────────────────────────────────────
    def _update_kpis(self, rows):
        scope1  = 0.0
        scope2  = 0.0
        avoided = 0.0
        for row in rows:
            scope_val = str(row[0]).strip() if row[0] else ""
            try:
                tco2e = float(row[8]) if row[8] is not None else 0.0
            except (TypeError, ValueError):
                tco2e = 0.0

            ls = scope_val.lower()
            if "scope 1" in ls:
                scope1 += tco2e
            elif "scope 2" in ls:
                scope2 += tco2e
            elif "avoid" in ls:
                avoided += tco2e

        s1s2 = scope1 + scope2
        net  = s1s2 - avoided

        def _fmt(v):
            return f"{v:,.2f} tCO₂e"

        self.kpi_s1.set_value(_fmt(scope1))
        self.kpi_s2.set_value(_fmt(scope2))
        self.kpi_avoided.set_value(_fmt(avoided))
        self.kpi_s1s2.set_value(_fmt(s1s2))
        self.kpi_net.set_value(_fmt(net))

    # ── Search / Reset ───────────────────────────────────────
    def do_search(self):
        conditions, params = [], []

        unit  = self.f_unit.currentText()
        year  = self.f_year.currentText()
        month = self.f_month.currentText()
        scope = self.f_scope.currentText()
        item  = self.f_item.currentText()

        if unit  and not unit.startswith("All"):
            conditions.append("[company_unit] = ?");   params.append(unit)
        if year  and not year.startswith("All"):
            try:
                conditions.append("[year] = ?"); params.append(int(year))
            except ValueError:
                conditions.append("[year] = ?"); params.append(year)
        if month and not month.startswith("All"):
            # Match all DB variants (jan/JAN/January/JANUARY/Jan)
            canon    = GHGDataWorker.normalise_month(month)
            abbr3    = canon[:3]
            variants = list({canon, canon.upper(), canon.lower(),
                             abbr3, abbr3.upper(), abbr3.lower()})
            conditions.append(
                f"UPPER([month]) IN ({','.join(['UPPER(?)']*len(variants))})"
            )
            params.extend(variants)
        if scope and not scope.startswith("All"):
            conditions.append("[emission_scope] = ?"); params.append(scope)
        if item  and not item.startswith("All"):
            conditions.append("[item_name] = ?");      params.append(item)

        self._start_load(conditions=conditions, params=params, load_filters=False)

    def do_reset(self):
        for cb in (self.f_unit, self.f_year, self.f_month, self.f_scope, self.f_item):
            cb.setCurrentIndex(0)
        self._start_load(load_filters=False)

    # ── Export ───────────────────────────────────────────────
    def do_export(self):
        if not self._all_data:
            QMessageBox.information(self, "No Data", "There is no data to export.")
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"GHG_Emission_Data_{timestamp}.xlsx"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export to Excel", default_name,
            "Excel Files (*.xlsx)"
        )
        if not path:
            return

        try:
            df = pd.DataFrame(
                self._all_data,
                columns=[
                    "emission_scope", "company_unit", "month", "year",
                    "item_name", "quantity", "unit",
                    "emission_factor", "emission_tco2e"
                ]
            )
            df.columns = [
                "Emission Scope", "Company Unit", "Month", "Year",
                "Item Name", "Quantity", "Unit",
                "Emission Factor", "Emission (tCO2e)"
            ]
            df.to_excel(path, index=False)
            QMessageBox.information(
                self, "Export Complete",
                f"Data exported successfully to:\n{path}"
            )
        except Exception as e:
            QMessageBox.critical(self, "Export Error", f"Export failed:\n{e}")

    # ── Called when tab becomes visible ─────────────────────
    def load_initial(self):
        self._start_load(load_filters=True)


# ─────────────────────────────────────────────────────────────
# GHG EMISSIONS ANALYSIS PAGE  (replaces old AnalysisPage)
# ─────────────────────────────────────────────────────────────
class AnalysisPage(QWidget):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self._data_view_loaded = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = GradientHeader(
            "GHG Emissions Analysis",
            "KPI Dashboard · Charts · Data View · Insights"
        )
        hdr.setFixedHeight(80)
        lay.addWidget(hdr)

        # Outer tab widget: Tab 1 = GHG Analysis, Tab 2 = Data View
        self.outer_tabs = QTabWidget()
        self.outer_tabs.setStyleSheet(
            f"QTabWidget::pane{{border:none;background:{BG_COLOR};}}"
            f"QTabBar::tab{{padding:11px 28px;font-weight:700;font-size:12px;"
            f"color:{TEXT_MUTED};border-bottom:2px solid transparent;background:transparent;}}"
            f"QTabBar::tab:selected{{color:{PRIMARY};border-bottom:2px solid {PRIMARY};}}"
            f"QTabBar::tab:hover{{color:{TEXT_PRIMARY};}}"
        )
        self.outer_tabs.currentChanged.connect(self._on_tab_changed)
        lay.addWidget(self.outer_tabs, stretch=1)

        # ── TAB 1: GHG Analysis (all existing functionality) ──
        self._build_ghg_analysis_tab()

        # ── TAB 2: Data View ──────────────────────────────────
        self.data_view_tab = GHGDataViewTab()
        self.outer_tabs.addTab(self.data_view_tab, "📋  Data View")

    # ── Tab 1 construction (preserves all existing logic) ────
    def _build_ghg_analysis_tab(self):
        tab1 = QWidget()
        tab1.setStyleSheet(f"background:{BG_COLOR};")
        self.outer_tabs.addTab(tab1, "📈  GHG Analysis")

        # ── Scroll area with proper mouse-wheel forwarding ────
        # FigureCanvasQTAgg captures wheel events; we install an event
        # filter on the viewport so every child's wheel event is caught.
        from PyQt6.QtCore import QEvent as _QEvent

        class _WheelForwardFilter(QWidget):
            """Event-filter installed on the scroll viewport. Forwards every
            WheelEvent from any descendant widget back to the scroll bar."""
            def __init__(self, scroll_area):
                super().__init__()
                self._sa = scroll_area

            def eventFilter(self, obj, event):
                if event.type() == _QEvent.Type.Wheel:
                    delta = event.angleDelta().y()
                    sb = self._sa.verticalScrollBar()
                    sb.setValue(sb.value() - delta)
                    return True   # consumed — don't zoom the chart
                return False

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._wheel_filter = _WheelForwardFilter(scroll)
        scroll.viewport().installEventFilter(self._wheel_filter)

        t1_lay = QVBoxLayout(tab1)
        t1_lay.setContentsMargins(0, 0, 0, 0)
        t1_lay.addWidget(scroll)

        self._body = QWidget()
        self._body.setStyleSheet(f"background:{BG_COLOR};")
        self._bl = QVBoxLayout(self._body)
        self._bl.setContentsMargins(16, 16, 16, 16)
        self._bl.setSpacing(14)
        scroll.setWidget(self._body)

        # Install the same filter on the body so any nested widget is covered
        self._body.installEventFilter(self._wheel_filter)
        self._scroll_area = scroll   # keep ref for child-install after charts added

        # ── KPI row: 7 rich cards ─────────────────────────────
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)
        self.kpi_bar = kpi_row  # kept for _make_kpi compat

        def _rich_kpi(label, sub, color):
            """Taller KPI card with a sub-label line."""
            card = QFrame()
            card.setStyleSheet(f"""
                QFrame {{
                    background:{CARD_COLOR};
                    border-radius:12px;
                    border:1.5px solid {BORDER_COLOR};
                }}
            """)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            card.setMinimumHeight(110)
            vl = QVBoxLayout(card); vl.setContentsMargins(16, 14, 16, 12); vl.setSpacing(2)
            val_lbl = QLabel("—")
            val_lbl.setFont(QFont(FONT_FAMILY, 16, QFont.Weight.Bold))
            val_lbl.setStyleSheet(f"color:{color};border:none;")
            unit_lbl = QLabel("tCO₂e")
            unit_lbl.setStyleSheet(f"color:{color};font-size:10px;border:none;font-weight:600;")
            name_lbl = QLabel(label)
            name_lbl.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold))
            name_lbl.setStyleSheet(f"color:{TEXT_MUTED};border:none;letter-spacing:0.3px;")
            name_lbl.setWordWrap(True)
            sub_lbl = QLabel(sub)
            sub_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;border:none;")
            sub_lbl.setWordWrap(True)
            vl.addWidget(val_lbl); vl.addWidget(unit_lbl)
            vl.addSpacing(4)
            vl.addWidget(name_lbl); vl.addWidget(sub_lbl)

            # coloured top bar via paintEvent workaround — use a thin inner frame
            bar = QFrame(card); bar.setFixedHeight(4)
            bar.setStyleSheet(f"background:{color};border-radius:2px;border:none;")
            vl.insertWidget(0, bar)
            return card, val_lbl

        self.kpi_scope1,   self._kv_s1   = _rich_kpi("SCOPE 1 EMISSIONS",    "Direct / combustion",     SUCCESS)
        self.kpi_scope2,   self._kv_s2   = _rich_kpi("SCOPE 2 EMISSIONS",    "Purchased electricity",   ACCENT)
        self.kpi_avoided,  self._kv_av   = _rich_kpi("AVOIDED EMISSIONS",    "Solar & renewables",       "#8B5CF6")
        self.kpi_s1s2,     self._kv_s1s2 = _rich_kpi("TOTAL SCOPE 1+2",      "Gross operational",        WARNING)
        self.kpi_net,      self._kv_net  = _rich_kpi("NET EMISSIONS",         "Scope 1+2 − Avoided",      PRIMARY)
        self.kpi_top_unit, self._kv_tu   = _rich_kpi("TOP EMITTING UNIT",    "Highest contributor",      DANGER)
        self.kpi_top_type, self._kv_tt   = _rich_kpi("DOMINANT SCOPE",       "Largest emission category","#0D9488")

        for card in (self.kpi_scope1, self.kpi_scope2, self.kpi_avoided,
                     self.kpi_s1s2, self.kpi_net, self.kpi_top_unit, self.kpi_top_type):
            kpi_row.addWidget(card)

        self._bl.addLayout(kpi_row)

        # Helper so update_analysis can call .set_value() on each
        class _KPIProxy:
            def __init__(self, lbl): self._lbl = lbl
            def set_value(self, v): self._lbl.setText(str(v))

        self.kpi_total    = _KPIProxy(self._kv_s1s2)  # compat alias
        self.kpi_scope1p  = _KPIProxy(self._kv_s1)
        self.kpi_scope2p  = _KPIProxy(self._kv_s2)
        self.kpi_avoidedp = _KPIProxy(self._kv_av)
        self.kpi_s1s2p    = _KPIProxy(self._kv_s1s2)
        self.kpi_netp     = _KPIProxy(self._kv_net)
        self.kpi_top_unitp= _KPIProxy(self._kv_tu)
        self.kpi_top_typep= _KPIProxy(self._kv_tt)

        # Filters
        filt_card = create_card(self._bl)
        self._filt_lay = QHBoxLayout(filt_card)
        self._filt_lay.setContentsMargins(16, 10, 16, 10)
        self._filt_lay.setSpacing(15)

        self.f_unit = QComboBox(); self.f_unit.addItems(["All"] + system_config["units"])
        self.f_mon  = QComboBox(); self.f_mon.addItems(["All"] + MONTH_NAMES)
        self.f_year = QComboBox(); self.f_year.addItems(["All"] + [str(y) for y in range(2020, 2032)])
        self.f_fy   = QComboBox(); self.f_fy.addItems(["All"] + [f"{y}-{y+1}" for y in range(2020, 2031)])
        self.f_cat  = QComboBox(); self.f_cat.addItems(["All", "Scope1", "Scope2", "Avoided"])

        for lbl, w in [("Unit", self.f_unit), ("Month", self.f_mon), ("Year", self.f_year),
                        ("Fin.Year", self.f_fy), ("Category", self.f_cat)]:
            vbox = QVBoxLayout(); vbox.setSpacing(4)
            lbl_w = QLabel(lbl.upper())
            lbl_w.setStyleSheet(
                f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
            )
            vbox.addWidget(lbl_w)
            vbox.addWidget(w)
            self._filt_lay.addLayout(vbox)

        self._filt_lay.addSpacing(20)

        apply_btn = QPushButton("Update Analysis")
        apply_btn.setMinimumHeight(42)
        apply_btn.setMinimumWidth(140)
        apply_btn.setStyleSheet(
            f"QPushButton{{background:{PRIMARY};color:white;border-radius:8px;"
            f"padding:9px 18px;font-weight:700;font-size:12px;border:none;}}"
            f"QPushButton:hover{{background:{PRIMARY_DARK};}}"
            f"QPushButton:pressed{{background:{PRIMARY_ACTIVE};}}"
        )
        apply_btn.clicked.connect(self.update_analysis)

        reset_btn = QPushButton("Reset")
        reset_btn.setMinimumHeight(42)
        reset_btn.setMinimumWidth(80)
        reset_btn.setStyleSheet(
            f"QPushButton{{background:white;color:{TEXT_SECONDARY};"
            f"border:1.5px solid {BORDER_COLOR};border-radius:8px;"
            f"padding:9px 16px;font-weight:600;font-size:12px;}}"
            f"QPushButton:hover{{background:{PRIMARY_LIGHT};color:{PRIMARY};border-color:{PRIMARY};}}"
        )
        reset_btn.clicked.connect(self.reset_filters)

        home_btn = QPushButton("← Home")
        home_btn.setMinimumHeight(42)
        home_btn.setMinimumWidth(80)
        home_btn.setStyleSheet(
            f"QPushButton{{background:white;color:{TEXT_SECONDARY};"
            f"border:1.5px solid {BORDER_COLOR};border-radius:8px;"
            f"padding:9px 16px;font-weight:600;font-size:12px;}}"
            f"QPushButton:hover{{background:{PRIMARY_LIGHT};color:{PRIMARY};border-color:{PRIMARY};}}"
        )
        home_btn.clicked.connect(lambda: self.controller.show_frame("HomePage"))
        self._filt_lay.addWidget(apply_btn)
        self._filt_lay.addWidget(reset_btn)
        self._filt_lay.addWidget(home_btn)
        self._filt_lay.addStretch()
        self._bl.addWidget(filt_card)

        if MATPLOTLIB_AVAILABLE:
            self.chart_tabs = QTabWidget()
            # Figures: 12 wide × 5 tall @ 100 dpi — slightly bigger, still compact
            for title, fn, an in [
                ("Monthly by Type",      "fig1", "ax1"),
                ("By Unit Distribution", "fig2", "ax2"),
                ("Yearly by Category",   "fig3", "ax3"),
                ("Yearly by Name",       "fig4", "ax4"),
                ("Yearly by Unit",       "fig5", "ax5"),
            ]:
                tab = QWidget()
                tl = QVBoxLayout(tab); tl.setContentsMargins(8, 8, 8, 8)
                fig = Figure(figsize=(12, 5), dpi=100)
                fig.patch.set_facecolor("#FFFFFF")
                ax = fig.add_subplot(111)
                fig.subplots_adjust(left=0.08, right=0.97, top=0.88, bottom=0.20)
                canvas = FigureCanvasQTAgg(fig)
                canvas.setMinimumHeight(320)
                canvas.setMaximumHeight(360)
                # Forward wheel events from the canvas to the scroll area
                if hasattr(self, "_wheel_filter"):
                    canvas.installEventFilter(self._wheel_filter)
                tl.addWidget(canvas)
                setattr(self, fn, fig); setattr(self, an, ax)
                setattr(self, fn + "_canvas", canvas)
                self.chart_tabs.addTab(tab, title)
            self._bl.addWidget(self.chart_tabs)

        # Insights section
        self.insights_card = create_card(self._bl)
        ins_lay = QVBoxLayout(self.insights_card)
        ins_lay.setContentsMargins(16, 14, 16, 14)
        ins_lbl = make_section_label("📊  Summary Insights")
        ins_lay.addWidget(ins_lbl)
        insights_row = QHBoxLayout(); insights_row.setSpacing(12)
        self.summary_lbl = self._make_insight_box(insights_row, "General Insights")
        self.breakdown_lbl = self._make_insight_box(insights_row, "Scope Breakdown")
        ins_lay.addLayout(insights_row)

    # ── Helpers ──────────────────────────────────────────────
    def _make_insight_box(self, row_lay, title):
        f = QFrame()
        f.setStyleSheet(
            f"QFrame{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:8px;padding:4px;}}"
        )
        vl = QVBoxLayout(f); vl.setContentsMargins(8, 8, 8, 8)
        t = QLabel(title)
        t.setFont(QFont(FONT_FAMILY, 10, QFont.Weight.Bold))
        t.setStyleSheet(f"color:{PRIMARY};border:none;")
        vl.addWidget(t)
        v = QLabel("—"); v.setWordWrap(True)
        v.setStyleSheet(f"color:{TEXT_SECONDARY};border:none;font-size:11px;")
        vl.addWidget(v)
        row_lay.addWidget(f, stretch=1)
        return v

    def _make_kpi(self, label, value, color=PRIMARY):
        """Legacy stub kept for safety — rich KPIs built inline now."""
        class _P:
            def __init__(self): self._v = value
            def set_value(self, v): self._v = v
        return _P()

    def reset_filters(self):
        for cb in (self.f_unit, self.f_mon, self.f_year, self.f_fy, self.f_cat):
            cb.setCurrentIndex(0)
        self.update_analysis()

    # ── Chart colour palette ─────────────────────────────────
    _PALETTE = [
        "#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6",
        "#DC2626","#0891B2","#65A30D","#EA580C","#7C3AED",
        "#DB2777","#0D9488","#B45309","#4F46E5","#BE185D",
    ]

    def _ax_style(self, ax, title="", xlabel="", ylabel="tCO₂e"):
        """Apply consistent styling to a matplotlib axes."""
        ax.set_facecolor("#F8FAFC")
        ax.tick_params(colors="#64748B", labelsize=9)
        for spine in ax.spines.values():
            spine.set_color("#E2E8F0")
            spine.set_linewidth(0.8)
        if title:
            ax.set_title(title, fontsize=11, fontweight="bold",
                         color="#0F172A", pad=10)
        if xlabel:
            ax.set_xlabel(xlabel, fontsize=9, color="#64748B", labelpad=6)
        if ylabel:
            ax.set_ylabel(ylabel, fontsize=9, color="#64748B", labelpad=6)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1")
        ax.xaxis.grid(False)
        ax.set_axisbelow(True)

    # ── Background worker for GHG Analysis tab ───────────────
    def update_analysis(self):
        """Kick off a background fetch from vw_GHG_Emissions_Detail."""
        self.summary_lbl.setText("Loading…")
        if hasattr(self, "breakdown_lbl"):
            self.breakdown_lbl.setText("…")
        for p in (self.kpi_scope1p, self.kpi_scope2p, self.kpi_avoidedp,
                  self.kpi_s1s2p, self.kpi_netp, self.kpi_top_unitp, self.kpi_top_typep):
            p.set_value("…")

        # Build WHERE from filters
        conditions, params = [], []
        unit  = self.f_unit.currentText()
        mon   = self.f_mon.currentText()
        year  = self.f_year.currentText()
        fy    = self.f_fy.currentText()
        cat   = self.f_cat.currentText()

        if unit and unit != "All":
            conditions.append("[company_unit] = ?")
            params.append(unit)

        if mon and mon != "All":
            # Month stored with many variants — match all of them via OR
            canon = GHGDataWorker.normalise_month(mon)
            abbr3 = canon[:3]         # e.g. "Jan"
            variants = list({
                canon, canon.upper(), canon.lower(),
                abbr3, abbr3.upper(), abbr3.lower(),
            })
            placeholders = ",".join(["?"] * len(variants))
            conditions.append(f"UPPER([month]) IN ({','.join(['UPPER(?)']*len(variants))})")
            params.extend(variants)

        if year and year != "All":
            try:
                conditions.append("[year] = ?")
                params.append(int(year))
            except ValueError:
                conditions.append("[year] = ?")
                params.append(year)

        if fy and fy != "All":
            try:
                fy_start = int(fy.split("-")[0])
                conditions.append("[year] IN (?,?)")
                params.extend([fy_start, fy_start + 1])
            except Exception:
                pass

        if cat and cat != "All":
            scope_map = {
                "Scope1":  "Scope 1",
                "Scope2":  "Scope 2",
                "Avoided": "Avoid",
            }
            mapped = scope_map.get(cat, cat)
            conditions.append("[emission_scope] LIKE ?")
            params.append(f"%{mapped}%")

        w = GHGDataWorker(conditions=conditions, params=params, load_filters=False)
        if not hasattr(self, "_analysis_workers"):
            self._analysis_workers = []
        self._analysis_workers.append(w)
        w.finished.connect(self._on_analysis_data)
        w.error.connect(self._on_analysis_error)
        w.finished.connect(
            lambda _: self._analysis_workers.remove(w)
            if w in self._analysis_workers else None
        )
        w.start()

    def _on_analysis_error(self, msg):
        self.summary_lbl.setText(f"Error loading data: {msg}")
        for p in (self.kpi_scope1p, self.kpi_scope2p, self.kpi_avoidedp,
                  self.kpi_s1s2p, self.kpi_netp, self.kpi_top_unitp, self.kpi_top_typep):
            p.set_value("—")

    def _on_analysis_data(self, rows):
        """Receive data rows and render KPIs + all 5 charts."""
        if not rows:
            self.summary_lbl.setText("No data found for the selected filters.")
            if hasattr(self, "breakdown_lbl"):
                self.breakdown_lbl.setText("—")
            for p in (self.kpi_scope1p, self.kpi_scope2p, self.kpi_avoidedp,
                      self.kpi_s1s2p, self.kpi_netp, self.kpi_top_unitp, self.kpi_top_typep):
                p.set_value("0.00")
            if MATPLOTLIB_AVAILABLE:
                for ax, canvas in [
                    (self.ax1, self.fig1_canvas), (self.ax2, self.fig2_canvas),
                    (self.ax3, self.fig3_canvas), (self.ax4, self.fig4_canvas),
                    (self.ax5, self.fig5_canvas),
                ]:
                    ax.clear(); self._ax_style(ax); canvas.draw()
            return

        # ── Build DataFrame (months already normalised by worker) ─
        import pandas as _pd
        df = _pd.DataFrame(rows, columns=[
            "emission_scope","company_unit","month","year",
            "item_name","quantity","unit","emission_factor","emission_tco2e"
        ])
        for col in ("quantity","emission_factor","emission_tco2e"):
            df[col] = _pd.to_numeric(df[col], errors="coerce").fillna(0.0)
        df["year"]  = df["year"].astype(str)
        df["month"] = df["month"].astype(str)

        # Canonical month sort order
        month_order = {m: i for i, m in enumerate(MONTH_NAMES, 1)}
        df["month_num"] = df["month"].map(month_order).fillna(99).astype(int)

        # ── KPIs ─────────────────────────────────────────────
        scope1  = df[df["emission_scope"].str.contains("Scope 1",  na=False, case=False)]["emission_tco2e"].sum()
        scope2  = df[df["emission_scope"].str.contains("Scope 2",  na=False, case=False)]["emission_tco2e"].sum()
        avoided = df[df["emission_scope"].str.contains("Avoid",    na=False, case=False)]["emission_tco2e"].sum()
        s1s2    = scope1 + scope2
        net     = s1s2 - avoided

        unit_totals = df.groupby("company_unit")["emission_tco2e"].sum()
        top_unit    = unit_totals.idxmax() if not unit_totals.empty else "—"
        top_unit_v  = unit_totals.max()    if not unit_totals.empty else 0.0

        type_totals = df.groupby("emission_scope")["emission_tco2e"].sum()
        top_type    = type_totals.idxmax() if not type_totals.empty else "—"

        def _fmt(v): return f"{v:,.2f}"

        self.kpi_scope1p.set_value(_fmt(scope1))
        self.kpi_scope2p.set_value(_fmt(scope2))
        self.kpi_avoidedp.set_value(_fmt(avoided))
        self.kpi_s1s2p.set_value(_fmt(s1s2))
        self.kpi_netp.set_value(_fmt(net))
        self.kpi_top_unitp.set_value(str(top_unit))
        self.kpi_top_typep.set_value(str(top_type))

        # ── Insights ─────────────────────────────────────────
        n_records = len(df)
        n_units   = df["company_unit"].nunique()
        n_months  = df["month"].nunique()
        n_years   = df["year"].nunique()
        self.summary_lbl.setText(
            f"{n_records:,} records  ·  {n_units} unit(s)  ·  "
            f"{n_months} month(s)  ·  {n_years} year(s)\n"
            f"Top unit: {top_unit} ({top_unit_v:,.2f} tCO₂e)"
        )
        if hasattr(self, "breakdown_lbl"):
            self.breakdown_lbl.setText(
                f"Scope 1:  {scope1:,.2f} tCO₂e\n"
                f"Scope 2:  {scope2:,.2f} tCO₂e\n"
                f"Avoided: {avoided:,.2f} tCO₂e\n"
                f"S1+S2:   {s1s2:,.2f} tCO₂e\n"
                f"Net:       {net:,.2f} tCO₂e"
            )

        if not MATPLOTLIB_AVAILABLE:
            return

        P = self._PALETTE

        # Scope colour mapping for consistency across all charts
        scope_colors = {}
        for i, sc in enumerate(sorted(df["emission_scope"].unique())):
            scope_colors[sc] = P[i % len(P)]

        def _finish(fig, canvas):
            try:
                fig.tight_layout(rect=[0, 0, 1, 0.94])
            except Exception:
                pass
            canvas.draw()

        # ── Chart 1: Monthly Emissions by Scope (stacked bar) ─
        self.ax1.clear()
        # Aggregate by canonical month_num + month + scope
        grp1 = (
            df.groupby(["month_num","month","emission_scope"])["emission_tco2e"]
            .sum().reset_index().sort_values("month_num")
        )
        m_pairs = (
            grp1[["month_num","month"]].drop_duplicates()
            .sort_values("month_num")
        )
        months_sorted = m_pairs["month"].tolist()
        scopes = sorted(grp1["emission_scope"].unique().tolist())
        x = list(range(len(months_sorted)))
        bottom = [0.0] * len(months_sorted)
        for scope in scopes:
            color = scope_colors.get(scope, P[0])
            vals = []
            for m in months_sorted:
                sub = grp1[(grp1["month"]==m) & (grp1["emission_scope"]==scope)]
                v   = float(sub["emission_tco2e"].sum()) if not sub.empty else 0.0
                vals.append(v)
            bars = self.ax1.bar(x, vals, bottom=bottom, label=scope,
                                color=color, alpha=0.90, width=0.65,
                                edgecolor="white", linewidth=0.5)
            # Value labels on bars > threshold
            threshold = max(vals) * 0.08 if vals else 0
            for xi, v, b in zip(x, vals, bottom):
                if v > threshold:
                    self.ax1.text(xi, b + v / 2, f"{v:,.0f}",
                                  ha="center", va="center",
                                  fontsize=7.5, color="white", fontweight="bold")
            bottom = [b + v for b, v in zip(bottom, vals)]
        self.ax1.set_xticks(x)
        self.ax1.set_xticklabels(months_sorted, rotation=35, ha="right", fontsize=9)
        self._ax_style(self.ax1, "Monthly Emissions by Scope (tCO₂e)", "Month")
        if scopes:
            self.ax1.legend(fontsize=9, framealpha=0.85,
                            loc="upper right", edgecolor=BORDER_COLOR)
        _finish(self.fig1, self.fig1_canvas)

        # ── Chart 2: Emissions by Company Unit (horizontal bar) ──
        self.ax2.clear()
        unit_grp = df.groupby("company_unit")["emission_tco2e"].sum().sort_values(ascending=True)
        if not unit_grp.empty:
            colors2 = [P[i % len(P)] for i in range(len(unit_grp))]
            bars2 = self.ax2.barh(
                unit_grp.index.tolist(), unit_grp.values.tolist(),
                color=colors2, alpha=0.90, height=0.55,
                edgecolor="white", linewidth=0.5
            )
            max_v = unit_grp.max()
            for bar, val in zip(bars2, unit_grp.values):
                self.ax2.text(
                    bar.get_width() + max_v * 0.015,
                    bar.get_y() + bar.get_height() / 2,
                    f"{val:,.2f} tCO₂e",
                    va="center", ha="left", fontsize=9, color="#334155", fontweight="600"
                )
            self.ax2.set_xlim(0, max(max_v * 1.22, 1e-9))
        self._ax_style(self.ax2, "Total Emissions by Company Unit (tCO₂e)", ylabel="")
        self.ax2.set_xlabel("tCO₂e", fontsize=9, color="#64748B")
        self.ax2.tick_params(axis="y", labelsize=10)
        _finish(self.fig2, self.fig2_canvas)

        # ── Chart 3: Yearly Emissions by Scope (grouped bar) ──
        self.ax3.clear()
        pivot3 = (
            df.groupby(["year","emission_scope"])["emission_tco2e"]
            .sum().reset_index().sort_values("year")
        )
        years3  = sorted(pivot3["year"].unique().tolist())
        scopes3 = sorted(pivot3["emission_scope"].unique().tolist())
        n_sc    = max(len(scopes3), 1)
        width   = min(0.7 / n_sc, 0.3)
        x3      = list(range(len(years3)))
        for si, scope in enumerate(scopes3):
            color = scope_colors.get(scope, P[si % len(P)])
            vals = []
            for yr in years3:
                sub = pivot3[(pivot3["year"]==yr) & (pivot3["emission_scope"]==scope)]
                vals.append(float(sub["emission_tco2e"].sum()) if not sub.empty else 0.0)
            offset = (si - n_sc/2 + 0.5) * width
            rects = self.ax3.bar(
                [xi + offset for xi in x3], vals,
                width=width * 0.90, label=scope,
                color=color, alpha=0.90,
                edgecolor="white", linewidth=0.5
            )
            for rect, v in zip(rects, vals):
                if v > 0:
                    self.ax3.text(
                        rect.get_x() + rect.get_width()/2, rect.get_height() + 5,
                        f"{v:,.0f}", ha="center", va="bottom", fontsize=7.5, color="#334155"
                    )
        self.ax3.set_xticks(x3)
        self.ax3.set_xticklabels(years3, fontsize=10)
        self._ax_style(self.ax3, "Annual Emissions by Scope (tCO₂e)", "Year")
        if scopes3:
            self.ax3.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _finish(self.fig3, self.fig3_canvas)

        # ── Chart 4: Yearly Emissions by Item Name (top 10 stacked) ──
        self.ax4.clear()
        top_items = (
            df.groupby("item_name")["emission_tco2e"].sum()
            .nlargest(10).index.tolist()
        )
        pivot4 = (
            df[df["item_name"].isin(top_items)]
            .groupby(["year","item_name"])["emission_tco2e"]
            .sum().reset_index().sort_values("year")
        )
        years4  = sorted(pivot4["year"].unique().tolist())
        x4      = list(range(len(years4)))
        bottom4 = [0.0] * len(years4)
        for si, item in enumerate(top_items):
            color = P[si % len(P)]
            vals  = []
            for yr in years4:
                sub = pivot4[(pivot4["year"]==yr) & (pivot4["item_name"]==item)]
                vals.append(float(sub["emission_tco2e"].sum()) if not sub.empty else 0.0)
            self.ax4.bar(x4, vals, bottom=bottom4,
                         label=item[:28] + ("…" if len(item) > 28 else ""),
                         color=color, alpha=0.90, width=0.60,
                         edgecolor="white", linewidth=0.5)
            bottom4 = [b + v for b, v in zip(bottom4, vals)]
        self.ax4.set_xticks(x4)
        self.ax4.set_xticklabels(years4, fontsize=10)
        self._ax_style(self.ax4, "Annual Emissions by Item — Top 10 (tCO₂e)", "Year")
        if top_items:
            self.ax4.legend(fontsize=7.5, framealpha=0.85,
                            loc="upper left", ncol=2, edgecolor=BORDER_COLOR)
        _finish(self.fig4, self.fig4_canvas)

        # ── Chart 5: Yearly Emissions by Company Unit (line) ──
        self.ax5.clear()
        pivot5 = (
            df.groupby(["year","company_unit"])["emission_tco2e"]
            .sum().reset_index().sort_values("year")
        )
        years5 = sorted(pivot5["year"].unique().tolist())
        units5 = sorted(pivot5["company_unit"].unique().tolist())
        x5     = list(range(len(years5)))
        for si, cu in enumerate(units5):
            color = P[si % len(P)]
            vals  = []
            for yr in years5:
                sub = pivot5[(pivot5["year"]==yr) & (pivot5["company_unit"]==cu)]
                vals.append(float(sub["emission_tco2e"].sum()) if not sub.empty else 0.0)
            self.ax5.plot(x5, vals, marker="o", linewidth=2.5,
                          markersize=8, label=cu, color=color,
                          markerfacecolor="white", markeredgewidth=2.5)
            for xi, v in zip(x5, vals):
                if v > 0:
                    self.ax5.annotate(
                        f"{v:,.1f}", (xi, v),
                        textcoords="offset points", xytext=(0, 10),
                        ha="center", fontsize=8, color=color, fontweight="bold"
                    )
        # Fill area under each line
        for si, cu in enumerate(units5):
            color = P[si % len(P)]
            vals  = []
            for yr in years5:
                sub = pivot5[(pivot5["year"]==yr) & (pivot5["company_unit"]==cu)]
                vals.append(float(sub["emission_tco2e"].sum()) if not sub.empty else 0.0)
            self.ax5.fill_between(x5, vals, alpha=0.07, color=color)
        self.ax5.set_xticks(x5)
        self.ax5.set_xticklabels(years5, fontsize=10)
        self._ax_style(self.ax5, "Annual Emissions by Company Unit (tCO₂e)", "Year")
        if units5:
            self.ax5.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _finish(self.fig5, self.fig5_canvas)

    # ── Tab-change handler ───────────────────────────────────
    def _on_tab_changed(self, index):
        if index == 1 and not self._data_view_loaded:
            self._data_view_loaded = True
            self.data_view_tab.load_initial()

    def about_to_show(self):
        self.update_analysis()
        # If Data View tab is already selected when page is re-shown, refresh it
        if self.outer_tabs.currentIndex() == 1:
            self.data_view_tab.load_initial()

# ─────────────────────────────────────────────────────────────
# ENERGY CONSUMPTION PAGE
# ─────────────────────────────────────────────────────────────
class EnergyPage(QWidget):
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.facility_rows = []
        self.vehicle_rows = []
        
        lay = QVBoxLayout(self); lay.setContentsMargins(0,0,0,0); lay.setSpacing(0)
        hdr = GradientHeader("Energy Consumption","Facility and Vehicle fuel management")
        hdr.setFixedHeight(80); lay.addWidget(hdr)

        self.tabs = QTabWidget(); lay.addWidget(self.tabs, stretch=1)

        # ── Scroll area wraps ALL entry content so nothing is ever clipped ──
        self.entry_sc = QScrollArea()
        self.entry_sc.setWidgetResizable(True)
        self.entry_sc.setFrameShape(QFrame.Shape.NoFrame)
        self.entry_sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.entry_sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tabs.addTab(self.entry_sc, "📝  Data Entry")

        self.entry_w = QWidget()
        self.entry_w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sc_lay = QVBoxLayout(self.entry_w)
        sc_lay.setContentsMargins(24, 24, 24, 24)
        sc_lay.setSpacing(20)
        self.entry_sc.setWidget(self.entry_w)

        # ── Selection Header Card: labels in row 0, controls in row 1 ──
        _lbl_style = (f"color:{TEXT_MUTED};font-size:9px;font-weight:700;"
                      f"letter-spacing:0.8px;")
        self.sel_card = create_card()
        sc_lay.addWidget(self.sel_card)
        sel_g = QGridLayout(self.sel_card)
        sel_g.setContentsMargins(20, 14, 20, 14)
        sel_g.setHorizontalSpacing(16)
        sel_g.setVerticalSpacing(6)

        for col, txt in enumerate(["COMPANY UNIT", "MONTH", "YEAR", "DATE"]):
            lbl = QLabel(txt, self.sel_card)
            lbl.setStyleSheet(_lbl_style)
            sel_g.addWidget(lbl, 0, col)

        self.unit_sel = QComboBox(self.sel_card)
        self.unit_sel.addItems(system_config["units"])
        self.unit_sel.setFixedHeight(42)
        self.unit_sel.currentTextChanged.connect(self.populate_vehicles)
        self.unit_sel.currentTextChanged.connect(self._rebuild_facility_rows)
        sel_g.addWidget(self.unit_sel, 1, 0)

        self.mon_sel = QComboBox(self.sel_card)
        self.mon_sel.addItems(MONTH_NAMES)
        self.mon_sel.setCurrentIndex(datetime.now().month - 1)
        self.mon_sel.setFixedHeight(42)
        sel_g.addWidget(self.mon_sel, 1, 1)

        self.year_sel = QComboBox(self.sel_card)
        self.year_sel.addItems([str(y) for y in range(2020, 2032)])
        self.year_sel.setCurrentText(str(datetime.now().year))
        self.year_sel.setFixedHeight(42)
        sel_g.addWidget(self.year_sel, 1, 2)

        self.date_sel = QDateEdit(self.sel_card)
        self.date_sel.setCalendarPopup(True)
        self.date_sel.setDate(QDate.currentDate())
        self.date_sel.setFixedHeight(42)
        sel_g.addWidget(self.date_sel, 1, 3)

        for c in range(4):
            sel_g.setColumnStretch(c, 1)



        # ── SECTION A: Facility Energy (dynamic per unit) ──
        # Unit → list of (energy_type, energy_subtype, unit, conversion_factor)
        self._UNIT_FACILITY_TYPES = {
            "2B-4": [
                ("Grid Electricity", "—",       "kWh", 0.0036),
                ("Solar",            "190 kW",  "kWh", 0.0036),
                ("Solar",            "169.5 kW","kWh", 0.0036),
                ("Solar",            "120 kW",  "kWh", 0.0036),
                ("PNG",              "Meter 1", "SCM", 0.038),
                ("PNG",              "Meter 2", "SCM", 0.038),
                ("Diesel",           "—",       "Litres", 0.036),
            ],
            "C-91": [
                ("Grid Electricity", "—", "kWh", 0.0036),
                ("Solar",            "—", "kWh", 0.0036),
                ("PNG",              "—", "SCM", 0.038),
                ("Diesel",           "—", "Litres", 0.036),
            ],
            "B-37": [
                ("Grid Electricity", "—",    "kWh", 0.0036),
                ("Solar",            "33kW", "kWh", 0.0036),
                ("PNG",              "—",    "SCM", 0.038),
                ("Diesel",           "—",    "Litres", 0.036),
            ],
            "C-49": [
                ("Grid Electricity", "—",    "kWh", 0.0036),
                ("Solar",            "80 kW","kWh", 0.0036),
                ("PNG",              "—",    "SCM", 0.038),
                ("Diesel",           "—",    "Litres", 0.036),
            ],
        }
        self._DEFAULT_FACILITY_TYPES = [
            ("Grid Electricity", "—",    "kWh", 0.0036),
            ("Solar",            "—",    "kWh", 0.0036),
            ("PNG",              "—",    "SCM", 0.038),
            ("Diesel",           "—",    "Litres", 0.036),
        ]

        self.f_card = create_card()
        sc_lay.addWidget(self.f_card)
        self.f_lay = QVBoxLayout(self.f_card); self.f_lay.setContentsMargins(24,20,24,20); self.f_lay.setSpacing(16)
        self.f_lay.addWidget(make_section_label("Section A: Facility Energy Consumption"))

        # Container replaced by _rebuild_facility_rows
        self.f_grid_container = QWidget(self.f_card)
        self.f_lay.addWidget(self.f_grid_container)
        self.f_grid_container_lay = QVBoxLayout(self.f_grid_container)
        self.f_grid_container_lay.setContentsMargins(0,0,0,0)

        # Build initial rows for the first unit
        self._rebuild_facility_rows(self.unit_sel.currentText())

        # ── SECTION B: Vehicle Fuel ──
        self.v_card = create_card()
        sc_lay.addWidget(self.v_card)
        v_lay = QVBoxLayout(self.v_card); v_lay.setContentsMargins(24,20,24,20); v_lay.setSpacing(16)
        v_lay.addWidget(make_section_label("Section B: Vehicle Fuel Consumption"))
        
        vh_sel_lay = QHBoxLayout(); vh_sel_lay.setSpacing(12)
        vh_lbl = QLabel("SELECT VEHICLE", self.v_card)
        vh_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;font-weight:700;letter-spacing:0.5px;")
        vh_sel_lay.addWidget(vh_lbl)
        self.vehicle_name = QComboBox(self.v_card)
        self.vehicle_name.addItems(["Vehicle-01", "Vehicle-02", "Vehicle-03"])
        self.vehicle_name.setEditable(True); self.vehicle_name.setFixedHeight(40); self.vehicle_name.setMinimumWidth(250)
        vh_sel_lay.addWidget(self.vehicle_name)
        vh_sel_lay.addStretch()
        v_lay.addLayout(vh_sel_lay)

        v_grid = QGridLayout(); v_grid.setSpacing(12); v_grid.setVerticalSpacing(20)
        v_headers = ["Fuel Type", "Measurement Unit", "Consumption Value", "Remarks", "Evidence / Document"]
        for ci, h in enumerate(v_headers):
            hl = make_label_header(h)
            v_grid.addWidget(hl, 0, ci)
            
        v_sep = QFrame(self.v_card); v_sep.setFrameShape(QFrame.Shape.HLine); v_sep.setStyleSheet(f"color:{BORDER_COLOR};")
        v_grid.addWidget(v_sep, 1, 0, 1, 5)
        
        vehicle_types = [("Diesel","Litres"), ("Petrol","Litres"), ("CNG","kg")]
        for i, (t, u) in enumerate(vehicle_types):
            row = i + 2
            type_lbl = QLabel(t, self.v_card); type_lbl.setStyleSheet(f"font-weight:600;color:{TEXT_PRIMARY};font-size:13px;")
            unit_lbl = QLabel(u, self.v_card); unit_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:12px;")
            
            val_edit = NumericLineEdit(val="", parent=self.v_card)
            val_edit.setPlaceholderText("0.00"); val_edit.setMinimumSize(90, 38)
            
            rem_edit = QLineEdit(self.v_card); rem_edit.setPlaceholderText("Notes...")
            rem_edit.setMinimumSize(100, 38)
            
            doc_path_holder = [""]
            doc_lbl = QLabel("No file", self.v_card); doc_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
            doc_lbl.setMinimumWidth(60) 
            
            up_btn = QPushButton("📎 Upload", self.v_card); up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            up_btn.setMinimumSize(80, 36)
            up_btn.setStyleSheet(f"""
                QPushButton{{background:{INPUT_BG}; border:1px solid {BORDER_COLOR}; border-radius:6px; font-size:11px; font-weight:700; color:{TEXT_SECONDARY}; padding: 0 10px;}}
                QPushButton:hover{{background:{PRIMARY_LIGHT}; border-color:{PRIMARY}; color:{PRIMARY};}}
            """)
            
            v_grid.addWidget(type_lbl, row, 0); v_grid.addWidget(unit_lbl, row, 1)
            v_grid.addWidget(val_edit, row, 2); v_grid.addWidget(rem_edit, row, 3)
            doc_w = QWidget(self.v_card); doc_w.setMinimumWidth(160)
            dl = QHBoxLayout(doc_w); dl.setContentsMargins(0,0,0,0); dl.setSpacing(8)
            dl.addWidget(up_btn); dl.addWidget(doc_lbl, stretch=1)
            v_grid.addWidget(doc_w, row, 4)
            v_grid.setRowMinimumHeight(row, 56)
            
            def _upload_veh(checked, r=i, dp=doc_path_holder, dl=doc_lbl):
                fp, _ = QFileDialog.getOpenFileName(self, "Upload Document", "", "All Files (*.*)")
                if fp:
                    unit = self.unit_sel.currentText()
                    date = self.date_sel.date().toString("yyyy-MM-dd")
                    saved = doc_manager.save_document(fp, unit, date, "Energy", "Vehicle", getattr(self.controller, "current_user", ""))
                    self.vehicle_rows[r]["doc_path"] = saved
                    dl.setText(os.path.basename(saved)); dl.setStyleSheet(f"color:{SUCCESS};font-weight:700;font-size:11px;")
            up_btn.clicked.connect(_upload_veh)
            
            self.vehicle_rows.append({
                "type": t, "unit": u, 
                "val_widget": val_edit, 
                "remarks_widget": rem_edit, 
                "doc_path": "", "doc_lbl": doc_lbl
            })

        v_grid.setColumnStretch(0, 1)
        v_grid.setColumnStretch(1, 0); v_grid.setColumnMinimumWidth(1, 55)
        v_grid.setColumnStretch(2, 2)
        v_grid.setColumnStretch(3, 3)
        v_grid.setColumnStretch(4, 2)
        v_lay.addLayout(v_grid)

        # ── Action Buttons ──
        self.btn_card = QWidget(self.entry_w); btn_lay = QHBoxLayout(self.btn_card); btn_lay.setContentsMargins(0,8,0,8); btn_lay.setSpacing(12)
        sub_btn = make_btn("✅  Save Energy Data", SUCCESS, SUCCESS_HOVER)
        sub_btn.setMinimumHeight(44); sub_btn.setMinimumWidth(200)
        sub_btn.clicked.connect(self.submit_energy)
        home_btn = make_btn("← Home", TEXT_MUTED, TEXT_SECONDARY)
        home_btn.setMinimumHeight(44)
        home_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {TEXT_SECONDARY};
                border: 1.5px solid {BORDER_COLOR}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{ background: {PRIMARY_LIGHT}; color: {PRIMARY}; border-color: {PRIMARY}; }}
        """)
        home_btn.clicked.connect(lambda: self.controller.show_frame("HomePage"))
        btn_lay.addWidget(sub_btn); btn_lay.addWidget(home_btn); btn_lay.addStretch()
        sc_lay.addWidget(self.btn_card)
        sc_lay.addStretch()

        # VIEW TAB
        self.view_tab = QWidget(); self.tabs.addTab(self.view_tab, "📊  Data View")
        self._build_view()

        # ANALYSIS TAB
        self.analysis_tab = QWidget()
        self.tabs.addTab(self.analysis_tab, "📈  Analysis")
        self._build_energy_analysis()
        self.tabs.currentChanged.connect(self._on_energy_tab_changed)

    def _rebuild_facility_rows(self, unit_text=None):
        """Rebuild Section A facility rows based on the selected company unit."""
        if unit_text is None:
            unit_text = self.unit_sel.currentText()
        # Clear old widgets from container
        while self.f_grid_container_lay.count():
            item = self.f_grid_container_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.facility_rows = []

        facility_types = self._UNIT_FACILITY_TYPES.get(unit_text, self._DEFAULT_FACILITY_TYPES)

        f_grid_w = QWidget(self.f_grid_container)
        f_grid = QGridLayout(f_grid_w); f_grid.setHorizontalSpacing(12); f_grid.setVerticalSpacing(14)

        headers = ["Energy Type", "Subtype", "Unit", "Consumption Value", "Factor", "Value (GJ)", "Remarks", "Evidence / Document"]
        for ci, h in enumerate(headers):
            hl = make_label_header(h)
            hl.setMinimumHeight(26)
            f_grid.addWidget(hl, 0, ci)

        f_sep = QFrame(f_grid_w); f_sep.setFrameShape(QFrame.Shape.HLine); f_sep.setStyleSheet(f"color:{BORDER_COLOR};")
        f_grid.addWidget(f_sep, 1, 0, 1, 8)

        for i, (t, st, u, fac) in enumerate(facility_types):
            row = i + 2
            type_lbl = QLabel(t, f_grid_w); type_lbl.setStyleSheet(f"font-weight:600;color:{TEXT_PRIMARY};font-size:13px;")
            subtype_lbl = QLabel(st, f_grid_w); subtype_lbl.setStyleSheet(f"color:{TEXT_SECONDARY};font-size:12px;")
            unit_lbl = QLabel(u, f_grid_w); unit_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:12px;")

            val_edit = NumericLineEdit(val="", parent=f_grid_w)
            val_edit.setPlaceholderText("0.00"); val_edit.setMinimumSize(90, 38)

            conv_lbl = QLabel(str(fac), f_grid_w); conv_lbl.setStyleSheet(f"color:{TEXT_SECONDARY};font-size:12px;")
            gj_lbl = QLabel("0.0000", f_grid_w); gj_lbl.setStyleSheet(f"color:{SUCCESS};font-weight:700;font-size:13px;")

            rem_edit = QLineEdit(f_grid_w); rem_edit.setPlaceholderText("Notes..."); rem_edit.setMinimumSize(100, 38)

            doc_lbl = QLabel("No file", f_grid_w); doc_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;"); doc_lbl.setMinimumWidth(60)
            up_btn = QPushButton("📎 Upload", f_grid_w); up_btn.setCursor(Qt.CursorShape.PointingHandCursor); up_btn.setMinimumSize(80, 36)
            up_btn.setStyleSheet(f"""
                QPushButton{{background:{INPUT_BG}; border:1px solid {BORDER_COLOR}; border-radius:6px; font-size:11px; font-weight:700; color:{TEXT_SECONDARY}; padding: 0 10px;}}
                QPushButton:hover{{background:{PRIMARY_LIGHT}; border-color:{PRIMARY}; color:{PRIMARY};}}
            """)

            f_grid.addWidget(type_lbl, row, 0); f_grid.addWidget(subtype_lbl, row, 1); f_grid.addWidget(unit_lbl, row, 2)
            f_grid.addWidget(val_edit, row, 3); f_grid.addWidget(conv_lbl, row, 4)
            f_grid.addWidget(gj_lbl, row, 5); f_grid.addWidget(rem_edit, row, 6)
            doc_w = QWidget(f_grid_w); doc_w.setMinimumWidth(160)
            dl = QHBoxLayout(doc_w); dl.setContentsMargins(0,0,0,0); dl.setSpacing(8)
            dl.addWidget(up_btn); dl.addWidget(doc_lbl, stretch=1)
            f_grid.addWidget(doc_w, row, 7)
            f_grid.setRowMinimumHeight(row, 56)

            def _connect_calc(vi=val_edit, gl=gj_lbl, factor=fac):
                vi.textChanged.connect(lambda txt, _gl=gl, _fac=factor: _gl.setText(f"{float(txt or '0')*_fac:.4f}"))
            _connect_calc()

            row_idx = i
            def _upload_fac(checked, ri=row_idx, dl=doc_lbl):
                fp, _ = QFileDialog.getOpenFileName(self, "Upload Document", "", "All Files (*.*)")
                if fp:
                    u_sel = self.unit_sel.currentText()
                    date = self.date_sel.date().toString("yyyy-MM-dd")
                    saved = doc_manager.save_document(fp, u_sel, date, "Energy", "Facility", getattr(self.controller, "current_user", ""))
                    if ri < len(self.facility_rows):
                        self.facility_rows[ri]["doc_path"] = saved
                    dl.setText(os.path.basename(saved)); dl.setStyleSheet(f"color:{SUCCESS};font-weight:700;font-size:11px;")
            up_btn.clicked.connect(_upload_fac)

            self.facility_rows.append({
                "type": t, "subtype": st, "unit": u, "factor": fac,
                "val_widget": val_edit, "gj_lbl": gj_lbl,
                "remarks_widget": rem_edit,
                "doc_path": "", "doc_lbl": doc_lbl
            })

        f_grid.setColumnStretch(0, 1); f_grid.setColumnStretch(1, 1)
        f_grid.setColumnStretch(2, 0); f_grid.setColumnMinimumWidth(2, 55)
        f_grid.setColumnStretch(3, 2)
        f_grid.setColumnStretch(4, 0); f_grid.setColumnMinimumWidth(4, 60)
        f_grid.setColumnStretch(5, 0); f_grid.setColumnMinimumWidth(5, 75)
        f_grid.setColumnStretch(6, 3); f_grid.setColumnStretch(7, 2)
        self.f_grid_container_lay.addWidget(f_grid_w)

    def populate_vehicles(self):
        unit = self.unit_sel.currentText()
        self.vehicle_name.clear()
        try:
            conn = get_db_connection(); cur = conn.cursor()
            if not conn: return
            cur.execute("SELECT vehicle_name FROM vehicle_master WHERE company_unit=?", (unit,))
            rows = cur.fetchall(); conn.close()
            vehicles = [r[0] for r in rows]
            self.vehicle_name.addItems(vehicles)
        except Exception as e:
            logging.error(f"Error populating vehicles: {e}")

    def submit_energy(self):
        email = getattr(self.controller, "current_user", "")
        unit = self.unit_sel.currentText()
        mon = self.mon_sel.currentText()
        year = self.year_sel.currentText()
        date = self.date_sel.date().toString("yyyy-MM-dd")
        
        recs = []
        # Facility
        for r in self.facility_rows:
            val = r["val_widget"].text().strip()
            if not val or float(val or 0) == 0: continue
            gj = float(val) * r["factor"]
            recs.append((email, date, mon, year, unit, "Facility", r["type"], r["subtype"], None, r["unit"], float(val), r["factor"], gj, r["remarks_widget"].text(), r["doc_path"]))
        
        # Vehicle
        v_name = self.vehicle_name.currentText()
        for r in self.vehicle_rows:
            val = r["val_widget"].text().strip()
            if not val or float(val or 0) == 0: continue
            recs.append((email, date, mon, year, unit, "Vehicle", r["type"], None, v_name, r["unit"], float(val), 0.0, 0.0, r["remarks_widget"].text(), r["doc_path"]))
            
        if not recs:
            QMessageBox.warning(self, "No Data", "Enter some values to save."); return
            
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.executemany("""INSERT INTO energy_records (email,entry_date,month,year,company_unit,category,energy_type,energy_subtype,vehicle_name,unit,value,conversion_factor,value_gj,remarks,document)
                               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", recs)
            conn.commit(); conn.close()
            QMessageBox.information(self, "Success", f"Saved {len(recs)} records.")
            for r in self.facility_rows + self.vehicle_rows:
                r["val_widget"].clear(); r["remarks_widget"].clear(); r["doc_path"] = ""; r["doc_lbl"].setText("No file"); r["doc_lbl"].setStyleSheet(f"color:{TEXT_MUTED}; font-size:10px;")
            self.refresh_view()
        except Exception as e: QMessageBox.critical(self, "Error", f"Save failed: {e}")

    def _build_view(self):
        if self.view_tab.layout(): return
        lay = QVBoxLayout(self.view_tab); lay.setContentsMargins(20,20,20,20); lay.setSpacing(12)
        filter_box = create_card(); f_main = QVBoxLayout(filter_box); f_main.setContentsMargins(16,10,16,10); f_main.setSpacing(10)
        fl = QHBoxLayout(); fl.setSpacing(15)
        
        self.v_unit = QComboBox(); self.v_unit.addItems(["All"]+system_config["units"])
        self.v_cat = QComboBox(); self.v_cat.addItems(["All", "Facility", "Vehicle"])
        self.v_type = QComboBox(); self.v_type.addItems(["All", "Grid Electricity", "Solar", "PNG", "Diesel", "Petrol", "CNG"])
        self.v_s_mon = QComboBox(); self.v_s_mon.addItems(MONTH_NAMES); self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_year = QComboBox(); self.v_s_year.addItems([str(y) for y in range(2020, 2032)]); self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_e_mon = QComboBox(); self.v_e_mon.addItems(MONTH_NAMES); self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_year = QComboBox(); self.v_e_year.addItems([str(y) for y in range(2020, 2032)]); self.v_e_year.setCurrentText(str(datetime.now().year))
        
        for lbl_txt, w in [("Unit",self.v_unit), ("Category",self.v_cat), ("Type",self.v_type), ("Start Month",self.v_s_mon), ("Start Year",self.v_s_year), ("End Month",self.v_e_mon), ("End Year",self.v_e_year)]:
            vbox = QVBoxLayout(); vbox.setSpacing(4)
            lbl = QLabel(lbl_txt.upper()); lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;")
            vbox.addWidget(lbl); vbox.addWidget(w); fl.addLayout(vbox)
        fl.addStretch()
        f_main.addLayout(fl)
        
        bl = QHBoxLayout(); bl.setSpacing(15)
        apply_btn = QPushButton("Apply Filter"); apply_btn.setMinimumHeight(40); apply_btn.setObjectName("AccentBtn"); apply_btn.clicked.connect(self.refresh_view); bl.addWidget(apply_btn)
        clr_btn = QPushButton("Clear Filter"); clr_btn.setMinimumHeight(40); clr_btn.clicked.connect(self.clear_view_filters); bl.addWidget(clr_btn)
        self.edit_btn = QPushButton("Edit Entry"); self.edit_btn.setMinimumHeight(40); self.edit_btn.clicked.connect(self.edit_entry); bl.addWidget(self.edit_btn)
        self.delete_btn = QPushButton("Delete Entry"); self.delete_btn.setMinimumHeight(40); self.delete_btn.setStyleSheet(f"color:{DANGER};"); self.delete_btn.clicked.connect(self.delete_entry); bl.addWidget(self.delete_btn)
        exp_btn = QPushButton("Export"); exp_btn.setMinimumHeight(40); exp_btn.clicked.connect(self.export_data); bl.addWidget(exp_btn)
        self.imp_btn = QPushButton("📥 Import Excel"); self.imp_btn.setMinimumHeight(40); self.imp_btn.setObjectName("AccentBtn"); self.imp_btn.clicked.connect(self.import_energy_excel); bl.addWidget(self.imp_btn)
        bl.addStretch()
        f_main.addLayout(bl)
        lay.addWidget(filter_box)
        
        # KPI Row
        self.kpi_lay = QHBoxLayout(); self.kpi_lay.setSpacing(15)
        self.kpi_gj  = StatCard("Total Value GJ", "0.0000", SUCCESS)
        self.kpi_gj.setFixedSize(220, 90)
        self.kpi_lay.addWidget(self.kpi_gj)
        self.kpi_lay.addStretch()
        lay.addLayout(self.kpi_lay)

        self.view_table = QTableWidget(0, 15)
        self.view_table.setHorizontalHeaderLabels(["Unit","Month","Year","Category","Energy Type","Subtype","Vehicle","Raw Value","Unit","Factor","Value GJ","Remarks","Document","Email","ID"])
        self.view_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.view_table.setAlternatingRowColors(True)
        self.view_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view_table.cellDoubleClicked.connect(lambda r,c: open_file(self.view_table.item(r,12).data(Qt.ItemDataRole.UserRole)) if c==12 else None)
        lay.addWidget(self.view_table, stretch=1)

    def clear_view_filters(self):
        self.v_unit.setCurrentIndex(0)
        self.v_cat.setCurrentIndex(0)
        self.v_type.setCurrentIndex(0)
        self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_year.setCurrentText(str(datetime.now().year))
        self.refresh_view()

    def refresh_view(self):
        u = self.v_unit.currentText(); c = self.v_cat.currentText(); t = self.v_type.currentText()
        sm = self.v_s_mon.currentText(); sy = self.v_s_year.currentText()
        em = self.v_e_mon.currentText(); ey = self.v_e_year.currentText()
        
        start_month_idx = MONTH_NAMES.index(sm) + 1
        end_month_idx = MONTH_NAMES.index(em) + 1
        
        valid_ym_conds = []
        par = []
        sy_int, ey_int = int(sy), int(ey)
        for y in range(sy_int, ey_int + 1):
            start_m = start_month_idx if y == sy_int else 1
            end_m = end_month_idx if y == ey_int else 12
            if sy_int == ey_int:
                start_m = start_month_idx
                end_m = end_month_idx
            
            for m in range(start_m, end_m + 1):
                m_prefix = MONTH_NAMES[m-1][:3] + "%"
                valid_ym_conds.append("([month] LIKE ? AND [year]=?)")
                par.extend([m_prefix, str(y)])
        
        cond = []
        if valid_ym_conds:
            cond.append(f"({' OR '.join(valid_ym_conds)})")
        else:
            cond.append("1=0")
        
        if u != "All": cond.append("company_unit=?"); par.append(u)
        if c != "All": cond.append("category=?"); par.append(c)
        if t != "All": cond.append("energy_type=?"); par.append(t)
        where = "WHERE " + " AND ".join(cond)
        
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.execute(f"SELECT company_unit,[month],[year],category,energy_type,energy_subtype,vehicle_name,value,unit,conversion_factor,value_gj,remarks,document,email,id FROM energy_records {where} ORDER BY entry_date DESC", par)
            rows = cur.fetchall(); conn.close()
            self.view_table.setRowCount(0)
            tot_raw = 0.0; tot_gj = 0.0
            for ri, r in enumerate(rows):
                self.view_table.insertRow(ri)
                tot_raw += float(r[7] or 0); tot_gj += float(r[10] or 0)
                for ci, v in enumerate(r):
                    txt = str(v) if v is not None else ""
                    full_path = ""
                    if ci == 12: 
                        full_path = txt
                        txt = os.path.basename(txt) if txt else ""
                    item = QTableWidgetItem(txt)
                    if ci == 12:
                        item.setData(Qt.ItemDataRole.UserRole, full_path)
                        if txt: item.setForeground(QColor(PRIMARY))
                    self.view_table.setItem(ri, ci, item)
            self.kpi_gj.set_value(f"{tot_gj:,.4f}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Database error in refresh_view: {e}")

    def delete_entry(self):
        r = self.view_table.currentRow()
        if r < 0: return
        rid = self.view_table.item(r, 14).text()
        if QMessageBox.question(self, "Confirm", "Delete this record?") == QMessageBox.StandardButton.Yes:
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("DELETE FROM energy_records WHERE id=?", (rid,))
                conn.commit(); conn.close(); self.refresh_view()
            except Exception as e: QMessageBox.critical(self, "Error", str(e))

    def edit_entry(self):
        r = self.view_table.currentRow()
        if r < 0: return
        dlg = QDialog(self); dlg.setWindowTitle("Edit Record")
        gl = QGridLayout(dlg); inputs = {}
        fields = [("Unit",0), ("Category",3), ("Type",4), ("Subtype",5), ("Vehicle",6), ("Value",7), ("Remarks",11)]
        for i, (l, col) in enumerate(fields):
            gl.addWidget(QLabel(l), i, 0)
            val = self.view_table.item(r, col).text()
            inp = QLineEdit(val); gl.addWidget(inp, i, 1); inputs[l] = inp
        btn = QPushButton("Save"); gl.addWidget(btn, len(fields), 0, 1, 2)
        def save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("UPDATE energy_records SET company_unit=?, category=?, energy_type=?, energy_subtype=?, vehicle_name=?, value=?, remarks=? WHERE id=?",
                            (inputs["Unit"].text(), inputs["Category"].text(), inputs["Type"].text(), inputs["Subtype"].text(), inputs["Vehicle"].text(), float(inputs["Value"].text() or 0), inputs["Remarks"].text(), self.view_table.item(r,14).text()))
                conn.commit(); conn.close(); dlg.accept(); self.refresh_view()
            except Exception as e: QMessageBox.critical(dlg,"Error",str(e))
        btn.clicked.connect(save); dlg.exec()

    def export_data(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export", "", "Excel (*.xlsx)")
        if not p: return
        nc = self.view_table.columnCount()
        data = [[self.view_table.item(i,j).text() for j in range(nc)] for i in range(self.view_table.rowCount())]
        pd.DataFrame(data).to_excel(p, index=False); QMessageBox.information(self, "Done", "Exported.")

    def import_energy_excel(self):
        """
        Import energy records from an Excel file.

        Minimum required columns:
            month | year | company_unit | category | energy_type | value

        Optional columns (auto-computed or left blank if absent):
            entry_date | vehicle_name | unit | conversion_factor | value_gj | remarks | document

        Conversion factors used when conversion_factor column is absent:
            Grid Electricity / Solar → 0.0036  |  PNG → 0.038  |  Diesel → 0.036
            (everything else → 0.0)
        """
        # Default GJ conversion factors by energy type
        DEFAULT_FACTORS = {
            "grid electricity": 0.0036,
            "solar":            0.0036,
            "png":              0.038,
            "diesel":           0.036,
            "petrol":           0.036,
            "cng":              0.0,
        }

        path, _ = QFileDialog.getOpenFileName(
            self, "Import Energy Data from Excel", "",
            "Excel Files (*.xlsx *.xls)"
        )
        if not path:
            return

        try:
            df = pd.read_excel(path)
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Could not read file:\n{e}")
            return

        if df.empty:
            QMessageBox.warning(self, "Empty File", "The selected file contains no data.")
            return

        # Normalise column names to snake_case lowercase
        df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]

        required = {"company_unit", "month", "year", "category", "energy_type", "value"}
        missing = required - set(df.columns)
        if missing:
            QMessageBox.warning(
                self, "Missing Columns",
                f"The file is missing required columns:\n  {', '.join(sorted(missing))}\n\n"
                "Required: month, year, company_unit, category, energy_type, value\n\n"
                "Optional: entry_date, vehicle_name, unit, conversion_factor, value_gj, remarks, document"
            )
            return

        def _safe_str(val, default=""):
            """Return a clean string; treat NaN/None/'NULL'/'nan' as default."""
            if val is None:
                return default
            s = str(val).strip()
            if s.lower() in ("nan", "none", "null", ""):
                return default
            return s

        def _safe_float(val, default=0.0):
            """Return float; treat NaN/None/empty as default."""
            try:
                if val is None or (isinstance(val, float) and pd.isna(val)):
                    return default
                return float(val)
            except (ValueError, TypeError):
                return default

        email = getattr(self.controller, "current_user", "")
        rows, errors = [], []

        for idx, row in df.iterrows():
            try:
                # ── entry_date ──────────────────────────────────────────
                raw_date = row.get("entry_date", None)
                if raw_date is None or (isinstance(raw_date, float) and pd.isna(raw_date)):
                    entry_date = datetime.now().strftime("%Y-%m-%d")
                elif hasattr(raw_date, "strftime"):
                    entry_date = raw_date.strftime("%Y-%m-%d")
                else:
                    s = str(raw_date).strip()
                    entry_date = s[:10] if s and s.lower() not in ("nan", "none", "null") else datetime.now().strftime("%Y-%m-%d")

                # ── core string fields ───────────────────────────────────
                month          = _safe_str(row.get("month", ""))
                year           = _safe_str(row.get("year", ""))
                company_unit   = _safe_str(row.get("company_unit", ""))
                category       = _safe_str(row.get("category", ""))
                energy_type    = _safe_str(row.get("energy_type", ""))
                energy_subtype = _safe_str(row.get("energy_subtype", _safe_str(row.get("subtype", _safe_str(row.get("sub_type", ""))))))
                energy_subtype = energy_subtype if energy_subtype else None
                vehicle_name   = _safe_str(row.get("vehicle_name", ""), default=None)  # None → NULL in DB
                unit           = _safe_str(row.get("unit", ""), default="")
                remarks        = _safe_str(row.get("remarks", ""), default="")
                document       = _safe_str(row.get("document", ""), default="")

                # ── numeric fields ───────────────────────────────────────
                value = _safe_float(row.get("value", 0.0))

                # conversion_factor: if column exists AND has a non-zero value, use it.
                # Otherwise always look up from DEFAULT_FACTORS so imported rows
                # are never left with factor=0.
                raw_conv = _safe_float(row.get("conversion_factor", 0.0)) if "conversion_factor" in df.columns else 0.0
                if raw_conv != 0.0:
                    conv = raw_conv
                else:
                    conv = DEFAULT_FACTORS.get(energy_type.strip().lower(), 0.0)

                # value_gj: if column exists AND has a non-zero value, use it.
                # Otherwise compute from value × conv.
                raw_gj = _safe_float(row.get("value_gj", 0.0)) if "value_gj" in df.columns else 0.0
                gj = raw_gj if raw_gj != 0.0 else round(value * conv, 4)

                # Ensure all numerics are Python float (not numpy types)
                value = float(value)
                conv  = float(conv)
                gj    = float(gj)

                rows.append((
                    email,
                    entry_date,
                    month,
                    year,
                    company_unit,
                    category,
                    energy_type,
                    energy_subtype,
                    vehicle_name,   # None inserts as SQL NULL
                    unit,
                    value,
                    conv,
                    gj,
                    remarks,
                    document,
                ))
            except Exception as e:
                errors.append(f"Row {idx + 2}: {e}")

        if not rows:
            QMessageBox.warning(self, "No Data", "No valid rows found to import.")
            return

        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            # Insert one row at a time to give precise error reporting
            failed = []
            for i, r in enumerate(rows):
                try:
                    cur.execute(
                        """INSERT INTO energy_records
                           (email, entry_date, month, year, company_unit,
                            category, energy_type, energy_subtype, vehicle_name, unit, value,
                            conversion_factor, value_gj, remarks, document)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        r
                    )
                except Exception as row_err:
                    failed.append(f"Row {i + 1}: {row_err}")
            conn.commit()
            conn.close()

            imported = len(rows) - len(failed)
            msg = f"✅  Imported {imported} of {len(rows)} record(s) successfully."
            if failed:
                msg += f"\n\n⚠️  {len(failed)} row(s) failed:\n" + "\n".join(failed[:10])
            if errors:
                msg += f"\n\n⚠️  {len(errors)} row(s) skipped before insert:\n" + "\n".join(errors[:10])
            QMessageBox.information(self, "Import Complete", msg)
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Database error:\n{e}")

    def _build_energy_analysis(self):
        """Dashboard analysis tab for Energy page."""
        if self.analysis_tab.layout():
            return
        from PyQt6.QtCore import QEvent as _QEvent

        class _WF(QWidget):
            def __init__(self, sa): super().__init__(); self._sa = sa
            def eventFilter(self, obj, event):
                if event.type() == _QEvent.Type.Wheel:
                    self._sa.verticalScrollBar().setValue(self._sa.verticalScrollBar().value() - event.angleDelta().y())
                    return True
                return False

        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        self._ea_wf = _WF(scroll); scroll.viewport().installEventFilter(self._ea_wf)
        root = QVBoxLayout(self.analysis_tab); root.setContentsMargins(0,0,0,0)
        root.addWidget(scroll)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(16,16,16,16); bl.setSpacing(14)
        scroll.setWidget(body)

        # ── Filter bar ──
        fc = create_card()
        fl_outer = QVBoxLayout(fc)
        fl_outer.setContentsMargins(16, 12, 16, 12)
        fl_outer.setSpacing(8)
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"

        # ── MultiCheckDropdown: button + floating checkbox panel ──────────
        class MultiCheckDropdown(QWidget):
            """A button that shows a floating checkbox panel when clicked."""
            def __init__(self, items, parent=None):
                super().__init__(parent)
                self._checks = {}
                self._building = False

                self._btn = QPushButton("All  ▾")
                self._btn.setFixedHeight(38)
                self._btn.setMinimumWidth(140)
                self._btn.setStyleSheet(
                    f"QPushButton{{background:{INPUT_BG};color:{TEXT_PRIMARY};"
                    f"border:1.5px solid {BORDER_COLOR};border-radius:8px;"
                    f"padding:0 12px;font-size:12px;font-weight:500;text-align:left;}}"
                    f"QPushButton:hover{{border-color:#94A3B8;background:white;}}"
                    f"QPushButton:pressed{{background:{PRIMARY_LIGHT};border-color:{PRIMARY};}}"
                )
                self._btn.clicked.connect(self._toggle_popup)

                lay = QVBoxLayout(self)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.addWidget(self._btn)

                # Floating popup — Qt.WindowType.Popup auto-closes on outside click
                self._popup = QFrame(
                    None,
                    Qt.WindowType.Popup | Qt.WindowType.FramelessWindowHint
                )
                self._popup.setStyleSheet(
                    f"QFrame{{background:{CARD_COLOR};border:1.5px solid {BORDER_COLOR};"
                    f"border-radius:10px;}}"
                )
                pop_lay = QVBoxLayout(self._popup)
                pop_lay.setContentsMargins(12, 10, 12, 10)
                pop_lay.setSpacing(2)

                # "All" master toggle
                self._all_cb = QCheckBox("All")
                self._all_cb.setChecked(True)
                self._all_cb.setStyleSheet(
                    f"font-weight:700;color:{PRIMARY};padding:3px 0;"
                )
                self._all_cb.toggled.connect(self._on_all_toggled)
                pop_lay.addWidget(self._all_cb)

                sep = QFrame()
                sep.setFrameShape(QFrame.Shape.HLine)
                sep.setStyleSheet(f"color:{BORDER_COLOR};max-height:1px;")
                pop_lay.addWidget(sep)

                for item in items:
                    cb = QCheckBox(str(item))
                    cb.setChecked(True)
                    cb.setStyleSheet(f"color:{TEXT_PRIMARY};padding:3px 0;")
                    cb.toggled.connect(self._on_item_toggled)
                    pop_lay.addWidget(cb)
                    self._checks[str(item)] = cb

                self._popup.adjustSize()

            def _toggle_popup(self):
                if self._popup.isVisible():
                    self._popup.hide()
                else:
                    gp = self._btn.mapToGlobal(self._btn.rect().bottomLeft())
                    self._popup.move(gp)
                    self._popup.show()
                    self._popup.raise_()

            def _on_all_toggled(self, checked):
                if self._building:
                    return
                self._building = True
                for cb in self._checks.values():
                    cb.blockSignals(True)
                    cb.setChecked(checked)
                    cb.blockSignals(False)
                self._building = False
                self._update_btn()

            def _on_item_toggled(self, _):
                if self._building:
                    return
                self._building = True
                all_on = all(cb.isChecked() for cb in self._checks.values())
                self._all_cb.blockSignals(True)
                self._all_cb.setChecked(all_on)
                self._all_cb.blockSignals(False)
                self._building = False
                self._update_btn()

            def _update_btn(self):
                sel = [t for t, cb in self._checks.items() if cb.isChecked()]
                n, tot = len(sel), len(self._checks)
                if n == 0:
                    self._btn.setText("None  ▾")
                elif n == tot:
                    self._btn.setText("All  ▾")
                elif n == 1:
                    self._btn.setText(f"{sel[0]}  ▾")
                else:
                    self._btn.setText(f"{n} selected  ▾")

            def selectedItems(self):
                """Empty list = All (no filter). Partial = actual filter."""
                sel = [t for t, cb in self._checks.items() if cb.isChecked()]
                return [] if len(sel) == len(self._checks) else sel

            def selectAll(self):
                self._building = True
                self._all_cb.blockSignals(True)
                self._all_cb.setChecked(True)
                self._all_cb.blockSignals(False)
                for cb in self._checks.values():
                    cb.blockSignals(True)
                    cb.setChecked(True)
                    cb.blockSignals(False)
                self._building = False
                self._update_btn()

        # ── Smart date defaults from DB ───────────────────────────
        def _get_db_date_range():
            try:
                conn = get_db_connection()
                if not conn:
                    return None, None
                cur = conn.cursor()
                cur.execute(
                    "SELECT MIN(entry_date), MAX(entry_date) FROM energy_records"
                )
                row = cur.fetchone()
                conn.close()
                if row and row[0] and row[1]:
                    def _to_dt(v):
                        return v if hasattr(v, "month") else datetime.strptime(str(v)[:10], "%Y-%m-%d")
                    return _to_dt(row[0]), _to_dt(row[1])
            except Exception:
                pass
            return None, None

        _db_min, _db_max = _get_db_date_range()
        _now = datetime.now()
        _from_month_idx = (_db_min.month - 1) if _db_min else 0
        _from_year_str  = str(_db_min.year)   if _db_min else "2022"
        _to_month_idx   = (_db_max.month - 1) if _db_max else (_now.month - 1)
        _to_year_str    = str(_db_max.year)   if _db_max else str(_now.year)

        # ── Single compact filter row ─────────────────────────────
        fl = QHBoxLayout()
        fl.setSpacing(14)

        def _col(lbl_txt, widget):
            vb = QVBoxLayout(); vb.setSpacing(3)
            lb = QLabel(lbl_txt.upper()); lb.setStyleSheet(_s)
            vb.addWidget(lb); vb.addWidget(widget)
            fl.addLayout(vb)

        self.ea_unit = MultiCheckDropdown(system_config["units"])
        self.ea_cat  = MultiCheckDropdown(["Facility", "Vehicle"])
        self.ea_type = MultiCheckDropdown(
            ["Grid Electricity", "Solar", "PNG", "Diesel", "Petrol", "CNG"]
        )

        self.ea_s_mon         = QComboBox()
        self.ea_s_mon.addItems(MONTH_NAMES)
        self.ea_s_mon.setCurrentIndex(_from_month_idx)
        self.ea_s_year_single = QComboBox()
        self.ea_s_year_single.addItems([str(y) for y in range(2020, 2032)])
        self.ea_s_year_single.setCurrentText(_from_year_str)
        self.ea_e_mon         = QComboBox()
        self.ea_e_mon.addItems(MONTH_NAMES)
        self.ea_e_mon.setCurrentIndex(_to_month_idx)
        self.ea_e_year_single = QComboBox()
        self.ea_e_year_single.addItems([str(y) for y in range(2020, 2032)])
        self.ea_e_year_single.setCurrentText(_to_year_str)

        for w in (self.ea_s_mon, self.ea_s_year_single,
                  self.ea_e_mon, self.ea_e_year_single):
            w.setFixedHeight(38)

        _col("Unit",        self.ea_unit)
        _col("Category",    self.ea_cat)
        _col("Energy Type", self.ea_type)
        _col("From Month",  self.ea_s_mon)
        _col("From Year",   self.ea_s_year_single)
        _col("To Month",    self.ea_e_mon)
        _col("To Year",     self.ea_e_year_single)
        fl.addSpacing(6)

        upd_btn = QPushButton("🔄  Update")
        upd_btn.setMinimumHeight(38)
        upd_btn.setMinimumWidth(110)
        upd_btn.setStyleSheet(
            f"QPushButton{{background:{SUCCESS};color:white;border-radius:8px;"
            f"padding:7px 16px;font-weight:700;font-size:12px;border:none;}}"
            f"QPushButton:hover{{background:{SUCCESS_HOVER};}}"
        )
        upd_btn.clicked.connect(self._refresh_energy_analysis)

        rst_btn = QPushButton("↺  Reset")
        rst_btn.setMinimumHeight(38)
        rst_btn.setMinimumWidth(80)
        rst_btn.setStyleSheet(
            f"QPushButton{{background:{WARNING};color:white;border-radius:8px;"
            f"padding:7px 12px;font-weight:700;font-size:12px;border:none;}}"
            f"QPushButton:hover{{background:#B45309;}}"
        )

        def _reset_ea_filters():
            for dd in (self.ea_unit, self.ea_cat, self.ea_type):
                dd.selectAll()
            self.ea_s_mon.setCurrentIndex(_from_month_idx)
            self.ea_s_year_single.setCurrentText(_from_year_str)
            self.ea_e_mon.setCurrentIndex(_to_month_idx)
            self.ea_e_year_single.setCurrentText(_to_year_str)
            self._refresh_energy_analysis()

        rst_btn.clicked.connect(_reset_ea_filters)

        btn_vb = QVBoxLayout(); btn_vb.setSpacing(3)
        btn_vb.addWidget(QLabel(""))
        btn_row = QHBoxLayout(); btn_row.setSpacing(8)
        btn_row.addWidget(upd_btn); btn_row.addWidget(rst_btn)
        btn_vb.addLayout(btn_row)
        fl.addLayout(btn_vb)
        fl.addStretch()

        fl_outer.addLayout(fl)
        bl.addWidget(fc)

        # ── KPI row ──
        _P = ["#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6","#DC2626"]
        def _mkpi(lbl, sub, color):
            c = QFrame(); c.setStyleSheet(f"QFrame{{background:{CARD_COLOR};border-radius:{CARD_RADIUS};border:1.5px solid {BORDER_COLOR};}}")
            c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed); c.setFixedHeight(100)
            vl = QVBoxLayout(c); vl.setContentsMargins(16,12,16,12); vl.setSpacing(2)
            bar = QFrame(); bar.setFixedHeight(4); bar.setStyleSheet(f"background:{color};border-radius:2px;border:none;")
            vl.addWidget(bar)
            val = QLabel("—"); val.setFont(QFont(FONT_FAMILY, 17, QFont.Weight.Bold)); val.setStyleSheet(f"color:{color};border:none;")
            nm  = QLabel(lbl); nm.setFont(QFont(FONT_FAMILY, 9, QFont.Weight.Bold)); nm.setStyleSheet(f"color:{TEXT_MUTED};border:none;")
            sb  = QLabel(sub); sb.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;border:none;")
            vl.addWidget(val); vl.addWidget(nm); vl.addWidget(sb)
            return c, val

        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)
        self._ea_kpi_gj,       self._ea_kv_gj       = _mkpi("TOTAL ENERGY (GJ)",       "Converted to GJ",     _P[2])
        self._ea_kpi_elec,     self._ea_kv_elec      = _mkpi("GRID ELECTRICITY (kWh)",  "Grid import",         _P[1])
        self._ea_kpi_solar,    self._ea_kv_solar     = _mkpi("SOLAR (kWh)",             "Renewable generation",_P[2])
        self._ea_kpi_diesel,   self._ea_kv_diesel    = _mkpi("DIESEL (Litres)",         "Vehicle & facility",  _P[3])
        self._ea_kpi_petrol,   self._ea_kv_petrol    = _mkpi("PETROL (Litres)",         "Vehicle fuel",        "#EA580C")
        self._ea_kpi_cng,      self._ea_kv_cng       = _mkpi("CNG (kg)",                "Vehicle fuel",        "#7C3AED")
        self._ea_kpi_png,      self._ea_kv_png       = _mkpi("PNG (SCM)",               "Piped natural gas",   "#0891B2")
        self._ea_kpi_topunit,  self._ea_kv_topunit   = _mkpi("TOP UNIT",                "Highest consumer",    _P[4])
        for c in (self._ea_kpi_gj, self._ea_kpi_elec, self._ea_kpi_solar,
                  self._ea_kpi_diesel, self._ea_kpi_petrol, self._ea_kpi_cng,
                  self._ea_kpi_png, self._ea_kpi_topunit):
            kpi_row.addWidget(c)
        bl.addLayout(kpi_row)

        if MATPLOTLIB_AVAILABLE:
            self._ea_chart_tabs = QTabWidget()
            for title, fn, an in [
                ("Monthly Consumption","ea_fig1","ea_ax1"),
                ("By Unit",            "ea_fig2","ea_ax2"),
                ("By Energy Type",     "ea_fig3","ea_ax3"),
                ("Yearly Trend",       "ea_fig4","ea_ax4"),
                ("GJ by Category",     "ea_fig5","ea_ax5"),
            ]:
                tab = QWidget(); tl = QVBoxLayout(tab); tl.setContentsMargins(8,8,8,8)
                fig = Figure(figsize=(12,5), dpi=100); fig.patch.set_facecolor("#FFFFFF")
                ax = fig.add_subplot(111); fig.subplots_adjust(left=0.08,right=0.97,top=0.88,bottom=0.20)
                canvas = FigureCanvasQTAgg(fig); canvas.setMinimumHeight(320); canvas.setMaximumHeight(360)
                canvas.installEventFilter(self._ea_wf)
                tl.addWidget(canvas)
                setattr(self, fn, fig); setattr(self, an, ax); setattr(self, fn+"_canvas", canvas)
                self._ea_chart_tabs.addTab(tab, title)
            bl.addWidget(self._ea_chart_tabs)

        # Insights card
        ins_c = create_card(bl); il = QVBoxLayout(ins_c); il.setContentsMargins(16,14,16,14)
        il.addWidget(make_section_label("📊  Energy Insights"))
        ir = QHBoxLayout(); ir.setSpacing(12)
        for attr, title in [("_ea_ins1","General Insights"),("_ea_ins2","Top Consumer Breakdown")]:
            f = QFrame(); f.setStyleSheet(f"QFrame{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};border-radius:8px;padding:4px;}}")
            vl = QVBoxLayout(f); vl.setContentsMargins(8,8,8,8)
            t = QLabel(title); t.setFont(QFont(FONT_FAMILY,10,QFont.Weight.Bold)); t.setStyleSheet(f"color:{PRIMARY};border:none;")
            v = QLabel("—"); v.setWordWrap(True); v.setStyleSheet(f"color:{TEXT_SECONDARY};border:none;font-size:11px;")
            vl.addWidget(t); vl.addWidget(v); ir.addWidget(f, stretch=1); setattr(self, attr, v)
        il.addLayout(ir)

    def _ax_style_e(self, ax, title="", xlabel="", ylabel=""):
        ax.set_facecolor("#F8FAFC")
        ax.tick_params(colors="#64748B", labelsize=9)
        for sp in ax.spines.values(): sp.set_color("#E2E8F0"); sp.set_linewidth(0.8)
        if title: ax.set_title(title, fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        if xlabel: ax.set_xlabel(xlabel, fontsize=9, color="#64748B", labelpad=6)
        if ylabel: ax.set_ylabel(ylabel, fontsize=9, color="#64748B", labelpad=6)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1"); ax.xaxis.grid(False); ax.set_axisbelow(True)

    def _refresh_energy_analysis(self):
        def _get_sel(cb):
            """Return list of checked items (empty = All = no filter)."""
            return cb.selectedItems()

        units  = _get_sel(self.ea_unit)
        cats   = _get_sel(self.ea_cat)
        etypes = _get_sel(self.ea_type)

        sm = self.ea_s_mon.currentText(); sy = self.ea_s_year_single.currentText()
        em = self.ea_e_mon.currentText(); ey = self.ea_e_year_single.currentText()

        start_month_idx = MONTH_NAMES.index(sm) + 1
        end_month_idx   = MONTH_NAMES.index(em) + 1
        sy_int, ey_int  = int(sy), int(ey)

        # Build year/month range conditions
        valid_ym_conds = []; par = []
        for y in range(sy_int, ey_int + 1):
            start_m = start_month_idx if y == sy_int else 1
            end_m   = end_month_idx   if y == ey_int else 12
            if sy_int == ey_int:
                start_m = start_month_idx; end_m = end_month_idx
            for m in range(start_m, end_m + 1):
                m_prefix = MONTH_NAMES[m-1][:3] + "%"
                valid_ym_conds.append("([month] LIKE ? AND [year]=?)")
                par.extend([m_prefix, str(y)])

        cond = []
        if valid_ym_conds:
            cond.append(f"({' OR '.join(valid_ym_conds)})")
        else:
            cond.append("1=0")

        if units:
            placeholders = ",".join(["?"]*len(units))
            cond.append(f"company_unit IN ({placeholders})"); par.extend(units)
        if cats:
            placeholders = ",".join(["?"]*len(cats))
            cond.append(f"category IN ({placeholders})"); par.extend(cats)
        if etypes:
            placeholders = ",".join(["?"]*len(etypes))
            cond.append(f"energy_type IN ({placeholders})"); par.extend(etypes)

        where = ("WHERE " + " AND ".join(cond)) if cond else ""
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            sql_e = ("SELECT company_unit, month, year, category, energy_type, "
                     "ISNULL(energy_subtype,'') AS energy_subtype, "
                     "ISNULL(value,0) AS value, ISNULL(value_gj,0) AS value_gj "
                     f"FROM energy_records {where} ORDER BY year, month")
            cur.execute(sql_e, par)
            rows = [tuple(r) for r in cur.fetchall()]; conn.close()
        except Exception as e:
            QMessageBox.critical(self, "Error", str(e)); return

        if not rows:
            for lbl in (self._ea_kv_gj, self._ea_kv_elec, self._ea_kv_solar,
                        self._ea_kv_diesel, self._ea_kv_petrol, self._ea_kv_cng,
                        self._ea_kv_png, self._ea_kv_topunit):
                lbl.setText("0.00")
            self._ea_ins1.setText("No data for selected filters."); return

        import pandas as _pd
        df = _pd.DataFrame(rows, columns=["unit","month","year","category","energy_type","subtype","value","value_gj"])
        for c in ("value","value_gj"): df[c] = _pd.to_numeric(df[c], errors="coerce").fillna(0)
        df["year"] = df["year"].astype(str)
        month_order = {m:i for i,m in enumerate(MONTH_NAMES,1)}
        df["month_num"] = df["month"].map(month_order).fillna(99).astype(int)

        total_gj   = df["value_gj"].sum()
        elec_kwh   = df[df["energy_type"].str.lower()=="grid electricity"]["value"].sum()
        solar_kwh  = df[df["energy_type"].str.lower()=="solar"]["value"].sum()
        diesel_l   = df[df["energy_type"].str.lower()=="diesel"]["value"].sum()
        petrol_l   = df[df["energy_type"].str.lower()=="petrol"]["value"].sum()
        cng_kg     = df[df["energy_type"].str.lower()=="cng"]["value"].sum()
        png_scm    = df[df["energy_type"].str.lower()=="png"]["value"].sum()
        unit_gj    = df.groupby("unit")["value_gj"].sum()
        top_unit   = unit_gj.idxmax() if not unit_gj.empty else "—"

        self._ea_kv_gj.setText(f"{total_gj:,.4f}")
        self._ea_kv_elec.setText(f"{elec_kwh:,.2f}")
        self._ea_kv_solar.setText(f"{solar_kwh:,.2f}")
        self._ea_kv_diesel.setText(f"{diesel_l:,.2f}")
        self._ea_kv_petrol.setText(f"{petrol_l:,.2f}")
        self._ea_kv_cng.setText(f"{cng_kg:,.2f}")
        self._ea_kv_png.setText(f"{png_scm:,.2f}")
        self._ea_kv_topunit.setText(str(top_unit))

        n_rec = len(df); n_units = df["unit"].nunique()
        self._ea_ins1.setText(f"{n_rec:,} records · {n_units} unit(s)\nTotal GJ: {total_gj:,.4f}\nGrid Electricity: {elec_kwh:,.2f} kWh\nSolar: {solar_kwh:,.2f} kWh\nDiesel: {diesel_l:,.2f} L  |  Petrol: {petrol_l:,.2f} L\nCNG: {cng_kg:,.2f} kg  |  PNG: {png_scm:,.2f} SCM")
        self._ea_ins2.setText(unit_gj.sort_values(ascending=False).apply(lambda v: f"{v:,.4f} GJ").to_string() if not unit_gj.empty else "—")

        if not MATPLOTLIB_AVAILABLE: return
        P = ["#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6","#DC2626","#0891B2","#65A30D","#EA580C","#7C3AED"]

        def _fin(fig, canvas):
            try: fig.tight_layout(rect=[0,0,1,0.94])
            except: pass
            canvas.draw()

        # Chart 1: Monthly Consumption by Energy Type (stacked bar)
        self.ea_ax1.clear()
        grp = df.groupby(["month_num","month","energy_type"])["value"].sum().reset_index().sort_values("month_num")
        m_pairs = grp[["month_num","month"]].drop_duplicates().sort_values("month_num")
        months_s = m_pairs["month"].tolist()
        types = sorted(grp["energy_type"].unique())
        x = list(range(len(months_s))); bottom = [0.0]*len(months_s)
        for i,et in enumerate(types):
            vals = [float(grp[(grp["month"]==m)&(grp["energy_type"]==et)]["value"].sum()) for m in months_s]
            self.ea_ax1.bar(x, vals, bottom=bottom, label=et, color=P[i%len(P)], alpha=0.9, width=0.65, edgecolor="white", linewidth=0.5)
            bottom = [b+v for b,v in zip(bottom,vals)]
        self.ea_ax1.set_xticks(x); self.ea_ax1.set_xticklabels(months_s, rotation=35, ha="right", fontsize=9)
        self._ax_style_e(self.ea_ax1, "Monthly Energy Consumption by Type", "Month", "Value")
        if types: self.ea_ax1.legend(fontsize=8, framealpha=0.85, loc="upper right", edgecolor=BORDER_COLOR)
        _fin(self.ea_fig1, self.ea_fig1_canvas)

        # Chart 2: GJ by Unit (horizontal bar)
        self.ea_ax2.clear()
        ug = df.groupby("unit")["value_gj"].sum().sort_values(ascending=True)
        if not ug.empty:
            cols2 = [P[i%len(P)] for i in range(len(ug))]
            bars = self.ea_ax2.barh(ug.index.tolist(), ug.values.tolist(), color=cols2, alpha=0.9, height=0.55, edgecolor="white")
            mx = ug.max()
            for bar,v in zip(bars,ug.values):
                if v <= 0: continue
                self.ea_ax2.text(bar.get_width()+mx*0.015, bar.get_y()+bar.get_height()/2, f"{v:,.4f} GJ", va="center", ha="left", fontsize=9, color="#334155", fontweight="600")
            self.ea_ax2.set_xlim(0, max(mx*1.22, 1e-9))
        self._ax_style_e(self.ea_ax2, "Total Energy (GJ) by Company Unit", ylabel=""); self.ea_ax2.set_xlabel("GJ", fontsize=9, color="#64748B")
        _fin(self.ea_fig2, self.ea_fig2_canvas)

        # Chart 3: Pie by Energy Type
        self.ea_ax3.clear()
        tg = df.groupby("energy_type")["value_gj"].sum()
        if not tg.empty:
            if tg.sum() > 0:
                self.ea_ax3.pie(tg.values, labels=tg.index.tolist(), autopct="%1.1f%%", colors=[P[i%len(P)] for i in range(len(tg))], startangle=90, pctdistance=0.82, wedgeprops={"edgecolor":"white","linewidth":1.5})
        self.ea_ax3.set_title("Energy Share by Type (GJ)", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        _fin(self.ea_fig3, self.ea_fig3_canvas)

        # Chart 4: Yearly trend (line)
        self.ea_ax4.clear()
        yg = df.groupby("year")["value_gj"].sum().reset_index().sort_values("year")
        if not yg.empty:
            x4 = list(range(len(yg)))
            self.ea_ax4.plot(x4, yg["value_gj"].tolist(), marker="o", linewidth=2.5, markersize=8, color=P[0], markerfacecolor="white", markeredgewidth=2.5)
            self.ea_ax4.fill_between(x4, yg["value_gj"].tolist(), alpha=0.1, color=P[0])
            for xi,v in zip(x4, yg["value_gj"].tolist()):
                self.ea_ax4.annotate(f"{v:,.2f}", (xi,v), textcoords="offset points", xytext=(0,10), ha="center", fontsize=9, color=P[0], fontweight="bold")
            self.ea_ax4.set_xticks(x4); self.ea_ax4.set_xticklabels(yg["year"].tolist(), fontsize=10)
        self._ax_style_e(self.ea_ax4, "Annual Energy Trend (GJ)", "Year", "GJ")
        _fin(self.ea_fig4, self.ea_fig4_canvas)

        # Chart 5: GJ by Category grouped by year
        self.ea_ax5.clear()
        pg = df.groupby(["year","category"])["value_gj"].sum().reset_index()
        years5 = sorted(pg["year"].unique()); cats5 = sorted(pg["category"].unique())
        n_c = max(len(cats5),1); w5 = min(0.7/n_c, 0.3); x5 = list(range(len(years5)))
        for si,cat5 in enumerate(cats5):
            vals = [float(pg[(pg["year"]==y)&(pg["category"]==cat5)]["value_gj"].sum()) if not pg[(pg["year"]==y)&(pg["category"]==cat5)].empty else 0.0 for y in years5]
            offset = (si - n_c/2 + 0.5)*w5
            self.ea_ax5.bar([xi+offset for xi in x5], vals, width=w5*0.9, label=cat5, color=P[si%len(P)], alpha=0.9, edgecolor="white")
        self.ea_ax5.set_xticks(x5); self.ea_ax5.set_xticklabels(years5, fontsize=10)
        self._ax_style_e(self.ea_ax5, "Annual GJ by Category (Facility vs Vehicle)", "Year", "GJ")
        if cats5: self.ea_ax5.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.ea_fig5, self.ea_fig5_canvas)

    def _on_energy_tab_changed(self, index):
        if index == 2:
            self._refresh_energy_analysis()

    def about_to_show(self):
        self.refresh_view()
        self.populate_vehicles()
        role = getattr(self.controller, "user_role", "Employee")
        is_admin = (role == "Admin")
        self.edit_btn.setVisible(is_admin)
        self.delete_btn.setVisible(is_admin)
        self.imp_btn.setVisible(is_admin)


# ─────────────────────────────────────────────────────────────
# WASTE PAGE
# ─────────────────────────────────────────────────────────────
class WastePage(QWidget):
    """
    Waste data entry and reporting page.
    Tracks Non-Hazardous and Hazardous waste types (all in kg).
    """
 
    # ── Waste master data ──────────────────────────────────────
    WASTE_DATA = {
        "Non-Hazardous Waste": [
            "Fabric",
            "100% Cotton",
            "Paper",
            "Cartons",
            "Plastic/Polybag",
            "Metal Scrap",
            "Food/Organic",
            "STP Sludge",
        ],
        "Hazardous Waste": [
            "ETP Sludge",
            "Used Oil",
            "Empty Chemical Cans",
            "Sharp Tools/ Needles",
            "Tube Lights/ CFL",
            "Battery",
            "E-waste",
        ],
    }
 
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.entry_rows = []   # list of dicts per waste-type row
 
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
 
        hdr = GradientHeader("Waste", "Non-hazardous & hazardous waste tracking")
        hdr.setFixedHeight(80)
        lay.addWidget(hdr)
 
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, stretch=1)
 
        # ── TAB 1 – Data Entry ──────────────────────────────────
        self.entry_sc = QScrollArea()
        self.entry_sc.setWidgetResizable(True)
        self.entry_sc.setFrameShape(QFrame.Shape.NoFrame)
        self.entry_sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.entry_sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tabs.addTab(self.entry_sc, "📝  Data Entry")
 
        self.entry_w = QWidget()
        self.entry_w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sc_lay = QVBoxLayout(self.entry_w)
        sc_lay.setContentsMargins(24, 24, 24, 24)
        sc_lay.setSpacing(20)
        self.entry_sc.setWidget(self.entry_w)
 
        # ── Selection Header Card (Unit | Month | Year | Date) ──
        _cap = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;"
        self.sel_card = create_card()
        sc_lay.addWidget(self.sel_card)
        sel_g = QGridLayout(self.sel_card)
        sel_g.setContentsMargins(20, 14, 20, 14)
        sel_g.setHorizontalSpacing(16)
        sel_g.setVerticalSpacing(6)
 
        for col, txt in enumerate(["COMPANY UNIT", "MONTH", "YEAR", "DATE"]):
            lb = QLabel(txt, self.sel_card)
            lb.setStyleSheet(_cap)
            sel_g.addWidget(lb, 0, col)
 
        self.unit_sel = QComboBox(self.sel_card)
        self.unit_sel.addItems(system_config["units"])
        self.unit_sel.setFixedHeight(42)
        sel_g.addWidget(self.unit_sel, 1, 0)
 
        self.mon_sel = QComboBox(self.sel_card)
        self.mon_sel.addItems(MONTH_NAMES)
        self.mon_sel.setCurrentIndex(datetime.now().month - 1)
        self.mon_sel.setFixedHeight(42)
        sel_g.addWidget(self.mon_sel, 1, 1)
 
        self.year_sel = QComboBox(self.sel_card)
        self.year_sel.addItems([str(y) for y in range(2020, 2032)])
        self.year_sel.setCurrentText(str(datetime.now().year))
        self.year_sel.setFixedHeight(42)
        sel_g.addWidget(self.year_sel, 1, 2)
 
        self.date_sel = QDateEdit(self.sel_card)
        self.date_sel.setCalendarPopup(True)
        self.date_sel.setDate(QDate.currentDate())
        self.date_sel.setFixedHeight(42)
        sel_g.addWidget(self.date_sel, 1, 3)
 
        for c in range(4):
            sel_g.setColumnStretch(c, 1)
 
        # ── Waste Input Table Card ──────────────────────────────
        self.form_card = create_card()
        sc_lay.addWidget(self.form_card)
        f_lay = QVBoxLayout(self.form_card)
        f_lay.setContentsMargins(24, 20, 24, 20)
        f_lay.setSpacing(16)
        f_lay.addWidget(make_section_label("Waste inventory — Non-Hazardous & Hazardous"))
 
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)
 
        # Column headers
        columns = ["Category", "Type", "Unit", "Quantity (kg)", "Remarks", "Evidence / Document"]
        for ci, h in enumerate(columns):
            hl = make_label_header(h)
            hl.setMinimumHeight(26)
            grid.addWidget(hl, 0, ci)
 
        sep = QFrame(self.form_card)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{BORDER_COLOR};")
        grid.addWidget(sep, 1, 0, 1, 6)
 
        # Category colours
        CAT_COLORS = {
            "Non-Hazardous Waste": "#059669",   # green
            "Hazardous Waste":     "#DC2626",   # red
        }
 
        grid_row = 2
        for category, types in self.WASTE_DATA.items():
            cat_color = CAT_COLORS.get(category, TEXT_PRIMARY)
            first_in_cat = True
 
            for type_name in types:
                # Category label – shown only on the first row of each category
                if first_in_cat:
                    cat_lbl = QLabel(category, self.form_card)
                    cat_lbl.setStyleSheet(
                        f"font-weight:700;color:{cat_color};font-size:12px;"
                        f"padding:2px 6px;border-radius:4px;"
                        f"background:{'#D1FAE5' if 'Non' in category else '#FEE2E2'};"
                    )
                    cat_lbl.setWordWrap(True)
                    cat_lbl.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
                    grid.addWidget(cat_lbl, grid_row, 0)
                    first_in_cat = False
                else:
                    # Empty spacer so the grid column stays occupied
                    empty = QLabel("", self.form_card)
                    grid.addWidget(empty, grid_row, 0)
 
                # Type label
                type_lbl = QLabel(type_name, self.form_card)
                type_lbl.setStyleSheet(f"font-weight:600;color:{TEXT_PRIMARY};font-size:13px;")
                grid.addWidget(type_lbl, grid_row, 1)
 
                # Unit label (always kg)
                unit_lbl = QLabel("kg", self.form_card)
                unit_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:12px;")
                grid.addWidget(unit_lbl, grid_row, 2)
 
                # Quantity input
                val_edit = NumericLineEdit(val="", parent=self.form_card)
                val_edit.setPlaceholderText("0.00")
                val_edit.setMinimumSize(110, 42)
                grid.addWidget(val_edit, grid_row, 3)
 
                # Remarks input
                rem_edit = QLineEdit(self.form_card)
                rem_edit.setPlaceholderText("Notes…")
                rem_edit.setMinimumSize(120, 42)
                grid.addWidget(rem_edit, grid_row, 4)
 
                # Upload button + filename label
                doc_lbl_w = QLabel("No file", self.form_card)
                doc_lbl_w.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
                doc_lbl_w.setMinimumWidth(80)
 
                up_btn = QPushButton("📎 Upload", self.form_card)
                up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                up_btn.setMinimumSize(90, 38)
                up_btn.setStyleSheet(self._upload_btn_style())
 
                doc_widget = QWidget(self.form_card)
                doc_widget.setMinimumWidth(200)
                dw_lay = QHBoxLayout(doc_widget)
                dw_lay.setContentsMargins(0, 0, 0, 0)
                dw_lay.setSpacing(8)
                dw_lay.addWidget(up_btn)
                dw_lay.addWidget(doc_lbl_w, stretch=1)
                grid.addWidget(doc_widget, grid_row, 5)
                grid.setRowMinimumHeight(grid_row, 52)
 
                row_idx = len(self.entry_rows)
 
                def _make_upload(dl_lbl, ridx, rstore):
                    def _upload(_checked):
                        fp, _ = QFileDialog.getOpenFileName(
                            self, "Upload Document", "", "All Files (*.*)"
                        )
                        if fp:
                            u  = self.unit_sel.currentText()
                            dt = self.date_sel.date().toString("yyyy-MM-dd")
                            saved = doc_manager.save_document(
                                fp, u, dt, "Waste", rstore[ridx]["type"],
                                getattr(self.controller, "current_user", "")
                            )
                            rstore[ridx]["doc_path"] = saved
                            dl_lbl.setText(os.path.basename(saved))
                            dl_lbl.setStyleSheet(
                                f"color:{SUCCESS};font-weight:700;font-size:11px;"
                            )
                    return _upload
 
                up_btn.clicked.connect(_make_upload(doc_lbl_w, row_idx, self.entry_rows))
 
                self.entry_rows.append({
                    "category": category,
                    "type":     type_name,
                    "unit":     "kg",
                    "val_widget": val_edit,
                    "rem_widget": rem_edit,
                    "doc_path":   "",
                    "doc_lbl":    doc_lbl_w,
                })
 
                grid_row += 1
 
        # Column stretches
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 2)
        grid.setColumnMinimumWidth(2, 40)
        grid.setColumnStretch(3, 2)
        grid.setColumnStretch(4, 3)
        grid.setColumnStretch(5, 2)
        f_lay.addLayout(grid)
 
        # ── Action Buttons ──────────────────────────────────────
        self.btn_card = QWidget(self.entry_w)
        btn_lay = QHBoxLayout(self.btn_card)
        btn_lay.setContentsMargins(0, 8, 0, 8)
        btn_lay.setSpacing(12)
 
        save_btn = make_btn("✅  Save Waste Data", SUCCESS, SUCCESS_HOVER)
        save_btn.setMinimumHeight(44)
        save_btn.setMinimumWidth(200)
        save_btn.clicked.connect(self.submit_waste)
 
        clr_btn = QPushButton("🗑  Clear All")
        clr_btn.setMinimumHeight(44)
        clr_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {WARNING};
                border: 1.5px solid {WARNING}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{ background: #FEF3C7; }}
        """)
        clr_btn.clicked.connect(self.clear_all_fields)
 
        home_btn = QPushButton("← Home")
        home_btn.setMinimumHeight(44)
        home_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {TEXT_SECONDARY};
                border: 1.5px solid {BORDER_COLOR}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{
                background: {PRIMARY_LIGHT}; color: {PRIMARY};
                border-color: {PRIMARY};
            }}
        """)
        home_btn.clicked.connect(lambda: self.controller.show_frame("HomePage"))
 
        btn_lay.addWidget(save_btn)
        btn_lay.addWidget(clr_btn)
        btn_lay.addWidget(home_btn)
        btn_lay.addStretch()
        sc_lay.addWidget(self.btn_card)
        sc_lay.addStretch()
 
        # ── TAB 2 – Data View ──────────────────────────────────
        self.view_tab = QWidget()
        self.tabs.addTab(self.view_tab, "📊  Data View")
        self._build_view()

        # ── TAB 3 – Analysis ───────────────────────────────────
        self.analysis_tab = QWidget()
        self.tabs.addTab(self.analysis_tab, "📈  Analysis")
        self._build_waste_analysis()
 
    # ── Helpers ────────────────────────────────────────────────
 
    @staticmethod
    def _upload_btn_style():
        return (
            f"QPushButton{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:6px;font-size:11px;font-weight:700;color:{TEXT_SECONDARY};"
            f"padding:0 10px;}}"
            f"QPushButton:hover{{background:{PRIMARY_LIGHT};border-color:{PRIMARY};"
            f"color:{PRIMARY};}}"
        )
 
    def _all_types(self):
        """Flat list of all waste types across all categories."""
        return [t for types in self.WASTE_DATA.values() for t in types]
 
    # ── Data View builder ──────────────────────────────────────
 
    def _build_view(self):
        if self.view_tab.layout():
            return
        lay = QVBoxLayout(self.view_tab)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)
 
        # Filters card
        filter_box = create_card()
        f_main = QVBoxLayout(filter_box)
        f_main.setContentsMargins(16, 12, 16, 12)
        f_main.setSpacing(10)
 
        _lbl_s = (
            f"color:{TEXT_MUTED};font-size:9px;font-weight:700;"
            f"letter-spacing:0.8px;border:none;"
        )
 
        def _col(label, widget):
            vb = QVBoxLayout(); vb.setSpacing(4)
            lb = QLabel(label.upper()); lb.setStyleSheet(_lbl_s)
            vb.addWidget(lb); vb.addWidget(widget)
            return vb
 
        fl = QHBoxLayout(); fl.setSpacing(14)
 
        self.v_unit = QComboBox()
        self.v_unit.addItems(["All"] + system_config["units"])
 
        self.v_cat = QComboBox()
        self.v_cat.addItems(["All"] + list(self.WASTE_DATA.keys()))
        self.v_cat.currentIndexChanged.connect(self._on_cat_changed)
 
        self.v_type = QComboBox()
        self.v_type.addItems(["All"] + self._all_types())
 
        self.v_s_mon = QComboBox()
        self.v_s_mon.addItems(MONTH_NAMES)
        self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_mon.setFixedHeight(42)

        self.v_s_year = QComboBox()
        self.v_s_year.addItems([str(y) for y in range(2020, 2032)])
        self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_s_year.setFixedHeight(42)

        self.v_e_mon = QComboBox()
        self.v_e_mon.addItems(MONTH_NAMES)
        self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_mon.setFixedHeight(42)

        self.v_e_year = QComboBox()
        self.v_e_year.addItems([str(y) for y in range(2020, 2032)])
        self.v_e_year.setCurrentText(str(datetime.now().year))
        self.v_e_year.setFixedHeight(42)
 
        fl.addLayout(_col("Unit",       self.v_unit))
        fl.addLayout(_col("Category",   self.v_cat))
        fl.addLayout(_col("Type",       self.v_type))
        fl.addLayout(_col("Start Month", self.v_s_mon))
        fl.addLayout(_col("Start Year",  self.v_s_year))
        fl.addLayout(_col("End Month",   self.v_e_mon))
        fl.addLayout(_col("End Year",    self.v_e_year))
        fl.addStretch()
        f_main.addLayout(fl)
 
        bl = QHBoxLayout(); bl.setSpacing(14)
 
        apply_btn = QPushButton("Apply Filter")
        apply_btn.setMinimumHeight(40)
        apply_btn.setObjectName("AccentBtn")
        apply_btn.clicked.connect(self.refresh_view)
        bl.addWidget(apply_btn)
 
        clr_btn = QPushButton("Clear Filter")
        clr_btn.setMinimumHeight(40)
        clr_btn.clicked.connect(self.clear_view_filters)
        bl.addWidget(clr_btn)
 
        self.edit_btn = QPushButton("Edit Entry")
        self.edit_btn.setMinimumHeight(40)
        self.edit_btn.clicked.connect(self.edit_entry)
        bl.addWidget(self.edit_btn)
 
        self.delete_btn = QPushButton("Delete Entry")
        self.delete_btn.setMinimumHeight(40)
        self.delete_btn.setStyleSheet(f"color:{DANGER};")
        self.delete_btn.clicked.connect(self.delete_entry)
        bl.addWidget(self.delete_btn)
 
        exp_btn = QPushButton("Export")
        exp_btn.setMinimumHeight(40)
        exp_btn.clicked.connect(self.export_data)
        bl.addWidget(exp_btn)
 
        self.w_imp_btn = QPushButton("📥 Import Excel")
        self.w_imp_btn.setMinimumHeight(40)
        self.w_imp_btn.setObjectName("AccentBtn")
        self.w_imp_btn.clicked.connect(self.import_waste_excel)
        bl.addWidget(self.w_imp_btn)
 
        bl.addStretch()
        f_main.addLayout(bl)
        lay.addWidget(filter_box)
 
        # KPI row
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(15)
        self.kpi_non_haz = StatCard("Non-Hazardous Total (kg)", "0.00", SUCCESS)
        self.kpi_non_haz.setFixedSize(240, 90)
        self.kpi_haz     = StatCard("Hazardous Total (kg)", "0.00", DANGER)
        self.kpi_haz.setFixedSize(240, 90)
        self.kpi_total   = StatCard("Grand Total (kg)", "0.00", PRIMARY)
        self.kpi_total.setFixedSize(240, 90)
        for kpi in (self.kpi_non_haz, self.kpi_haz, self.kpi_total):
            kpi_row.addWidget(kpi)
        kpi_row.addStretch()
        lay.addLayout(kpi_row)
 
        # Results table
        cols = [
            "Unit", "Month", "Year", "Date",
            "Category", "Type", "Unit (kg)", "Quantity (kg)",
            "Remarks", "Document", "Email", "ID",
        ]
        self.view_table = QTableWidget(0, len(cols))
        self.view_table.setHorizontalHeaderLabels(cols)
        self.view_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.view_table.setAlternatingRowColors(True)
        self.view_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view_table.cellDoubleClicked.connect(
            lambda r, c: open_file(
                self.view_table.item(r, 9).data(Qt.ItemDataRole.UserRole)
            ) if c == 9 else None
        )
        lay.addWidget(self.view_table, stretch=1)
 
    def _on_cat_changed(self):
        """Update the Type combo when Category filter changes."""
        cat = self.v_cat.currentText()
        self.v_type.blockSignals(True)
        self.v_type.clear()
        if cat == "All":
            self.v_type.addItems(["All"] + self._all_types())
        else:
            self.v_type.addItems(["All"] + self.WASTE_DATA.get(cat, []))
        self.v_type.blockSignals(False)
 
    # ── Data Entry actions ─────────────────────────────────────
 
    def submit_waste(self):
        email = getattr(self.controller, "current_user", "")
        unit  = self.unit_sel.currentText()
        mon   = self.mon_sel.currentText()
        year  = self.year_sel.currentText()
        date  = self.date_sel.date().toString("yyyy-MM-dd")
 
        recs = []
        for r in self.entry_rows:
            val_txt = r["val_widget"].text().strip()
            if not val_txt or float(val_txt or 0) == 0:
                continue
            recs.append((
                email, date, mon, year, unit,
                r["category"], r["type"], r["unit"],
                float(val_txt),
                r["rem_widget"].text().strip(),
                r["doc_path"],
            ))
 
        if not recs:
            QMessageBox.warning(
                self, "No Data",
                "Please enter at least one quantity before saving."
            )
            return
 
        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            cur.executemany(
                """INSERT INTO waste_records
                   (email, entry_date, month, year, company_unit,
                    category, type, unit, quantity,
                    remarks, document, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,GETDATE())""",
                recs,
            )
            conn.commit()
            conn.close()
            QMessageBox.information(
                self, "Success",
                f"{len(recs)} record(s) saved successfully."
            )
            self.clear_all_fields()
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Save failed:\n{e}")
 
    def clear_all_fields(self):
        for r in self.entry_rows:
            r["val_widget"].clear()
            r["rem_widget"].clear()
            r["doc_path"] = ""
            r["doc_lbl"].setText("No file")
            r["doc_lbl"].setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
 
    # ── Data View actions ──────────────────────────────────────
 
    def refresh_view(self):
        u         = self.v_unit.currentText()
        cat_filt  = self.v_cat.currentText()
        type_filt = self.v_type.currentText()
        sm        = self.v_s_mon.currentText(); sy = self.v_s_year.currentText()
        em        = self.v_e_mon.currentText(); ey = self.v_e_year.currentText()
 
        start_month_idx = MONTH_NAMES.index(sm) + 1
        end_month_idx = MONTH_NAMES.index(em) + 1
        
        valid_ym_conds = []
        par = []
        sy_int, ey_int = int(sy), int(ey)
        for y in range(sy_int, ey_int + 1):
            start_m = start_month_idx if y == sy_int else 1
            end_m = end_month_idx if y == ey_int else 12
            if sy_int == ey_int:
                start_m = start_month_idx
                end_m = end_month_idx
            
            for m in range(start_m, end_m + 1):
                m_prefix = MONTH_NAMES[m-1][:3] + "%"
                valid_ym_conds.append("([month] LIKE ? AND [year]=?)")
                par.extend([m_prefix, str(y)])
        
        cond = []
        if valid_ym_conds:
            cond.append(f"({' OR '.join(valid_ym_conds)})")
        else:
            cond.append("1=0")
 
        if u != "All":
            cond.append("company_unit = ?"); par.append(u)
        if cat_filt != "All":
            cond.append("category = ?");     par.append(cat_filt)
        if type_filt != "All":
            cond.append("type = ?");         par.append(type_filt)
 
        where = "WHERE " + " AND ".join(cond)
 
        try:
            conn = get_db_connection()
            if not conn:
                return
            cur = conn.cursor()
            cur.execute(
                f"""SELECT company_unit, month, year, entry_date,
                           category, type, unit, quantity,
                           ISNULL(remarks,''), ISNULL(document,''), email, id
                     FROM waste_records {where}
                     ORDER BY entry_date DESC""",
                par,
            )
            rows = cur.fetchall()
            conn.close()
 
            self.view_table.setRowCount(0)
            non_haz_total = 0.0
            haz_total     = 0.0
 
            for ri, r in enumerate(rows):
                self.view_table.insertRow(ri)
                qty = float(r[7] or 0)
                cat = str(r[4] or "")
                if "Non" in cat:
                    non_haz_total += qty
                else:
                    haz_total += qty
 
                display = [
                    r[0],                                                       # Unit
                    r[1],                                                       # Month
                    r[2],                                                       # Year
                    r[3].strftime("%Y-%m-%d") if hasattr(r[3], "strftime") else str(r[3]),
                    cat,                                                        # Category
                    str(r[5] or ""),                                            # Type
                    str(r[6] or "kg"),                                          # Unit col
                    f"{qty:.2f}",                                               # Quantity
                    str(r[8]),                                                  # Remarks
                    str(r[9]),                                                  # Document
                    str(r[10]),                                                 # Email
                    str(r[11]),                                                 # ID
                ]
 
                for ci, v in enumerate(display):
                    txt = str(v) if v is not None else ""
                    full_path = ""
                    if ci == 9:                                                 # Document col
                        full_path = txt
                        txt = os.path.basename(txt) if txt else ""
                    item = QTableWidgetItem(txt)
                    if ci == 9 and txt:
                        item.setData(Qt.ItemDataRole.UserRole, full_path)
                        item.setForeground(QColor(PRIMARY))
                    # Colour-code category column
                    if ci == 4:
                        item.setForeground(
                            QColor(SUCCESS) if "Non" in txt else QColor(DANGER)
                        )
                    self.view_table.setItem(ri, ci, item)
 
            grand_total = non_haz_total + haz_total
            self.kpi_non_haz.set_value(f"{non_haz_total:,.2f}")
            self.kpi_haz.set_value(f"{haz_total:,.2f}")
            self.kpi_total.set_value(f"{grand_total:,.2f}")
 
        except Exception as exc:
            QMessageBox.critical(
                self, "Error", f"Database error in refresh_view:\n{exc}"
            )
 
    def clear_view_filters(self):
        self.v_unit.setCurrentIndex(0)
        self.v_cat.setCurrentIndex(0)
        self.v_type.setCurrentIndex(0)
        self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_year.setCurrentText(str(datetime.now().year))
        self.refresh_view()
 
    def delete_entry(self):
        r = self.view_table.currentRow()
        if r < 0:
            return
        rid = self.view_table.item(r, 11).text()
        if (
            QMessageBox.question(self, "Confirm", "Delete this record?")
            == QMessageBox.StandardButton.Yes
        ):
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("DELETE FROM waste_records WHERE id=?", (rid,))
                conn.commit(); conn.close(); self.refresh_view()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))
 
    def edit_entry(self):
        r = self.view_table.currentRow()
        if r < 0:
            return
        dlg = QDialog(self); dlg.setWindowTitle("Edit Waste Record")
        gl = QGridLayout(dlg)
        gl.setContentsMargins(20, 20, 20, 20); gl.setSpacing(12)
        inputs = {}
        fields = [
            ("Company Unit",  0),
            ("Category",      4),
            ("Type",          5),
            ("Quantity (kg)", 7),
            ("Remarks",       8),
        ]
        for i, (label, col) in enumerate(fields):
            gl.addWidget(QLabel(label), i, 0)
            inp = QLineEdit(self.view_table.item(r, col).text())
            gl.addWidget(inp, i, 1); inputs[label] = inp
 
        btn = QPushButton("Save Changes")
        gl.addWidget(btn, len(fields), 0, 1, 2)
 
        def _save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute(
                    """UPDATE waste_records
                       SET company_unit=?, category=?, type=?, quantity=?, remarks=?
                       WHERE id=?""",
                    (
                        inputs["Company Unit"].text(),
                        inputs["Category"].text(),
                        inputs["Type"].text(),
                        float(inputs["Quantity (kg)"].text() or 0),
                        inputs["Remarks"].text(),
                        self.view_table.item(r, 11).text(),
                    ),
                )
                conn.commit(); conn.close(); dlg.accept(); self.refresh_view()
            except Exception as exc:
                QMessageBox.critical(dlg, "Error", str(exc))
 
        btn.clicked.connect(_save); dlg.exec()
 
    def export_data(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export Data", "", "Excel (*.xlsx)")
        if not p:
            return
        nc = self.view_table.columnCount()
        data = [
            [self.view_table.item(i, j).text() for j in range(nc)]
            for i in range(self.view_table.rowCount())
        ]
        headers = [
            "Unit", "Month", "Year", "Date",
            "Category", "Type", "Unit (kg)", "Quantity (kg)",
            "Remarks", "Document", "Email", "ID",
        ]
        pd.DataFrame(data, columns=headers).to_excel(p, index=False)
        QMessageBox.information(self, "Done", "Data exported successfully.")
 
    def import_waste_excel(self):
        """
        Import waste records from an Excel file.
 
        Minimum required columns:
            month | year | company_unit | category | type | quantity
 
        Optional columns:
            entry_date | unit | remarks | document
 
        category values: Non-Hazardous Waste | Hazardous Waste
        type values:     (any waste type from WASTE_DATA)
        """
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Waste Data from Excel", "",
            "Excel Files (*.xlsx *.xls)",
        )
        if not path:
            return
 
        try:
            df = pd.read_excel(path)
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Could not read file:\n{e}")
            return
 
        if df.empty:
            QMessageBox.warning(self, "Empty File", "The selected file contains no data.")
            return
 
        df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
 
        required = {"company_unit", "month", "year", "category", "type", "quantity"}
        missing = required - set(df.columns)
        if missing:
            QMessageBox.warning(
                self, "Missing Columns",
                f"The file is missing required columns:\n  {', '.join(sorted(missing))}\n\n"
                "Required: month, year, company_unit, category, type, quantity\n\n"
                "Optional: entry_date, unit, remarks, document\n\n"
                "category: Non-Hazardous Waste | Hazardous Waste",
            )
            return
 
        def _safe_str(val, default=""):
            if val is None: return default
            s = str(val).strip()
            return default if s.lower() in ("nan", "none", "null", "") else s
 
        def _safe_float(val, default=0.0):
            try:
                if val is None or (isinstance(val, float) and pd.isna(val)):
                    return default
                return float(val)
            except (ValueError, TypeError):
                return default
 
        email = getattr(self.controller, "current_user", "")
        rows, errors = [], []
 
        for idx, row in df.iterrows():
            try:
                raw_date = row.get("entry_date", None)
                if raw_date is None or (isinstance(raw_date, float) and pd.isna(raw_date)):
                    entry_date = datetime.now().strftime("%Y-%m-%d")
                elif hasattr(raw_date, "strftime"):
                    entry_date = raw_date.strftime("%Y-%m-%d")
                else:
                    s = str(raw_date).strip()
                    entry_date = s[:10] if s and s.lower() not in ("nan", "none", "null") \
                                 else datetime.now().strftime("%Y-%m-%d")
 
                month        = _safe_str(row.get("month", ""))
                year         = _safe_str(row.get("year", ""))
                company_unit = _safe_str(row.get("company_unit", ""))
                category     = _safe_str(row.get("category", ""))
                row_type     = _safe_str(row.get("type", ""))
                unit         = _safe_str(row.get("unit", ""), default="kg")
                remarks      = _safe_str(row.get("remarks", ""), default="")
                document     = _safe_str(row.get("document", ""), default="")
                quantity     = float(_safe_float(row.get("quantity", 0.0)))
 
                rows.append((
                    email, entry_date, month, year, company_unit,
                    category, row_type, unit, quantity, remarks, document,
                ))
            except Exception as e:
                errors.append(f"Row {idx + 2}: {e}")
 
        if not rows:
            QMessageBox.warning(self, "No Data", "No valid rows found to import.")
            return
 
        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            failed = []
            for i, r in enumerate(rows):
                try:
                    cur.execute(
                        """INSERT INTO waste_records
                           (email, entry_date, month, year, company_unit,
                            category, type, unit, quantity,
                            remarks, document, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,GETDATE())""",
                        r,
                    )
                except Exception as row_err:
                    failed.append(f"Row {i + 1}: {row_err}")
            conn.commit()
            conn.close()
 
            imported = len(rows) - len(failed)
            msg = f"✅  Imported {imported} of {len(rows)} record(s) successfully."
            if failed:
                msg += f"\n\n⚠️  {len(failed)} row(s) failed:\n" + "\n".join(failed[:10])
            if errors:
                msg += f"\n\n⚠️  {len(errors)} row(s) skipped:\n" + "\n".join(errors[:10])
            QMessageBox.information(self, "Import Complete", msg)
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Database error:\n{e}")
 
    def _on_waste_tab_changed(self, index):
        if index == 2:
            self._refresh_waste_analysis()

    def about_to_show(self):
        self.refresh_view()
        is_admin = (getattr(self.controller, "user_role", "") == "Admin")
        self.edit_btn.setVisible(is_admin)
        self.delete_btn.setVisible(is_admin)
        self.w_imp_btn.setVisible(is_admin)

    def _build_waste_analysis(self):
        """Dashboard analysis tab for Waste page."""
        if self.analysis_tab.layout():
            return
        from PyQt6.QtCore import QEvent as _QEvent

        class _WF(QWidget):
            def __init__(self, sa): super().__init__(); self._sa = sa
            def eventFilter(self, obj, event):
                if event.type() == _QEvent.Type.Wheel:
                    self._sa.verticalScrollBar().setValue(self._sa.verticalScrollBar().value() - event.angleDelta().y())
                    return True
                return False

        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        self._wa_wf = _WF(scroll); scroll.viewport().installEventFilter(self._wa_wf)
        root = QVBoxLayout(self.analysis_tab); root.setContentsMargins(0,0,0,0); root.addWidget(scroll)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(16,16,16,16); bl.setSpacing(14)
        scroll.setWidget(body)

        # ── Filter bar ──
        fc = create_card(); fl = QHBoxLayout(fc); fl.setContentsMargins(16,10,16,10); fl.setSpacing(14)
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        def _col(lbl, w):
            vb = QVBoxLayout(); vb.setSpacing(3); lb = QLabel(lbl.upper()); lb.setStyleSheet(_s)
            vb.addWidget(lb); vb.addWidget(w); fl.addLayout(vb)
        self.wa_unit = QComboBox(); self.wa_unit.addItems(["All"] + system_config["units"])
        self.wa_cat  = QComboBox(); self.wa_cat.addItems(["All","Non-Hazardous Waste","Hazardous Waste"])
        self.wa_year = QComboBox(); self.wa_year.addItems(["All"]+[str(y) for y in range(2020,2032)])
        _col("Unit", self.wa_unit); _col("Category", self.wa_cat); _col("Year", self.wa_year)
        upd_btn = QPushButton("🔄  Update"); upd_btn.setMinimumHeight(40); upd_btn.setObjectName("AccentBtn")
        upd_btn.clicked.connect(self._refresh_waste_analysis); fl.addWidget(upd_btn)
        rst_btn = QPushButton("Reset"); rst_btn.setMinimumHeight(40)
        rst_btn.clicked.connect(lambda: [w.setCurrentIndex(0) for w in (self.wa_unit,self.wa_cat,self.wa_year)] or self._refresh_waste_analysis())
        fl.addWidget(rst_btn); fl.addStretch(); bl.addWidget(fc)

        P = ["#2563EB","#DC2626","#059669","#D97706","#8B5CF6","#0EA5E9","#0891B2","#65A30D","#EA580C"]
        def _mkpi(lbl, sub, color):
            c = QFrame(); c.setStyleSheet(f"QFrame{{background:{CARD_COLOR};border-radius:{CARD_RADIUS};border:1.5px solid {BORDER_COLOR};}}")
            c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed); c.setFixedHeight(100)
            vl = QVBoxLayout(c); vl.setContentsMargins(16,12,16,12); vl.setSpacing(2)
            bar = QFrame(); bar.setFixedHeight(4); bar.setStyleSheet(f"background:{color};border-radius:2px;border:none;"); vl.addWidget(bar)
            val = QLabel("—"); val.setFont(QFont(FONT_FAMILY,17,QFont.Weight.Bold)); val.setStyleSheet(f"color:{color};border:none;")
            nm  = QLabel(lbl); nm.setFont(QFont(FONT_FAMILY,9,QFont.Weight.Bold)); nm.setStyleSheet(f"color:{TEXT_MUTED};border:none;")
            sb  = QLabel(sub); sb.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;border:none;")
            vl.addWidget(val); vl.addWidget(nm); vl.addWidget(sb); return c, val

        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)
        self._wa_kpi_total,   self._wa_kv_total   = _mkpi("TOTAL WASTE (kg)",       "All categories",         P[0])
        self._wa_kpi_nonhaz,  self._wa_kv_nonhaz  = _mkpi("NON-HAZARDOUS (kg)",     "Non-hazardous waste",    P[2])
        self._wa_kpi_haz,     self._wa_kv_haz     = _mkpi("HAZARDOUS (kg)",         "Hazardous waste",        P[1])
        self._wa_kpi_topunit, self._wa_kv_topunit = _mkpi("TOP UNIT",               "Highest generator",      P[4])
        self._wa_kpi_toptype, self._wa_kv_toptype = _mkpi("TOP WASTE TYPE",         "Most generated",         P[3])
        for c in (self._wa_kpi_total, self._wa_kpi_nonhaz, self._wa_kpi_haz, self._wa_kpi_topunit, self._wa_kpi_toptype):
            kpi_row.addWidget(c)
        bl.addLayout(kpi_row)

        if MATPLOTLIB_AVAILABLE:
            self._wa_chart_tabs = QTabWidget()
            for title, fn, an in [
                ("Monthly Waste",    "wa_fig1","wa_ax1"),
                ("By Unit",          "wa_fig2","wa_ax2"),
                ("By Category",      "wa_fig3","wa_ax3"),
                ("Yearly Trend",     "wa_fig4","wa_ax4"),
                ("By Waste Type",    "wa_fig5","wa_ax5"),
            ]:
                tab = QWidget(); tl = QVBoxLayout(tab); tl.setContentsMargins(8,8,8,8)
                fig = Figure(figsize=(12,5), dpi=100); fig.patch.set_facecolor("#FFFFFF")
                ax = fig.add_subplot(111); fig.subplots_adjust(left=0.08,right=0.97,top=0.88,bottom=0.20)
                canvas = FigureCanvasQTAgg(fig); canvas.setMinimumHeight(320); canvas.setMaximumHeight(360)
                canvas.installEventFilter(self._wa_wf)
                tl.addWidget(canvas); setattr(self,fn,fig); setattr(self,an,ax); setattr(self,fn+"_canvas",canvas)
                self._wa_chart_tabs.addTab(tab, title)
            bl.addWidget(self._wa_chart_tabs)

        ins_c = create_card(bl); il = QVBoxLayout(ins_c); il.setContentsMargins(16,14,16,14)
        il.addWidget(make_section_label("♻️  Waste Insights"))
        ir = QHBoxLayout(); ir.setSpacing(12)
        for attr, title in [("_wa_ins1","General Insights"),("_wa_ins2","Waste Type Breakdown")]:
            f = QFrame(); f.setStyleSheet(f"QFrame{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};border-radius:8px;padding:4px;}}")
            vl = QVBoxLayout(f); vl.setContentsMargins(8,8,8,8)
            t = QLabel(title); t.setFont(QFont(FONT_FAMILY,10,QFont.Weight.Bold)); t.setStyleSheet(f"color:{PRIMARY};border:none;")
            v = QLabel("—"); v.setWordWrap(True); v.setStyleSheet(f"color:{TEXT_SECONDARY};border:none;font-size:11px;")
            vl.addWidget(t); vl.addWidget(v); ir.addWidget(f, stretch=1); setattr(self, attr, v)
        il.addLayout(ir)

    def _ax_style_w(self, ax, title="", xlabel="", ylabel=""):
        ax.set_facecolor("#F8FAFC"); ax.tick_params(colors="#64748B", labelsize=9)
        for sp in ax.spines.values(): sp.set_color("#E2E8F0"); sp.set_linewidth(0.8)
        if title: ax.set_title(title, fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        if xlabel: ax.set_xlabel(xlabel, fontsize=9, color="#64748B", labelpad=6)
        if ylabel: ax.set_ylabel(ylabel, fontsize=9, color="#64748B", labelpad=6)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1"); ax.xaxis.grid(False); ax.set_axisbelow(True)

    def _refresh_waste_analysis(self):
        u = self.wa_unit.currentText(); cat = self.wa_cat.currentText(); yr = self.wa_year.currentText()
        cond = []; par = []
        if u != "All": cond.append("company_unit=?"); par.append(u)
        if cat != "All": cond.append("category=?"); par.append(cat)
        if yr != "All": cond.append("year=?"); par.append(yr)
        where = ("WHERE " + " AND ".join(cond)) if cond else ""
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute(f"SELECT company_unit,month,year,category,type,quantity FROM waste_records {where} ORDER BY year,month", par)
            rows = [tuple(r) for r in cur.fetchall()]; conn.close()
        except Exception as e:
            QMessageBox.critical(self,"Error",str(e)); return

        if not rows:
            for lbl in (self._wa_kv_total,self._wa_kv_nonhaz,self._wa_kv_haz,self._wa_kv_topunit,self._wa_kv_toptype):
                lbl.setText("0.00")
            self._wa_ins1.setText("No data for selected filters."); return

        import pandas as _pd
        df = _pd.DataFrame(rows, columns=["unit","month","year","category","type","quantity"])
        df["quantity"] = _pd.to_numeric(df["quantity"], errors="coerce").fillna(0)
        df["year"] = df["year"].astype(str)
        month_order = {m:i for i,m in enumerate(MONTH_NAMES,1)}
        df["month_num"] = df["month"].map(month_order).fillna(99).astype(int)

        total = df["quantity"].sum()
        nonhaz = df[df["category"].str.contains("Non",na=False)]["quantity"].sum()
        haz    = df[~df["category"].str.contains("Non",na=False)]["quantity"].sum()
        ug = df.groupby("unit")["quantity"].sum(); top_unit = ug.idxmax() if not ug.empty else "—"
        tg = df.groupby("type")["quantity"].sum(); top_type = tg.idxmax() if not tg.empty else "—"

        self._wa_kv_total.setText(f"{total:,.2f}")
        self._wa_kv_nonhaz.setText(f"{nonhaz:,.2f}")
        self._wa_kv_haz.setText(f"{haz:,.2f}")
        self._wa_kv_topunit.setText(str(top_unit))
        self._wa_kv_toptype.setText(str(top_type)[:18])

        self._wa_ins1.setText(f"{len(df):,} records · {df['unit'].nunique()} units\nNon-Hazardous: {nonhaz:,.2f} kg\nHazardous: {haz:,.2f} kg\nHaz Ratio: {haz/total*100:.1f}%" if total>0 else "No data")
        self._wa_ins2.setText(tg.sort_values(ascending=False).head(8).apply(lambda v:f"{v:,.2f} kg").to_string() if not tg.empty else "—")

        if not MATPLOTLIB_AVAILABLE: return
        P = ["#2563EB","#DC2626","#059669","#D97706","#8B5CF6","#0EA5E9","#0891B2","#65A30D","#EA580C"]

        def _fin(fig, canvas):
            try: fig.tight_layout(rect=[0,0,1,0.94])
            except: pass
            canvas.draw()

        # Chart 1: Monthly total (stacked by category)
        self.wa_ax1.clear()
        grp = df.groupby(["month_num","month","category"])["quantity"].sum().reset_index().sort_values("month_num")
        m_pairs = grp[["month_num","month"]].drop_duplicates().sort_values("month_num")
        months_s = m_pairs["month"].tolist(); cats = sorted(grp["category"].unique())
        x = list(range(len(months_s))); bottom = [0.0]*len(months_s)
        colors_map = {"Non-Hazardous Waste": P[2], "Hazardous Waste": P[1]}
        for cat_n in cats:
            clr = colors_map.get(cat_n, P[0])
            vals = [float(grp[(grp["month"]==m)&(grp["category"]==cat_n)]["quantity"].sum()) for m in months_s]
            self.wa_ax1.bar(x, vals, bottom=bottom, label=cat_n, color=clr, alpha=0.9, width=0.65, edgecolor="white")
            bottom = [b+v for b,v in zip(bottom,vals)]
        self.wa_ax1.set_xticks(x); self.wa_ax1.set_xticklabels(months_s, rotation=35, ha="right", fontsize=9)
        self._ax_style_w(self.wa_ax1, "Monthly Waste Generation (kg)", "Month", "kg")
        if cats: self.wa_ax1.legend(fontsize=8, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.wa_fig1, self.wa_fig1_canvas)

        # Chart 2: By Unit (horizontal bar)
        self.wa_ax2.clear()
        ug2 = df.groupby("unit")["quantity"].sum().sort_values(ascending=True)
        if not ug2.empty:
            bars = self.wa_ax2.barh(ug2.index.tolist(), ug2.values.tolist(), color=[P[i%len(P)] for i in range(len(ug2))], alpha=0.9, height=0.55, edgecolor="white")
            mx = ug2.max()
            for bar,v in zip(bars,ug2.values):
                if v <= 0: continue
                self.wa_ax2.text(bar.get_width()+mx*0.015, bar.get_y()+bar.get_height()/2, f"{v:,.2f} kg", va="center", ha="left", fontsize=9, color="#334155", fontweight="600")
            self.wa_ax2.set_xlim(0, max(mx*1.22, 1e-9))
        self._ax_style_w(self.wa_ax2, "Total Waste by Company Unit (kg)", ylabel=""); self.wa_ax2.set_xlabel("kg", fontsize=9, color="#64748B")
        _fin(self.wa_fig2, self.wa_fig2_canvas)

        # Chart 3: Pie hazardous vs non-hazardous
        self.wa_ax3.clear()
        cat_sum = df.groupby("category")["quantity"].sum()
        if not cat_sum.empty:
            cat_colors = [colors_map.get(c, P[0]) for c in cat_sum.index]
            self.wa_ax3.pie(cat_sum.values, labels=cat_sum.index.tolist(), autopct="%1.1f%%", colors=cat_colors, startangle=90, pctdistance=0.82, wedgeprops={"edgecolor":"white","linewidth":1.5})
        self.wa_ax3.set_title("Hazardous vs Non-Hazardous Waste Split", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        _fin(self.wa_fig3, self.wa_fig3_canvas)

        # Chart 4: Yearly trend
        self.wa_ax4.clear()
        yg = df.groupby("year")["quantity"].sum().reset_index().sort_values("year")
        if not yg.empty:
            x4 = list(range(len(yg)))
            self.wa_ax4.bar(x4, yg["quantity"].tolist(), color=P[0], alpha=0.85, width=0.55, edgecolor="white")
            for xi,v in zip(x4, yg["quantity"].tolist()):
                self.wa_ax4.text(xi, v+yg["quantity"].max()*0.01, f"{v:,.0f}", ha="center", va="bottom", fontsize=9, color="#334155", fontweight="600")
            self.wa_ax4.set_xticks(x4); self.wa_ax4.set_xticklabels(yg["year"].tolist(), fontsize=10)
        self._ax_style_w(self.wa_ax4, "Annual Waste Trend (kg)", "Year", "kg")
        _fin(self.wa_fig4, self.wa_fig4_canvas)

        # Chart 5: Top 10 waste types horizontal bar
        self.wa_ax5.clear()
        tg5 = df.groupby("type")["quantity"].sum().nlargest(10).sort_values(ascending=True)
        if not tg5.empty:
            bars5 = self.wa_ax5.barh(tg5.index.tolist(), tg5.values.tolist(), color=[P[i%len(P)] for i in range(len(tg5))], alpha=0.9, height=0.55, edgecolor="white")
            mx5 = tg5.max()
            for bar,v in zip(bars5,tg5.values):
                if v <= 0: continue
                self.wa_ax5.text(bar.get_width()+mx5*0.015, bar.get_y()+bar.get_height()/2, f"{v:,.2f}", va="center", ha="left", fontsize=9, color="#334155")
            self.wa_ax5.set_xlim(0, max(mx5*1.22, 1e-9))
        self._ax_style_w(self.wa_ax5, "Top 10 Waste Types (kg)", ylabel=""); self.wa_ax5.set_xlabel("kg", fontsize=9, color="#64748B")
        _fin(self.wa_fig5, self.wa_fig5_canvas)
# ─────────────────────────────────────────────────────────────
class Sidebar(QWidget):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.nav_buttons = {}
        self.setFixedWidth(220)
        self.setStyleSheet(f"""
            QWidget {{
                background: {SIDEBAR_COLOR};
                border-right: 1.5px solid {BORDER_COLOR};
            }}
        """)
        layout = QVBoxLayout(self); layout.setContentsMargins(0,0,0,0); layout.setSpacing(0)

        # Logo header
        logo_frame = QFrame()
        logo_frame.setFixedHeight(64)
        logo_frame.setStyleSheet(f"background: {SIDEBAR_COLOR}; border-bottom: 1.5px solid {BORDER_COLOR};")
        lf_lay = QHBoxLayout(logo_frame); lf_lay.setContentsMargins(16,0,16,0); lf_lay.setSpacing(10)
        logo_icon = QLabel("🌿")
        logo_icon.setStyleSheet("font-size: 22px; background: transparent; border: none;")
        logo_text_col = QVBoxLayout(); logo_text_col.setSpacing(1)
        logo_lbl = QLabel("RMX Joss")
        logo_lbl.setFont(QFont(FONT_FAMILY, 13, QFont.Weight.Bold))
        logo_lbl.setStyleSheet(f"color:{TEXT_PRIMARY}; background: transparent; border: none;")
        logo_sub = QLabel("Carbon Tracker")
        logo_sub.setStyleSheet(f"color:{TEXT_MUTED}; font-size: 10px; background: transparent; border: none;")
        logo_text_col.addWidget(logo_lbl); logo_text_col.addWidget(logo_sub)
        lf_lay.addWidget(logo_icon); lf_lay.addLayout(logo_text_col)
        layout.addWidget(logo_frame)

        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("background: transparent;")
        self._sidebar_sc = QWidget(); sc = self._sidebar_sc
        sc.setStyleSheet("background: transparent;")
        slay = QVBoxLayout(sc); slay.setContentsMargins(10,10,10,10); slay.setSpacing(2)
        scroll.setWidget(sc); layout.addWidget(scroll, stretch=1)

        nav_items_main = [
            ("🏠","Home","HomePage"),
            ("⚡","Energy","EnergyPage"),
            ("❄️","Refrigerant","RefrigerantPage"),
            ("💧", "Water & Wastewater","WaterWastewaterPage"),
            ("🗑", "Waste","WastePage"),
            ("🏭", "Production","ProductionPage"),
            ("📈","GHG Emissions","AnalysisPage"),
            ("🌍","Scope 3","Scope3Page"),
        ]

        section_lbl = QLabel("MAIN MENU")
        section_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;font-weight:800;letter-spacing:1.5px;background:transparent;border:none;padding:10px 4px 6px 4px;")
        slay.addWidget(section_lbl)

        for icon_t, label, key in nav_items_main:
            sb = SidebarButton(icon_t, label, key, self.controller)
            self.nav_buttons[key] = sb; slay.addWidget(sb)

        self.admin_section_lbl = QLabel("ADMINISTRATION")
        self.admin_section_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;font-weight:800;letter-spacing:1.5px;background:transparent;border:none;padding:14px 4px 6px 4px;")
        slay.addWidget(self.admin_section_lbl)
        sb = SidebarButton("⚙️","Admin Panel","AdminPage",self.controller)
        self.nav_buttons["AdminPage"] = sb; slay.addWidget(sb)
        slay.addStretch()

        # User panel
        user_panel = QFrame()
        user_panel.setObjectName("SidebarUserPanel")
        user_panel.setStyleSheet(f"""
            QFrame#SidebarUserPanel {{
                background: {PRIMARY_LIGHT};
                border-top: 1.5px solid {BORDER_COLOR};
            }}
        """)
        up_layout = QVBoxLayout(user_panel); up_layout.setContentsMargins(14,12,14,14); up_layout.setSpacing(10)

        avatar_row = QHBoxLayout(); avatar_row.setSpacing(10)
        avatar_circle = QLabel("👤"); avatar_circle.setFixedSize(34,34)
        avatar_circle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        avatar_circle.setStyleSheet(f"""
            background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 {PRIMARY},stop:1 {ACCENT});
            border-radius: 17px;
            font-size: 14px;
            color: white;
            border: none;
        """)
        avatar_row.addWidget(avatar_circle)

        name_col = QVBoxLayout(); name_col.setSpacing(1)
        self.user_lbl = QLabel("—")
        self.user_lbl.setStyleSheet(f"color:{TEXT_PRIMARY};font-size:12px;font-weight:700;background:transparent;border:none;")
        self.role_lbl = QLabel("—")
        self.role_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:10px;background:transparent;border:none;")
        name_col.addWidget(self.user_lbl); name_col.addWidget(self.role_lbl)
        avatar_row.addLayout(name_col); avatar_row.addStretch()
        up_layout.addLayout(avatar_row)

        logout_btn = QPushButton("⏻  Sign Out")
        logout_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        logout_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {DANGER};
                border: 1.5px solid {DANGER};
                border-radius: 7px;
                padding: 7px 12px;
                font-weight: 700;
                font-size: 11px;
                letter-spacing: 0.2px;
            }}
            QPushButton:hover {{
                background: {DANGER};
                color: white;
                border-color: {DANGER};
            }}
        """)
        logout_btn.setFixedHeight(30)
        logout_btn.clicked.connect(self.controller.logout)
        up_layout.addWidget(logout_btn)
        layout.addWidget(user_panel)

    def set_active(self, key):
        for k, b in self.nav_buttons.items():
            b.set_active(k == key)

    def apply_role(self, role):
        self.user_lbl.setText(getattr(self.controller,"current_user","—"))
        self.role_lbl.setText(f"{role} | {getattr(self.controller,'company_unit','—')}")
        is_admin = role=="Admin"
        self.nav_buttons["AdminPage"].setVisible(is_admin)
        self.admin_section_lbl.setVisible(is_admin)
        is_emp = role=="Employee"
        hidden_for_emp = ["AnalysisPage", "Scope3Page"]
        for p in hidden_for_emp: self.nav_buttons[p].setVisible(not is_emp)
        if "ProductionPage" in self.nav_buttons:
            self.nav_buttons["ProductionPage"].setVisible(True)



# ──────────────────────────────────────────────────────────────────────────────
#  PAGE CLASS
# ──────────────────────────────────────────────────────────────────────────────
class WaterWastewaterPage(QWidget):
    """
    Water & Wastewater data-entry and reporting page.

    Data Entry tab
    ──────────────
    Selection bar:  Company Unit | Month | Year | Current Date
    Table 1 – Water Abstraction   (Category / Type / Unit / Qty / Remarks / Upload)
    Table 2 – Water Consumption   (Category / Type / Sub Type / Unit / Qty / Remarks / Upload)
    Table 3 – Wastewater          (Category / Type / Sub Type / Unit / Qty / Remarks / Upload)
    Save / Clear / Home

    Data View tab
    ─────────────
    Filters:  Unit | Start Date | End Date | Category | Type | Sub Type
    KPI bar, scrollable result table
    Export / Edit (Admin) / Delete (Admin)
    """

    # ── Row definitions ───────────────────────────────────────────────────────
    # Each tuple: (type_str, sub_type_str_or_None, is_total_bool)

    ABSTRACTION_ROWS = [
        ("Borewell",                       None,   False),
        ("Municipal Supply",            "Meter 1",   False),
        ("Municipal Supply",            "Meter 2",   False),
        ("Total (Borewell + Municipal)",   None,   True),
    ]

    CONSUMPTION_ROWS = [
        ("Production Use",  "Washing + Boiler",                    False),
        ("Production Use",  "Other Operations",                     False),
        ("Production Use",  "Total(Washing + Boiler + Other Operations) ",   True),
        ("Domestic Use",    "RO + Toilets",               False),
        ("Domestic Use",    "Other Operations",           False),
        ("Domestic Use",    "Total(RO + Toilets + Other Operations)",    True),
    ]

    WASTEWATER_ROWS = [
        ("ETP", "Inlet",    False),
        ("ETP", "Outlet",   False),
        ("ETP", "Reused",   False),
        ("ETP", "Recycled", False),
        ("ETP", "Discharged", False),
        ("STP", "Inlet",    False),
        ("STP", "Outlet",   False),
        ("STP", "Reused",   False),
        ("STP", "Recycled", False),
        ("STP", "Discharged", False),
    ]

    # ── Filter cascade maps ───────────────────────────────────────────────────
    _TYPE_MAP = {
        "All":                ["All", "Borewell", "Municipal Supply", "Total (Borewell + Municipal)", "Production Use", "Domestic Use", "ETP", "STP"],
        "Water Abstraction":  ["All", "Borewell", "Municipal Supply",
                               "Total (Borewell + Municipal)"],
        "Water Consumption":  ["All", "Production Use", "Domestic Use"],
        "Wastewater":         ["All", "ETP", "STP"],
    }
    _SUBTYPE_MAP = {
        "All": [
            "All",
            "Meter 1",
            "Meter 2",
            "Washing + Boiler",
            "Other Operations",
            "Total(Washing + Boiler + Other Operations)",
            "RO + Toilets",
            "Total(RO + Toilets + Other Operations)",
            "Inlet",
            "Outlet",
            "Reused",
            "Recycled",
            "Discharged"
        ],

        "Borewell": ["All"],

        "Municipal Supply": [
            "All",
            "Meter 1",
            "Meter 2"
        ],

        "Total (Borewell + Municipal)": [
            "All"
        ],

        "Production Use": [
            "All",
            "Washing + Boiler",
            "Other Operations",
            "Total(Washing + Boiler + Other Operations)"
        ],

        "Domestic Use": [
            "All",
            "RO + Toilets",
            "Other Operations",
            "Total(RO + Toilets + Other Operations)"
        ],

        "ETP": [
            "All",
            "Inlet",
            "Outlet",
            "Reused",
            "Recycled",
            "Discharged"
        ],

        "STP": [
            "All",
            "Inlet",
            "Outlet",
            "Reused",
            "Recycled",
            "Discharged"
        ],
    }

    # ─────────────────────────────────────────────────────────────────────────
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller

        # Runtime row-widget lists (same pattern as EnergyPage.facility_rows)
        self.abstraction_rows = []  # list of dicts; see _build_entry_table
        self.consumption_rows = []
        self.wastewater_rows  = []

        # ── outer layout ──────────────────────────────────────────────────
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = GradientHeader(
            "Water & Wastewater",
            "Abstraction  ·  Consumption  ·  Wastewater tracking"
        )
        hdr.setFixedHeight(80)
        lay.addWidget(hdr)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, stretch=1)

        # ═══════════════════════════════════════════════════════
        # TAB 1 — DATA ENTRY (scroll area, identical to EnergyPage)
        # ═══════════════════════════════════════════════════════
        self.entry_sc = QScrollArea()
        self.entry_sc.setWidgetResizable(True)
        self.entry_sc.setFrameShape(QFrame.Shape.NoFrame)
        self.entry_sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.entry_sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tabs.addTab(self.entry_sc, "📝  Data Entry")

        self.entry_w = QWidget()
        self.entry_w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sc_lay = QVBoxLayout(self.entry_w)
        sc_lay.setContentsMargins(24, 24, 24, 24)
        sc_lay.setSpacing(20)
        self.entry_sc.setWidget(self.entry_w)

        # ── Selection Header Card ────────────────────────────────────────
        _cap = (f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;")
        self.sel_card = create_card()
        sc_lay.addWidget(self.sel_card)
        sel_g = QGridLayout(self.sel_card)
        sel_g.setContentsMargins(20, 14, 20, 14)
        sel_g.setHorizontalSpacing(16)
        sel_g.setVerticalSpacing(6)

        for col, txt in enumerate(["COMPANY UNIT", "MONTH", "YEAR", "DATE"]):
            lb = QLabel(txt, self.sel_card); lb.setStyleSheet(_cap)
            sel_g.addWidget(lb, 0, col)

        self.unit_sel = QComboBox(self.sel_card)
        self.unit_sel.addItems(["All"] + system_config["units"])
        self.unit_sel.setFixedHeight(42)
        sel_g.addWidget(self.unit_sel, 1, 0)

        self.mon_sel = QComboBox(self.sel_card)
        self.mon_sel.addItems(MONTH_NAMES)
        self.mon_sel.setCurrentIndex(datetime.now().month - 1)
        self.mon_sel.setFixedHeight(42)
        sel_g.addWidget(self.mon_sel, 1, 1)

        self.year_sel = QComboBox(self.sel_card)
        self.year_sel.addItems([str(y) for y in range(2020, 2032)])
        self.year_sel.setCurrentText(str(datetime.now().year))
        self.year_sel.setFixedHeight(42)
        sel_g.addWidget(self.year_sel, 1, 2)

        self.date_sel = QDateEdit(self.sel_card)
        self.date_sel.setCalendarPopup(True)
        self.date_sel.setDate(QDate.currentDate())
        self.date_sel.setFixedHeight(42)
        sel_g.addWidget(self.date_sel, 1, 3)

        for c in range(4):
            sel_g.setColumnStretch(c, 1)

        # ── TABLE 1: Water Abstraction (dynamic: B-37 → Meter1+2, others → single Municipal) ──
        # We use a QStackedWidget with two cards so we can swap without rebuilding everything.
        self._abs_stack = QStackedWidget()
        sc_lay.addWidget(self._abs_stack)

        # -- Card A: standard units (single Municipal Supply row, no sub-type) --
        self.abstraction_rows_std = []
        self._abs_card_std = QWidget()
        _std_lay = QVBoxLayout(self._abs_card_std)
        _std_lay.setContentsMargins(0, 0, 0, 0); _std_lay.setSpacing(0)
        self._build_entry_table(
            _std_lay,
            title        = "Water Abstraction",
            columns      = ["Category", "Type", "Unit",
                            "Quantity (m³)", "Remarks", "Evidence / Document"],
            row_defs     = [
                ("Borewell",                      None,  False),
                ("Municipal Supply",              None,  False),
                ("Total (Borewell + Municipal)",  None,  True),
            ],
            category_key = "Water Abstraction",
            has_subtype  = False,
            row_store    = self.abstraction_rows_std,
        )
        self._abs_stack.addWidget(self._abs_card_std)   # index 0

        # -- Card B: B-37 (Meter 1 + Meter 2 rows) --
        self.abstraction_rows_b37 = []
        self._abs_card_b37 = QWidget()
        _b37_lay = QVBoxLayout(self._abs_card_b37)
        _b37_lay.setContentsMargins(0, 0, 0, 0); _b37_lay.setSpacing(0)
        self._build_entry_table(
            _b37_lay,
            title        = "Water Abstraction",
            columns      = ["Category", "Type", "Sub Type", "Unit",
                            "Quantity (m³)", "Remarks", "Evidence / Document"],
            row_defs     = self.ABSTRACTION_ROWS,   # includes Meter 1 & Meter 2
            category_key = "Water Abstraction",
            has_subtype  = True,
            row_store    = self.abstraction_rows_b37,
        )
        self._abs_stack.addWidget(self._abs_card_b37)   # index 1

        # Start on standard card
        self._abs_stack.setCurrentIndex(0)
        self.abstraction_rows = self.abstraction_rows_std   # active store pointer

        def _on_unit_changed(unit_text):
            if unit_text == "B-37":
                self._abs_stack.setCurrentIndex(1)
                self.abstraction_rows = self.abstraction_rows_b37
            else:
                self._abs_stack.setCurrentIndex(0)
                self.abstraction_rows = self.abstraction_rows_std

        self.unit_sel.currentTextChanged.connect(_on_unit_changed)

        # ── TABLE 2: Water Consumption ───────────────────────────────────
        self._build_entry_table(
            sc_lay,
            title         = "Water Consumption",
            columns       = ["Category", "Type", "Sub Type", "Unit",
                             "Quantity (m³)", "Remarks", "Evidence / Document"],
            row_defs      = self.CONSUMPTION_ROWS,
            category_key  = "Water Consumption",
            has_subtype   = True,
            row_store     = self.consumption_rows,
        )

        # ── TABLE 3: Wastewater ──────────────────────────────────────────
        self._build_entry_table(
            sc_lay,
            title         = "Wastewater",
            columns       = ["Category", "Type", "Sub Type", "Unit",
                             "Quantity (m³)", "Remarks", "Evidence / Document"],
            row_defs      = self.WASTEWATER_ROWS,
            category_key  = "Wastewater",
            has_subtype   = True,
            row_store     = self.wastewater_rows,
        )

        # ── Action Buttons ───────────────────────────────────────────────
        btn_card = QWidget(self.entry_w)
        btn_lay  = QHBoxLayout(btn_card)
        btn_lay.setContentsMargins(0, 8, 0, 8)
        btn_lay.setSpacing(12)

        save_btn = make_btn("✅  Save Water Data", SUCCESS, SUCCESS_HOVER)
        save_btn.setMinimumHeight(44); save_btn.setMinimumWidth(200)
        save_btn.clicked.connect(self.submit_water)

        clr_btn = QPushButton("🗑  Clear All")
        clr_btn.setMinimumHeight(44)
        clr_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {WARNING};
                border: 1.5px solid {WARNING}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{ background: #FEF3C7; }}
        """)
        clr_btn.clicked.connect(self.clear_all_fields)

        home_btn = QPushButton("← Home")
        home_btn.setMinimumHeight(44)
        home_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {TEXT_SECONDARY};
                border: 1.5px solid {BORDER_COLOR}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{
                background: {PRIMARY_LIGHT}; color: {PRIMARY};
                border-color: {PRIMARY};
            }}
        """)
        home_btn.clicked.connect(lambda: self.controller.show_frame("HomePage"))

        btn_lay.addWidget(save_btn)
        btn_lay.addWidget(clr_btn)
        btn_lay.addWidget(home_btn)
        btn_lay.addStretch()
        sc_lay.addWidget(btn_card)
        sc_lay.addStretch()

        # ═══════════════════════════════════════════════════════
        # TAB 2 — DATA VIEW
        # ═══════════════════════════════════════════════════════
        self.view_tab = QWidget()
        self.tabs.addTab(self.view_tab, "📊  Data View")
        self._build_view()

        # ═══════════════════════════════════════════════════════
        # TAB 3 — ANALYSIS
        # ═══════════════════════════════════════════════════════
        self.analysis_tab = QWidget()
        self.tabs.addTab(self.analysis_tab, "📈  Analysis")
        self._build_water_analysis()

    # ─────────────────────────────────────────────────────────────────────────
    #  Private helpers
    # ─────────────────────────────────────────────────────────────────────────

    @staticmethod
    def _upload_btn_style():
        return (
            f"QPushButton{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:6px;font-size:11px;font-weight:700;color:{TEXT_SECONDARY};"
            f"padding:0 10px;}}"
            f"QPushButton:hover{{background:{PRIMARY_LIGHT};border-color:{PRIMARY};"
            f"color:{PRIMARY};}}"
        )

    def _build_entry_table(self, parent_layout, title, columns, row_defs,
                           category_key, has_subtype, row_store):
        """
        Build a card containing a styled grid table for one Water category block.

        Parameters
        ----------
        parent_layout : QVBoxLayout  – scroll-area inner layout
        title         : str          – section heading
        columns       : list[str]    – column headers
        row_defs      : list[tuple]  – (type, sub_type, is_total)
        category_key  : str          – 'Water Abstraction' | 'Water Consumption' | 'Wastewater'
        has_subtype   : bool         – True if Sub Type column is present
        row_store     : list         – output list; each element is a dict of widgets
        """
        card     = create_card()
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(24, 20, 24, 20)
        card_lay.setSpacing(16)
        parent_layout.addWidget(card)

        card_lay.addWidget(make_section_label(title))

        ncols = len(columns)
        grid  = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        # ── Column headers ────────────────────────────────────────────────
        for ci, h in enumerate(columns):
            hl = make_label_header(h); hl.setMinimumHeight(26)
            grid.addWidget(hl, 0, ci)

        # ── Separator ─────────────────────────────────────────────────────
        sep = QFrame(card)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{BORDER_COLOR};")
        grid.addWidget(sep, 1, 0, 1, ncols)

        # ── Column index shortcuts ────────────────────────────────────────
        # Without sub-type:  Cat(0) | Type(1) | Unit(2) | Qty(3) | Rem(4) | Doc(5)
        # With    sub-type:  Cat(0) | Type(1) | Sub(2)  | Unit(3)| Qty(4) | Rem(5) | Doc(6)
        if has_subtype:
            c_type, c_sub, c_unit, c_qty, c_rem, c_doc = 1, 2, 3, 4, 5, 6
        else:
            c_type, c_sub, c_unit, c_qty, c_rem, c_doc = 1, None, 2, 3, 4, 5

        # ── Data rows ─────────────────────────────────────────────────────
        for i, (row_type, row_sub, is_total) in enumerate(row_defs):
            grid_row = i + 2   # +2 for header row + separator row

            # Type label
            if row_type:
                tl = QLabel(row_type, card)
                tl.setStyleSheet(f"font-weight:600;color:{TEXT_PRIMARY};font-size:13px;")
                grid.addWidget(tl, grid_row, c_type)

            # Sub-type label
            if has_subtype and row_sub:
                sl = QLabel(row_sub, card)
                sl.setStyleSheet(
                    f"font-weight:{'700' if is_total else '500'};"
                    f"color:{'#1E40AF' if is_total else TEXT_SECONDARY};"
                    f"font-size:{'13px' if is_total else '12px'};"
                )
                grid.addWidget(sl, grid_row, c_sub)

            # Unit label (always m³)
            ul = QLabel("m³", card)
            ul.setStyleSheet(f"color:{TEXT_MUTED};font-size:12px;")
            grid.addWidget(ul, grid_row, c_unit)

            # ── Quantity: read-only total label OR editable NumericLineEdit ──
            if is_total:
                qty_lbl = QLabel("0.0000", card)
                qty_lbl.setStyleSheet(
                    f"color:{PRIMARY};font-weight:700;font-size:13px;"
                    f"border:1px solid {PRIMARY_LIGHT};border-radius:6px;"
                    f"padding:6px 10px;background:{PRIMARY_LIGHT};"
                )
                qty_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                qty_lbl.setMinimumSize(120, 38)
                grid.addWidget(qty_lbl, grid_row, c_qty)

                auto_lbl = QLabel("(auto-calculated)", card)
                auto_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:10px;font-style:italic;")
                grid.addWidget(auto_lbl, grid_row, c_rem)

                doc_placeholder = QLabel("", card)
                grid.addWidget(doc_placeholder, grid_row, c_doc)

                row_store.append({
                    "category":   category_key,
                    "type":       row_type,
                    "sub_type":   row_sub,
                    "is_total":   True,
                    "val_widget": qty_lbl,
                    "rem_widget": auto_lbl,
                    "doc_path":   "",
                    "doc_lbl":    doc_placeholder,
                })

            else:
                # Editable quantity field
                val_edit = NumericLineEdit(val="", parent=card)
                val_edit.setPlaceholderText("0.00")
                val_edit.setMinimumSize(120, 42)
                grid.addWidget(val_edit, grid_row, c_qty)

                # Remarks
                rem_edit = QLineEdit(card)
                rem_edit.setPlaceholderText("Notes...")
                rem_edit.setMinimumSize(130, 42)
                grid.addWidget(rem_edit, grid_row, c_rem)

                # Upload button + document label
                doc_lbl_w = QLabel("No file", card)
                doc_lbl_w.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
                doc_lbl_w.setMinimumWidth(80)

                up_btn = QPushButton("📎 Upload", card)
                up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                up_btn.setMinimumSize(90, 38)
                up_btn.setStyleSheet(self._upload_btn_style())

                doc_widget = QWidget(card)
                doc_widget.setMinimumWidth(200)
                dw_lay = QHBoxLayout(doc_widget)
                dw_lay.setContentsMargins(0, 0, 0, 0); dw_lay.setSpacing(8)
                dw_lay.addWidget(up_btn); dw_lay.addWidget(doc_lbl_w, stretch=1)
                grid.addWidget(doc_widget, grid_row, c_doc)
                grid.setRowMinimumHeight(grid_row, 52)

                row_idx = len(row_store)   # capture index before appending

                def _make_upload(dl_lbl, ridx, rstore, cat_k):
                    def _upload(_checked):
                        fp, _ = QFileDialog.getOpenFileName(
                            self, "Upload Document", "", "All Files (*.*)")
                        if fp:
                            u   = self.unit_sel.currentText()
                            dt  = self.date_sel.date().toString("yyyy-MM-dd")
                            saved = doc_manager.save_document(
                                fp, u, dt, "Water", cat_k,
                                getattr(self.controller, "current_user", "")
                            )
                            rstore[ridx]["doc_path"] = saved
                            dl_lbl.setText(os.path.basename(saved))
                            dl_lbl.setStyleSheet(
                                f"color:{SUCCESS};font-weight:700;font-size:11px;")
                    return _upload

                up_btn.clicked.connect(
                    _make_upload(doc_lbl_w, row_idx, row_store, category_key)
                )

                row_store.append({
                    "category":   category_key,
                    "type":       row_type,
                    "sub_type":   row_sub,
                    "is_total":   False,
                    "val_widget": val_edit,
                    "rem_widget": rem_edit,
                    "doc_path":   "",
                    "doc_lbl":    doc_lbl_w,
                })

        # ── Category merged cell (col 0, spans all data rows) ────────────
        cat_lbl = QLabel(category_key, card)
        cat_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cat_lbl.setWordWrap(True)
        cat_lbl.setStyleSheet(f"""
            background: {PRIMARY_LIGHT};
            color: {PRIMARY};
            font-weight: 800;
            font-size: 12px;
            border-radius: 6px;
            padding: 4px 2px;
        """)
        grid.addWidget(cat_lbl, 2, 0, len(row_defs), 1)

        # ── Column stretches ──────────────────────────────────────────────
        grid.setColumnStretch(0, 1)           # Category
        grid.setColumnStretch(c_type, 1)      # Type
        if has_subtype and c_sub:
            grid.setColumnStretch(c_sub, 1)   # Sub Type
        grid.setColumnStretch(c_unit, 0)
        grid.setColumnMinimumWidth(c_unit, 45)
        grid.setColumnStretch(c_qty, 2)
        grid.setColumnStretch(c_rem, 3)
        grid.setColumnStretch(c_doc, 2)

        card_lay.addLayout(grid)

        # ── Wire auto-totals after all rows are appended ──────────────────
        self._wire_totals(row_store, category_key)

    def _wire_totals(self, row_store, category_key):
        """Auto-sum total rows whenever input rows change."""

        def _find(rstore, rtype, rsub):
            for e in rstore:
                if e["category"] == category_key and e["type"] == rtype and e["sub_type"] == rsub:
                    return e
            return None

        if category_key == "Water Abstraction":
            bw   = _find(row_store, "Borewell",        None)
            mw   = _find(row_store, "Municipal Supply", None)   # standard units
            mw1  = _find(row_store, "Municipal Supply", "Meter 1")  # B-37
            mw2  = _find(row_store, "Municipal Supply", "Meter 2")  # B-37
            tot  = _find(row_store, "Total (Borewell + Municipal)", None)
            if tot:
                def _upd(*_):
                    try:
                        v = (float(bw["val_widget"].text()  or 0) if bw  else 0) + \
                            (float(mw["val_widget"].text()  or 0) if mw  else 0) + \
                            (float(mw1["val_widget"].text() or 0) if mw1 else 0) + \
                            (float(mw2["val_widget"].text() or 0) if mw2 else 0)
                        tot["val_widget"].setText(f"{v:.4f}")
                    except: pass
                for src in [bw, mw, mw1, mw2]:
                    if src:
                        src["val_widget"].textChanged.connect(_upd)

        elif category_key == "Water Consumption":
            p_washing  = _find(row_store, "Production Use", "Washing + Boiler")
            p_other    = _find(row_store, "Production Use", "Other Operations")
            prod_tot   = _find(row_store, "Production Use",
                               "Total(Washing + Boiler + Other Operations) ")
            d_ro       = _find(row_store, "Domestic Use",   "RO + Toilets")
            d_other    = _find(row_store, "Domestic Use",   "Other Operations")
            dom_tot    = _find(row_store, "Domestic Use",
                               "Total(RO + Toilets + Other Operations)")

            def _upd_cons(*_):
                try:
                    pw  = float(p_washing["val_widget"].text() or 0) if p_washing else 0
                    po  = float(p_other["val_widget"].text()   or 0) if p_other   else 0
                    pt  = pw + po
                    if prod_tot: prod_tot["val_widget"].setText(f"{pt:.4f}")

                    dr  = float(d_ro["val_widget"].text()    or 0) if d_ro    else 0
                    doo = float(d_other["val_widget"].text() or 0) if d_other else 0
                    dt  = dr + doo
                    if dom_tot: dom_tot["val_widget"].setText(f"{dt:.4f}")
                except: pass

            for src in [p_washing, p_other, d_ro, d_other]:
                if src: src["val_widget"].textChanged.connect(_upd_cons)

    # ─────────────────────────────────────────────────────────────────────────
    #  Data View tab
    # ─────────────────────────────────────────────────────────────────────────

    def _build_view(self):
        if self.view_tab.layout():
            return
        lay = QVBoxLayout(self.view_tab)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        # ── Filter card ───────────────────────────────────────────────────
        filter_box = create_card()
        f_main = QVBoxLayout(filter_box)
        f_main.setContentsMargins(16, 12, 16, 12)
        f_main.setSpacing(10)
        
        fl = QHBoxLayout()
        fl.setSpacing(14)

        _lbl_s = (f"color:{TEXT_MUTED};font-size:9px;font-weight:700;"
                  f"letter-spacing:0.8px;border:none;")

        def _col(label, widget):
            vb = QVBoxLayout(); vb.setSpacing(4)
            lb = QLabel(label.upper()); lb.setStyleSheet(_lbl_s)
            vb.addWidget(lb); vb.addWidget(widget); fl.addLayout(vb)

        self.v_unit  = QComboBox(); self.v_unit.addItems(["All"] + system_config["units"])
        self.v_s_mon = QComboBox(); self.v_s_mon.addItems(MONTH_NAMES); self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_year = QComboBox(); self.v_s_year.addItems([str(y) for y in range(2020, 2032)]); self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_e_mon = QComboBox(); self.v_e_mon.addItems(MONTH_NAMES); self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_year = QComboBox(); self.v_e_year.addItems([str(y) for y in range(2020, 2032)]); self.v_e_year.setCurrentText(str(datetime.now().year))
        self.v_cat   = QComboBox()
        self.v_cat.addItems(["All","Water Abstraction","Water Consumption","Wastewater"])
        self.v_cat.currentTextChanged.connect(self._update_type_filter)
        self.v_type  = QComboBox(); self.v_type.addItems(self._TYPE_MAP["All"])
        self.v_type.currentTextChanged.connect(self._update_subtype_filter)
        self.v_sub   = QComboBox(); self.v_sub.addItems(self._SUBTYPE_MAP["All"])

        for lbl, w in [("Unit",self.v_unit),("Category",self.v_cat),
                       ("Type",self.v_type),("Sub Type",self.v_sub),
                       ("Start Month",self.v_s_mon),("Start Year",self.v_s_year),
                       ("End Month",self.v_e_mon),("End Year",self.v_e_year)]:
            _col(lbl, w)

        fl.addStretch()
        f_main.addLayout(fl)
        
        bl = QHBoxLayout()
        bl.setSpacing(14)
        apply_btn = QPushButton("Apply Filter"); apply_btn.setMinimumHeight(40)
        apply_btn.setObjectName("AccentBtn"); apply_btn.clicked.connect(self.refresh_view)
        bl.addWidget(apply_btn)

        clr_btn = QPushButton("Clear Filter"); clr_btn.setMinimumHeight(40)
        clr_btn.clicked.connect(self.clear_view_filters); bl.addWidget(clr_btn)

        self.edit_btn = QPushButton("Edit Entry"); self.edit_btn.setMinimumHeight(40)
        self.edit_btn.clicked.connect(self.edit_entry); bl.addWidget(self.edit_btn)

        self.delete_btn = QPushButton("Delete Entry"); self.delete_btn.setMinimumHeight(40)
        self.delete_btn.setStyleSheet(f"color:{DANGER};")
        self.delete_btn.clicked.connect(self.delete_entry); bl.addWidget(self.delete_btn)

        exp_btn = QPushButton("Export"); exp_btn.setMinimumHeight(40)
        exp_btn.clicked.connect(self.export_data); bl.addWidget(exp_btn)
        self.w_imp_btn = QPushButton("📥 Import Excel"); self.w_imp_btn.setMinimumHeight(40)
        self.w_imp_btn.setObjectName("AccentBtn"); self.w_imp_btn.clicked.connect(self.import_water_excel); bl.addWidget(self.w_imp_btn)
        bl.addStretch()
        f_main.addLayout(bl)
        lay.addWidget(filter_box)

        # ── KPI row ───────────────────────────────────────────────────────
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(15)
        self.kpi_total = StatCard("Total Volume (m³)",   "0.00", PRIMARY)
        self.kpi_abs   = StatCard("Abstraction (m³)",    "0.00", ACCENT)
        self.kpi_con   = StatCard("Consumption (m³)",    "0.00", SECONDARY)
        self.kpi_ww    = StatCard("Wastewater (m³)",     "0.00", WARNING)
        for kpi in [self.kpi_total, self.kpi_abs, self.kpi_con, self.kpi_ww]:
            kpi.setFixedSize(210, 90); kpi_row.addWidget(kpi)
        kpi_row.addStretch()
        lay.addLayout(kpi_row)

        # ── Results table ─────────────────────────────────────────────────
        cols = ["Unit", "Month", "Year", "Category", "Type",
                "Sub Type", "Unit (m³)", "Quantity", "Remarks",
                "Document", "Email", "ID"]
        self.view_table = QTableWidget(0, len(cols))
        self.view_table.setHorizontalHeaderLabels(cols)
        self.view_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents)
        self.view_table.setAlternatingRowColors(True)
        self.view_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view_table.cellDoubleClicked.connect(
            lambda r, c: open_file(
                self.view_table.item(r, 9).data(Qt.ItemDataRole.UserRole)
            ) if c == 9 else None
        )
        lay.addWidget(self.view_table, stretch=1)

    # ── filter cascade ────────────────────────────────────────────────────────

    def _update_type_filter(self, cat):
        self.v_type.blockSignals(True)
        self.v_type.clear()
        self.v_type.addItems(self._TYPE_MAP.get(cat, ["All"]))
        self.v_type.blockSignals(False)
        self._update_subtype_filter(self.v_type.currentText())

    def _update_subtype_filter(self, typ):
        self.v_sub.blockSignals(True)
        self.v_sub.clear()
        self.v_sub.addItems(self._SUBTYPE_MAP.get(typ, ["All"]))
        self.v_sub.blockSignals(False)

    # ─────────────────────────────────────────────────────────────────────────
    #  Business logic — Save / Clear / Refresh / Delete / Edit / Export
    # ─────────────────────────────────────────────────────────────────────────

    def submit_water(self):
        email = getattr(self.controller, "current_user", "")
        unit  = self.unit_sel.currentText()
        mon   = self.mon_sel.currentText()
        year  = self.year_sel.currentText()
        date  = self.date_sel.date().toString("yyyy-MM-dd")

        recs = []
        all_rows = self.abstraction_rows + self.consumption_rows + self.wastewater_rows
        for r in all_rows:
            if r["is_total"]:
                # Save auto-calculated totals only if they are non-zero
                try:
                    tot_val = float(r["val_widget"].text() or 0)
                except (ValueError, AttributeError):
                    tot_val = 0.0
                if tot_val == 0.0:
                    continue
                recs.append((
                    email, date, mon, year, unit,
                    r["category"],
                    r["type"],
                    r["type"],
                    r["sub_type"] or "",
                    "m³",
                    tot_val,
                    "(auto-calculated)",
                    "",
                ))
                continue
            val_txt = r["val_widget"].text().strip()
            if not val_txt or float(val_txt or 0) == 0:
                continue
            rem_txt = r["rem_widget"].text().strip() if hasattr(r["rem_widget"], "text") else ""
            recs.append((
                email, date, mon, year, unit,
                r["category"],          # category
                r["type"],              # name  (mapped to 'name' column)
                r["type"],              # type
                r["sub_type"] or "",    # sub_type
                "m³",                   # unit
                float(val_txt),         # value
                rem_txt,                # remarks
                r["doc_path"],          # document
            ))

        if not recs:
            QMessageBox.warning(self, "No Data",
                                "Please enter at least one quantity before saving.")
            return

        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            cur.executemany(
                """INSERT INTO water_wastewater_records
                   (email, entry_date, month, year, company_unit,
                    category, name, type, sub_type, unit, value,
                    remarks, document, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,GETDATE())""",
                recs
            )
            conn.commit()
            conn.close()
            QMessageBox.information(self, "Success",
                                    f"{len(recs)} record(s) saved successfully.")
            self.clear_all_fields()
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Save failed:\n{e}")

    def clear_all_fields(self):
        all_rows = self.abstraction_rows + self.consumption_rows + self.wastewater_rows
        for r in all_rows:
            if not r["is_total"]:
                r["val_widget"].clear()
                if hasattr(r["rem_widget"], "clear"):
                    r["rem_widget"].clear()
                r["doc_path"] = ""
                r["doc_lbl"].setText("No file")
                r["doc_lbl"].setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
            else:
                r["val_widget"].setText("0.0000")

    def refresh_view(self):
        u   = self.v_unit.currentText()
        sm = self.v_s_mon.currentText(); sy = self.v_s_year.currentText()
        em = self.v_e_mon.currentText(); ey = self.v_e_year.currentText()
        cat = self.v_cat.currentText()
        typ = self.v_type.currentText()
        sub = self.v_sub.currentText()

        start_month_idx = MONTH_NAMES.index(sm) + 1
        end_month_idx = MONTH_NAMES.index(em) + 1
        
        valid_ym_conds = []
        par = []
        sy_int, ey_int = int(sy), int(ey)
        for y in range(sy_int, ey_int + 1):
            start_m = start_month_idx if y == sy_int else 1
            end_m = end_month_idx if y == ey_int else 12
            if sy_int == ey_int:
                start_m = start_month_idx
                end_m = end_month_idx
            
            for m in range(start_m, end_m + 1):
                m_prefix = MONTH_NAMES[m-1][:3] + "%"
                valid_ym_conds.append("([month] LIKE ? AND [year]=?)")
                par.extend([m_prefix, str(y)])
        
        cond = []
        if valid_ym_conds:
            cond.append(f"({' OR '.join(valid_ym_conds)})")
        else:
            cond.append("1=0")

        if u   != "All": cond.append("company_unit=?"); par.append(u)
        if cat != "All": cond.append("category=?");     par.append(cat)
        if typ != "All": cond.append("type=?");          par.append(typ)
        if sub != "All": cond.append("sub_type=?");      par.append(sub)
        where = "WHERE " + " AND ".join(cond)

        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute(
                f"""SELECT company_unit, entry_date, month, year,
                           category, type, sub_type, unit, value,
                           ISNULL(remarks,''), ISNULL(document,''), email, id
                    FROM water_wastewater_records {where}
                    ORDER BY entry_date DESC""",
                par
            )
            rows = cur.fetchall()
            conn.close()

            self.view_table.setRowCount(0)
            tot = abs_tot = con_tot = ww_tot = 0.0

            for ri, r in enumerate(rows):
                self.view_table.insertRow(ri)
                vals = list(r)
                qty = float(vals[8] or 0)
                tot += qty
                cat_val = str(vals[4] or "")
                if cat_val == "Water Abstraction":  abs_tot += qty
                elif cat_val == "Water Consumption": con_tot += qty
                elif cat_val == "Wastewater":        ww_tot  += qty

                # Display order matches view_table columns:
                # Unit | Month | Year | Category | Type | SubType
                # Unit(m³) | Qty | Remarks | Document | Email | ID
                display = [
                    vals[0],          # Unit
                    vals[2],          # Month
                    vals[3],          # Year
                    vals[4],          # Category
                    vals[5] or "",    # Type
                    vals[6] or "",    # Sub Type
                    vals[7] or "m³",  # Unit m³
                    f"{qty:.4f}",     # Quantity
                    vals[9],          # Remarks
                    vals[10],         # Document
                    vals[11],         # Email
                    str(vals[12]),    # ID
                ]

                for ci, v in enumerate(display):
                    txt = str(v) if v is not None else ""
                    full_path = ""
                    if ci == 9:          # Document column
                        full_path = txt
                        txt = os.path.basename(txt) if txt else ""
                    item = QTableWidgetItem(txt)
                    if ci == 9 and txt:
                        item.setData(Qt.ItemDataRole.UserRole, full_path)
                        item.setForeground(QColor(PRIMARY))
                    self.view_table.setItem(ri, ci, item)

            self.kpi_total.set_value(f"{tot:,.2f}")
            self.kpi_abs.set_value(f"{abs_tot:,.2f}")
            self.kpi_con.set_value(f"{con_tot:,.2f}")
            self.kpi_ww.set_value(f"{ww_tot:,.2f}")

        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Database error in refresh_view: {exc}")

    def clear_view_filters(self):
        self.v_unit.setCurrentIndex(0)
        self.v_cat.setCurrentIndex(0)
        self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_year.setCurrentText(str(datetime.now().year))
        self.refresh_view()

    def delete_entry(self):
        r = self.view_table.currentRow()
        if r < 0: return
        rid = self.view_table.item(r, 11).text()
        if (QMessageBox.question(self, "Confirm", "Delete this record?")
                == QMessageBox.StandardButton.Yes):
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("DELETE FROM water_wastewater_records WHERE id=?", (rid,))
                conn.commit(); conn.close(); self.refresh_view()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))

    def edit_entry(self):
        r = self.view_table.currentRow()
        if r < 0: return
        dlg = QDialog(self); dlg.setWindowTitle("Edit Water Record")
        gl = QGridLayout(dlg)
        gl.setContentsMargins(20, 20, 20, 20); gl.setSpacing(12)
        inputs = {}
        # Editable: Company Unit(0), Type(4), Sub Type(5), Qty(7), Remarks(8)
        fields = [
            ("Company Unit", 0),
            ("Type",         4),
            ("Sub Type",     5),
            ("Quantity (m³)", 7),
            ("Remarks",      8),
        ]
        for i, (label, col) in enumerate(fields):
            gl.addWidget(QLabel(label), i, 0)
            inp = QLineEdit(self.view_table.item(r, col).text())
            gl.addWidget(inp, i, 1); inputs[label] = (inp, col)

        btn = QPushButton("Save Changes"); gl.addWidget(btn, len(fields), 0, 1, 2)

        def _save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute(
                    """UPDATE water_wastewater_records
                       SET company_unit=?, type=?, sub_type=?, value=?, remarks=?
                       WHERE id=?""",
                    (
                        inputs["Company Unit"][0].text(),
                        inputs["Type"][0].text(),
                        inputs["Sub Type"][0].text(),
                        float(inputs["Quantity (m³)"][0].text() or 0),
                        inputs["Remarks"][0].text(),
                        self.view_table.item(r, 11).text()
                    )
                )
                conn.commit(); conn.close(); dlg.accept(); self.refresh_view()
            except Exception as exc:
                QMessageBox.critical(dlg, "Error", str(exc))

        btn.clicked.connect(_save); dlg.exec()

    def export_data(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export Data", "", "Excel (*.xlsx)")
        if not p: return
        nc = self.view_table.columnCount()
        data = [
            [self.view_table.item(i, j).text() for j in range(nc)]
            for i in range(self.view_table.rowCount())
        ]
        headers = ["Unit","Date","Month","Year","Category","Type","Sub Type",
                   "Unit (m³)","Quantity","Remarks","Document","Email","ID"]
        pd.DataFrame(data, columns=headers).to_excel(p, index=False)
        QMessageBox.information(self, "Done", "Data exported successfully.")

    def import_water_excel(self):
        """
        Import water/wastewater records from an Excel file.

        Minimum required columns:
            month | year | company_unit | category | type | value

        Optional columns:
            entry_date | sub_type | unit | remarks | document

        category values: Water Abstraction | Water Consumption | Wastewater
        type values:     Borewell | Municipal Supply | Production Use | Domestic Use | ETP | STP
        """
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Water Data from Excel", "",
            "Excel Files (*.xlsx *.xls)"
        )
        if not path:
            return

        try:
            df = pd.read_excel(path)
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Could not read file:\n{e}")
            return

        if df.empty:
            QMessageBox.warning(self, "Empty File", "The selected file contains no data.")
            return

        # Normalise column names to snake_case
        df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]

        required = {"company_unit", "month", "year", "category", "type", "value"}
        missing = required - set(df.columns)
        if missing:
            QMessageBox.warning(
                self, "Missing Columns",
                f"The file is missing required columns:\n  {', '.join(sorted(missing))}\n\n"
                "Required: month, year, company_unit, category, type, value\n\n"
                "Optional: entry_date, sub_type, unit, remarks, document\n\n"
                "category: Water Abstraction | Water Consumption | Wastewater\n"
                "type: Borewell | Municipal Supply | Production Use | Domestic Use | ETP | STP"
            )
            return

        def _safe_str(val, default=""):
            if val is None: return default
            s = str(val).strip()
            return default if s.lower() in ("nan", "none", "null", "") else s

        def _safe_float(val, default=0.0):
            try:
                if val is None or (isinstance(val, float) and pd.isna(val)): return default
                return float(val)
            except (ValueError, TypeError): return default

        email = getattr(self.controller, "current_user", "")
        rows, errors = [], []

        for idx, row in df.iterrows():
            try:
                raw_date = row.get("entry_date", None)
                if raw_date is None or (isinstance(raw_date, float) and pd.isna(raw_date)):
                    entry_date = datetime.now().strftime("%Y-%m-%d")
                elif hasattr(raw_date, "strftime"):
                    entry_date = raw_date.strftime("%Y-%m-%d")
                else:
                    s = str(raw_date).strip()
                    entry_date = s[:10] if s and s.lower() not in ("nan", "none", "null") else datetime.now().strftime("%Y-%m-%d")

                month        = _safe_str(row.get("month", ""))
                year         = _safe_str(row.get("year", ""))
                company_unit = _safe_str(row.get("company_unit", ""))
                category     = _safe_str(row.get("category", ""))
                row_type     = _safe_str(row.get("type", ""))
                sub_type     = _safe_str(row.get("sub_type", ""), default="")
                unit         = _safe_str(row.get("unit", ""), default="m³")
                remarks      = _safe_str(row.get("remarks", ""), default="")
                document     = _safe_str(row.get("document", ""), default="")
                value        = float(_safe_float(row.get("value", 0.0)))

                rows.append((
                    email, entry_date, month, year, company_unit,
                    category,   # category
                    row_type,   # name column
                    row_type,   # type column
                    sub_type,   # sub_type
                    unit,       # unit
                    value,      # value
                    remarks,    # remarks
                    document,   # document
                ))
            except Exception as e:
                errors.append(f"Row {idx + 2}: {e}")

        if not rows:
            QMessageBox.warning(self, "No Data", "No valid rows found to import.")
            return

        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            failed = []
            for i, r in enumerate(rows):
                try:
                    cur.execute(
                        """INSERT INTO water_wastewater_records
                           (email, entry_date, month, year, company_unit,
                            category, name, type, sub_type, unit, value,
                            remarks, document, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,GETDATE())""",
                        r
                    )
                except Exception as row_err:
                    failed.append(f"Row {i + 1}: {row_err}")
            conn.commit()

            # ── Auto-calculate and insert totals per (company_unit, month, year) ──
            try:
                cur.execute("""
                    SELECT DISTINCT company_unit, month, year, email, entry_date
                    FROM water_wastewater_records
                    WHERE category = 'Water Abstraction'
                """)
                combos = cur.fetchall()
                for cu, mo, yr, em, ed in combos:
                    # Borewell value
                    cur.execute("""
                        SELECT ISNULL(SUM(value),0) FROM water_wastewater_records
                        WHERE company_unit=? AND month=? AND year=? AND category='Water Abstraction'
                          AND type='Borewell'
                    """, (cu, mo, yr))
                    bw_val = float(cur.fetchone()[0] or 0)
                    # Municipal Meter 1 + Meter 2
                    cur.execute("""
                        SELECT ISNULL(SUM(value),0) FROM water_wastewater_records
                        WHERE company_unit=? AND month=? AND year=? AND category='Water Abstraction'
                          AND type='Municipal Supply'
                    """, (cu, mo, yr))
                    mw_val = float(cur.fetchone()[0] or 0)
                    total_val = bw_val + mw_val
                    if total_val > 0:
                        # Delete any existing auto-calc total for this combo
                        cur.execute("""
                            DELETE FROM water_wastewater_records
                            WHERE company_unit=? AND month=? AND year=?
                              AND category='Water Abstraction'
                              AND type='Total (Borewell + Municipal)'
                              AND remarks='(auto-calculated)'
                        """, (cu, mo, yr))
                        cur.execute("""
                            INSERT INTO water_wastewater_records
                            (email, entry_date, month, year, company_unit,
                             category, name, type, sub_type, unit, value,
                             remarks, document, created_at)
                            VALUES (?,?,?,?,?,'Water Abstraction',
                                    'Total (Borewell + Municipal)',
                                    'Total (Borewell + Municipal)',
                                    '','m³',?,
                                    '(auto-calculated)','',GETDATE())
                        """, (em, ed, mo, yr, cu, total_val))

                # Water Consumption totals per combo
                cur.execute("""
                    SELECT DISTINCT company_unit, month, year, email, entry_date
                    FROM water_wastewater_records
                    WHERE category = 'Water Consumption'
                """)
                cons_combos = cur.fetchall()
                for cu, mo, yr, em, ed in cons_combos:
                    for main_type, sub_list, total_sub in [
                        ("Production Use",
                         ["Washing + Boiler", "Other Operations"],
                         "Total(Washing + Boiler + Other Operations) "),
                        ("Domestic Use",
                         ["RO + Toilets", "Other Operations"],
                         "Total(RO + Toilets + Other Operations)"),
                    ]:
                        cur.execute("""
                            SELECT ISNULL(SUM(value),0) FROM water_wastewater_records
                            WHERE company_unit=? AND month=? AND year=?
                              AND category='Water Consumption' AND type=?
                              AND sub_type NOT LIKE 'Total%'
                              AND remarks != '(auto-calculated)'
                        """, (cu, mo, yr, main_type))
                        sub_total = float(cur.fetchone()[0] or 0)
                        if sub_total > 0:
                            cur.execute("""
                                DELETE FROM water_wastewater_records
                                WHERE company_unit=? AND month=? AND year=?
                                  AND category='Water Consumption' AND type=?
                                  AND sub_type LIKE 'Total%'
                                  AND remarks='(auto-calculated)'
                            """, (cu, mo, yr, main_type))
                            cur.execute("""
                                INSERT INTO water_wastewater_records
                                (email, entry_date, month, year, company_unit,
                                 category, name, type, sub_type, unit, value,
                                 remarks, document, created_at)
                                VALUES (?,?,?,?,?,
                                        'Water Consumption',?,?,?,'m³',?,
                                        '(auto-calculated)','',GETDATE())
                            """, (em, ed, mo, yr, cu,
                                  main_type, main_type, total_sub, sub_total))
                conn.commit()
            except Exception as calc_err:
                logging.error(f"Water import auto-calc error: {calc_err}")

            conn.close()

            imported = len(rows) - len(failed)
            msg = f"✅  Imported {imported} of {len(rows)} record(s) successfully."
            if failed:
                msg += f"\n\n⚠️  {len(failed)} row(s) failed:\n" + "\n".join(failed[:10])
            if errors:
                msg += f"\n\n⚠️  {len(errors)} row(s) skipped:\n" + "\n".join(errors[:10])
            QMessageBox.information(self, "Import Complete", msg)
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Database error:\n{e}")

    def _on_water_tab_changed(self, index):
        if index == 2:
            self._refresh_water_analysis()

    def about_to_show(self):
        self.refresh_view()
        is_admin = (getattr(self.controller, "user_role", "") == "Admin")
        self.edit_btn.setVisible(is_admin)
        self.delete_btn.setVisible(is_admin)
        self.w_imp_btn.setVisible(is_admin)

    def _build_water_analysis(self):
        """Dashboard analysis tab for Water & Wastewater page."""
        if self.analysis_tab.layout():
            return
        from PyQt6.QtCore import QEvent as _QEvent

        class _WF(QWidget):
            def __init__(self, sa): super().__init__(); self._sa = sa
            def eventFilter(self, obj, event):
                if event.type() == _QEvent.Type.Wheel:
                    self._sa.verticalScrollBar().setValue(self._sa.verticalScrollBar().value() - event.angleDelta().y())
                    return True
                return False

        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        self._ww_wf = _WF(scroll); scroll.viewport().installEventFilter(self._ww_wf)
        root = QVBoxLayout(self.analysis_tab); root.setContentsMargins(0,0,0,0); root.addWidget(scroll)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(16,16,16,16); bl.setSpacing(14)
        scroll.setWidget(body)

        # ── Filter bar ──
        fc = create_card(); fl = QHBoxLayout(fc); fl.setContentsMargins(16,10,16,10); fl.setSpacing(14)
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        def _col(lbl, w):
            vb = QVBoxLayout(); vb.setSpacing(3); lb = QLabel(lbl.upper()); lb.setStyleSheet(_s)
            vb.addWidget(lb); vb.addWidget(w); fl.addLayout(vb)
        self.ww_unit = QComboBox(); self.ww_unit.addItems(["All"]+system_config["units"])
        self.ww_cat  = QComboBox(); self.ww_cat.addItems(["All","Water Abstraction","Water Consumption","Wastewater"])
        self.ww_year = QComboBox(); self.ww_year.addItems(["All"]+[str(y) for y in range(2020,2032)])
        _col("Unit", self.ww_unit); _col("Category", self.ww_cat); _col("Year", self.ww_year)
        upd_btn = QPushButton("🔄  Update"); upd_btn.setMinimumHeight(40); upd_btn.setObjectName("AccentBtn")
        upd_btn.clicked.connect(self._refresh_water_analysis); fl.addWidget(upd_btn)
        rst_btn = QPushButton("Reset"); rst_btn.setMinimumHeight(40)
        rst_btn.clicked.connect(lambda: [w.setCurrentIndex(0) for w in (self.ww_unit,self.ww_cat,self.ww_year)] or self._refresh_water_analysis())
        fl.addWidget(rst_btn); fl.addStretch(); bl.addWidget(fc)

        P = ["#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6","#DC2626","#0891B2"]
        def _mkpi(lbl, sub, color):
            c = QFrame(); c.setStyleSheet(f"QFrame{{background:{CARD_COLOR};border-radius:{CARD_RADIUS};border:1.5px solid {BORDER_COLOR};}}")
            c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed); c.setFixedHeight(100)
            vl = QVBoxLayout(c); vl.setContentsMargins(16,12,16,12); vl.setSpacing(2)
            bar = QFrame(); bar.setFixedHeight(4); bar.setStyleSheet(f"background:{color};border-radius:2px;border:none;"); vl.addWidget(bar)
            val = QLabel("—"); val.setFont(QFont(FONT_FAMILY,17,QFont.Weight.Bold)); val.setStyleSheet(f"color:{color};border:none;")
            nm  = QLabel(lbl); nm.setFont(QFont(FONT_FAMILY,9,QFont.Weight.Bold)); nm.setStyleSheet(f"color:{TEXT_MUTED};border:none;")
            sb  = QLabel(sub); sb.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;border:none;")
            vl.addWidget(val); vl.addWidget(nm); vl.addWidget(sb); return c, val

        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)
        self._ww_kpi_total, self._ww_kv_total = _mkpi("TOTAL WATER (m³)",    "All categories",        P[0])
        self._ww_kpi_abs,   self._ww_kv_abs   = _mkpi("ABSTRACTION (m³)",    "Borewell+Municipal",    P[1])
        self._ww_kpi_con,   self._ww_kv_con   = _mkpi("CONSUMPTION (m³)",    "Production+Domestic",   P[2])
        self._ww_kpi_ww,    self._ww_kv_ww    = _mkpi("WASTEWATER (m³)",     "ETP+STP",               P[4])
        self._ww_kpi_topunit,self._ww_kv_topunit=_mkpi("TOP UNIT",           "Highest water use",     P[3])
        self._ww_kpi_ratio, self._ww_kv_ratio = _mkpi("RECYCLE RATIO",       "Recycled/Wastewater",   P[2])
        for c in (self._ww_kpi_total, self._ww_kpi_abs, self._ww_kpi_con, self._ww_kpi_ww, self._ww_kpi_topunit, self._ww_kpi_ratio):
            kpi_row.addWidget(c)
        bl.addLayout(kpi_row)

        if MATPLOTLIB_AVAILABLE:
            self._ww_chart_tabs = QTabWidget()
            for title, fn, an in [
                ("Monthly by Category","ww_fig1","ww_ax1"),
                ("By Unit",             "ww_fig2","ww_ax2"),
                ("Category Share",      "ww_fig3","ww_ax3"),
                ("Yearly Trend",        "ww_fig4","ww_ax4"),
                ("Wastewater Detail",   "ww_fig5","ww_ax5"),
            ]:
                tab = QWidget(); tl = QVBoxLayout(tab); tl.setContentsMargins(8,8,8,8)
                fig = Figure(figsize=(12,5), dpi=100); fig.patch.set_facecolor("#FFFFFF")
                ax = fig.add_subplot(111); fig.subplots_adjust(left=0.08,right=0.97,top=0.88,bottom=0.20)
                canvas = FigureCanvasQTAgg(fig); canvas.setMinimumHeight(320); canvas.setMaximumHeight(360)
                canvas.installEventFilter(self._ww_wf)
                tl.addWidget(canvas); setattr(self,fn,fig); setattr(self,an,ax); setattr(self,fn+"_canvas",canvas)
                self._ww_chart_tabs.addTab(tab, title)
            bl.addWidget(self._ww_chart_tabs)

        ins_c = create_card(bl); il = QVBoxLayout(ins_c); il.setContentsMargins(16,14,16,14)
        il.addWidget(make_section_label("💧  Water Insights"))
        ir = QHBoxLayout(); ir.setSpacing(12)
        for attr, title in [("_ww_ins1","General Insights"),("_ww_ins2","Category Breakdown")]:
            f = QFrame(); f.setStyleSheet(f"QFrame{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};border-radius:8px;padding:4px;}}")
            vl = QVBoxLayout(f); vl.setContentsMargins(8,8,8,8)
            t = QLabel(title); t.setFont(QFont(FONT_FAMILY,10,QFont.Weight.Bold)); t.setStyleSheet(f"color:{PRIMARY};border:none;")
            v = QLabel("—"); v.setWordWrap(True); v.setStyleSheet(f"color:{TEXT_SECONDARY};border:none;font-size:11px;")
            vl.addWidget(t); vl.addWidget(v); ir.addWidget(f, stretch=1); setattr(self, attr, v)
        il.addLayout(ir)

    def _ax_style_ww(self, ax, title="", xlabel="", ylabel=""):
        ax.set_facecolor("#F8FAFC"); ax.tick_params(colors="#64748B", labelsize=9)
        for sp in ax.spines.values(): sp.set_color("#E2E8F0"); sp.set_linewidth(0.8)
        if title: ax.set_title(title, fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        if xlabel: ax.set_xlabel(xlabel, fontsize=9, color="#64748B", labelpad=6)
        if ylabel: ax.set_ylabel(ylabel, fontsize=9, color="#64748B", labelpad=6)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1"); ax.xaxis.grid(False); ax.set_axisbelow(True)

    def _refresh_water_analysis(self):
        u = self.ww_unit.currentText(); cat = self.ww_cat.currentText(); yr = self.ww_year.currentText()
        cond = []; par = []
        if u != "All": cond.append("company_unit=?"); par.append(u)
        if cat != "All": cond.append("category=?"); par.append(cat)
        if yr != "All": cond.append("year=?"); par.append(yr)
        where = ("WHERE " + " AND ".join(cond)) if cond else ""
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            sql_w = ("SELECT company_unit, month, year, category, "
                     "ISNULL(type,'') AS type, ISNULL(sub_type,'') AS sub_type, "
                     "ISNULL(value,0) AS value "
                     f"FROM water_wastewater_records {where} ORDER BY year, month")
            cur.execute(sql_w, par)
            rows = [tuple(r) for r in cur.fetchall()]; conn.close()
        except Exception as e:
            QMessageBox.critical(self,"Error",str(e)); return

        if not rows:
            for lbl in (self._ww_kv_total,self._ww_kv_abs,self._ww_kv_con,self._ww_kv_ww,self._ww_kv_topunit,self._ww_kv_ratio):
                lbl.setText("0.00")
            self._ww_ins1.setText("No data for selected filters."); return

        import pandas as _pd
        df = _pd.DataFrame(rows, columns=["unit","month","year","category","type","sub_type","value"])
        df["value"] = _pd.to_numeric(df["value"], errors="coerce").fillna(0)
        df["year"] = df["year"].astype(str)
        month_order = {m:i for i,m in enumerate(MONTH_NAMES,1)}
        df["month_num"] = df["month"].map(month_order).fillna(99).astype(int)

        total = df["value"].sum()
        abs_t = df[df["category"]=="Water Abstraction"]["value"].sum()
        con_t = df[df["category"]=="Water Consumption"]["value"].sum()
        ww_t  = df[df["category"]=="Wastewater"]["value"].sum()
        recycled = df[(df["category"]=="Wastewater")&(df["sub_type"].str.lower()=="recycled")]["value"].sum() if not df.empty else 0
        ratio = (recycled/ww_t*100) if ww_t>0 else 0
        ug = df.groupby("unit")["value"].sum()
        top_unit = ug.idxmax() if not ug.empty else "—"

        self._ww_kv_total.setText(f"{total:,.2f}")
        self._ww_kv_abs.setText(f"{abs_t:,.2f}")
        self._ww_kv_con.setText(f"{con_t:,.2f}")
        self._ww_kv_ww.setText(f"{ww_t:,.2f}")
        self._ww_kv_topunit.setText(str(top_unit))
        self._ww_kv_ratio.setText(f"{ratio:.1f}%")

        self._ww_ins1.setText(f"{len(df):,} records · {df['unit'].nunique()} unit(s)\nAbstraction: {abs_t:,.2f} m³\nConsumption: {con_t:,.2f} m³\nWastewater: {ww_t:,.2f} m³\nRecycle ratio: {ratio:.1f}%")
        cg = df.groupby("category")["value"].sum()
        self._ww_ins2.setText(cg.apply(lambda v:f"{v:,.2f} m³").to_string() if not cg.empty else "—")

        if not MATPLOTLIB_AVAILABLE: return
        P = ["#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6","#DC2626","#0891B2"]

        def _fin(fig, canvas):
            try: fig.tight_layout(rect=[0,0,1,0.94])
            except: pass
            canvas.draw()

        # Chart 1: Monthly stacked by category
        self.ww_ax1.clear()
        grp = df.groupby(["month_num","month","category"])["value"].sum().reset_index().sort_values("month_num")
        m_pairs = grp[["month_num","month"]].drop_duplicates().sort_values("month_num")
        months_s = m_pairs["month"].tolist(); cats = ["Water Abstraction","Water Consumption","Wastewater"]
        cat_colors = {"Water Abstraction": P[0], "Water Consumption": P[2], "Wastewater": P[1]}
        x = list(range(len(months_s))); bottom = [0.0]*len(months_s)
        for cat_n in cats:
            clr = cat_colors.get(cat_n, P[4])
            vals = [float(grp[(grp["month"]==m)&(grp["category"]==cat_n)]["value"].sum()) for m in months_s]
            if any(v>0 for v in vals):
                self.ww_ax1.bar(x, vals, bottom=bottom, label=cat_n, color=clr, alpha=0.9, width=0.65, edgecolor="white")
                bottom = [b+v for b,v in zip(bottom,vals)]
        self.ww_ax1.set_xticks(x); self.ww_ax1.set_xticklabels(months_s, rotation=35, ha="right", fontsize=9)
        self._ax_style_ww(self.ww_ax1, "Monthly Water Volume by Category (m³)", "Month", "m³")
        self.ww_ax1.legend(fontsize=8, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.ww_fig1, self.ww_fig1_canvas)

        # Chart 2: By Unit horizontal bar
        self.ww_ax2.clear()
        ug2 = df.groupby("unit")["value"].sum().sort_values(ascending=True)
        if not ug2.empty:
            bars = self.ww_ax2.barh(ug2.index.tolist(), ug2.values.tolist(), color=[P[i%len(P)] for i in range(len(ug2))], alpha=0.9, height=0.55, edgecolor="white")
            mx = ug2.max()
            for bar,v in zip(bars,ug2.values):
                if v <= 0: continue
                self.ww_ax2.text(bar.get_width()+mx*0.015, bar.get_y()+bar.get_height()/2, f"{v:,.2f} m³", va="center", ha="left", fontsize=9, color="#334155", fontweight="600")
            self.ww_ax2.set_xlim(0, max(mx*1.22, 1e-9))
        self._ax_style_ww(self.ww_ax2, "Total Water Volume by Company Unit (m³)", ylabel=""); self.ww_ax2.set_xlabel("m³", fontsize=9, color="#64748B")
        _fin(self.ww_fig2, self.ww_fig2_canvas)

        # Chart 3: Pie by category
        self.ww_ax3.clear()
        csum = df.groupby("category")["value"].sum()
        if not csum.empty:
            ccolors = [cat_colors.get(c, P[0]) for c in csum.index]
            self.ww_ax3.pie(csum.values, labels=csum.index.tolist(), autopct="%1.1f%%", colors=ccolors, startangle=90, pctdistance=0.82, wedgeprops={"edgecolor":"white","linewidth":1.5})
        self.ww_ax3.set_title("Water Category Distribution", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        _fin(self.ww_fig3, self.ww_fig3_canvas)

        # Chart 4: Yearly trend
        self.ww_ax4.clear()
        yg = df.groupby(["year","category"])["value"].sum().reset_index().sort_values("year")
        years4 = sorted(yg["year"].unique()); cats4 = ["Water Abstraction","Water Consumption","Wastewater"]
        n_c = len([c for c in cats4 if c in yg["category"].unique()]); w4 = min(0.7/max(n_c,1),0.3); x4 = list(range(len(years4)))
        si = 0
        for cat_n in cats4:
            if cat_n not in yg["category"].unique(): continue
            vals = [float(yg[(yg["year"]==y)&(yg["category"]==cat_n)]["value"].sum()) if not yg[(yg["year"]==y)&(yg["category"]==cat_n)].empty else 0.0 for y in years4]
            offset = (si - n_c/2 + 0.5)*w4
            self.ww_ax4.bar([xi+offset for xi in x4], vals, width=w4*0.9, label=cat_n, color=cat_colors.get(cat_n,P[si%len(P)]), alpha=0.9, edgecolor="white")
            si += 1
        self.ww_ax4.set_xticks(x4); self.ww_ax4.set_xticklabels(years4, fontsize=10)
        self._ax_style_ww(self.ww_ax4, "Annual Water Volume by Category (m³)", "Year", "m³")
        self.ww_ax4.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.ww_fig4, self.ww_fig4_canvas)

        # Chart 5: Wastewater sub-type breakdown
        self.ww_ax5.clear()
        wdf = df[df["category"]=="Wastewater"]
        if not wdf.empty:
            wg = wdf.groupby("sub_type")["value"].sum().sort_values(ascending=True)
            if not wg.empty:
                bars5 = self.ww_ax5.barh(wg.index.tolist(), wg.values.tolist(), color=[P[i%len(P)] for i in range(len(wg))], alpha=0.9, height=0.55, edgecolor="white")
                mx5 = wg.max()
                for bar,v in zip(bars5,wg.values):
                    if v <= 0: continue
                self.ww_ax5.text(bar.get_width()+mx5*0.015, bar.get_y()+bar.get_height()/2, f"{v:,.2f}", va="center", ha="left", fontsize=9, color="#334155")
                self.ww_ax5.set_xlim(0, max(mx5*1.22, 1e-9))
        self._ax_style_ww(self.ww_ax5, "Wastewater by Sub-Type (m³)", ylabel=""); self.ww_ax5.set_xlabel("m³", fontsize=9, color="#64748B")
        _fin(self.ww_fig5, self.ww_fig5_canvas)
# ─────────────────────────────────────────────────────────────
class RefrigerantPage(QWidget):
    """
    Refrigerant data entry and reporting page.
    """
    def __init__(self, parent, controller):
        super().__init__(parent)
        self.controller = controller
        self.entry_rows = []

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        hdr = GradientHeader(
            "Refrigerant",
            "Fugitive emission tracking for cooling agents"
        )
        hdr.setFixedHeight(80)
        lay.addWidget(hdr)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs, stretch=1)

        # TAB 1 - DATA ENTRY
        self.entry_sc = QScrollArea()
        self.entry_sc.setWidgetResizable(True)
        self.entry_sc.setFrameShape(QFrame.Shape.NoFrame)
        self.entry_sc.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.entry_sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tabs.addTab(self.entry_sc, "📝  Data Entry")

        self.entry_w = QWidget()
        self.entry_w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        sc_lay = QVBoxLayout(self.entry_w)
        sc_lay.setContentsMargins(24, 24, 24, 24)
        sc_lay.setSpacing(20)
        self.entry_sc.setWidget(self.entry_w)

        # Selection Header Card
        _cap = (f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;")
        self.sel_card = create_card()
        sc_lay.addWidget(self.sel_card)
        sel_g = QGridLayout(self.sel_card)
        sel_g.setContentsMargins(20, 14, 20, 14)
        sel_g.setHorizontalSpacing(16)
        sel_g.setVerticalSpacing(6)

        for col, txt in enumerate(["COMPANY UNIT", "MONTH", "YEAR", "DATE"]):
            lb = QLabel(txt, self.sel_card); lb.setStyleSheet(_cap)
            sel_g.addWidget(lb, 0, col)

        self.unit_sel = QComboBox(self.sel_card)
        self.unit_sel.addItems(system_config["units"])
        self.unit_sel.setFixedHeight(42)
        sel_g.addWidget(self.unit_sel, 1, 0)

        self.mon_sel = QComboBox(self.sel_card)
        self.mon_sel.addItems(MONTH_NAMES)
        self.mon_sel.setCurrentIndex(datetime.now().month - 1)
        self.mon_sel.setFixedHeight(42)
        sel_g.addWidget(self.mon_sel, 1, 1)

        self.year_sel = QComboBox(self.sel_card)
        self.year_sel.addItems([str(y) for y in range(2020, 2032)])
        self.year_sel.setCurrentText(str(datetime.now().year))
        self.year_sel.setFixedHeight(42)
        sel_g.addWidget(self.year_sel, 1, 2)

        self.date_sel = QDateEdit(self.sel_card)
        self.date_sel.setCalendarPopup(True)
        self.date_sel.setDate(QDate.currentDate())
        self.date_sel.setFixedHeight(42)
        sel_g.addWidget(self.date_sel, 1, 3)

        for c in range(4):
            sel_g.setColumnStretch(c, 1)

        # Table Grid Card
        self.form_card = create_card()
        sc_lay.addWidget(self.form_card)
        f_lay = QVBoxLayout(self.form_card); f_lay.setContentsMargins(24,20,24,20); f_lay.setSpacing(16)
        f_lay.addWidget(make_section_label("Refrigerant fugitive emissions inventory"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(10)

        columns = ["Item", "Unit", "Quantity (kg)", "Remarks", "Evidence / Document"]
        for ci, h in enumerate(columns):
            hl = make_label_header(h); hl.setMinimumHeight(26)
            grid.addWidget(hl, 0, ci)

        sep = QFrame(self.form_card)
        sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{BORDER_COLOR};")
        grid.addWidget(sep, 1, 0, 1, 5)

        items_list = ["R-410 A", "R-22", "R-32"]
        for i, item_name in enumerate(items_list):
            grid_row = i + 2

            il = QLabel(item_name, self.form_card)
            il.setStyleSheet(f"font-weight:600;color:{TEXT_PRIMARY};font-size:13px;")
            grid.addWidget(il, grid_row, 0)

            ul = QLabel("kg", self.form_card)
            ul.setStyleSheet(f"color:{TEXT_MUTED};font-size:12px;")
            grid.addWidget(ul, grid_row, 1)

            val_edit = NumericLineEdit(val="", parent=self.form_card)
            val_edit.setPlaceholderText("0.00")
            val_edit.setMinimumSize(120, 42)
            grid.addWidget(val_edit, grid_row, 2)

            rem_edit = QLineEdit(self.form_card)
            rem_edit.setPlaceholderText("Notes...")
            rem_edit.setMinimumSize(130, 42)
            grid.addWidget(rem_edit, grid_row, 3)

            doc_lbl_w = QLabel("No file", self.form_card)
            doc_lbl_w.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
            doc_lbl_w.setMinimumWidth(80)

            up_btn = QPushButton("📎 Upload", self.form_card)
            up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            up_btn.setMinimumSize(90, 38)
            up_btn.setStyleSheet(self._upload_btn_style())

            doc_widget = QWidget(self.form_card)
            doc_widget.setMinimumWidth(200)
            dw_lay = QHBoxLayout(doc_widget)
            dw_lay.setContentsMargins(0, 0, 0, 0); dw_lay.setSpacing(8)
            dw_lay.addWidget(up_btn); dw_lay.addWidget(doc_lbl_w, stretch=1)
            grid.addWidget(doc_widget, grid_row, 4)
            grid.setRowMinimumHeight(grid_row, 52)

            row_idx = len(self.entry_rows)

            def _make_upload(dl_lbl, ridx, rstore):
                def _upload(_checked):
                    fp, _ = QFileDialog.getOpenFileName(
                        self, "Upload Document", "", "All Files (*.*)")
                    if fp:
                        u = self.unit_sel.currentText()
                        dt = self.date_sel.date().toString("yyyy-MM-dd")
                        saved = doc_manager.save_document(
                            fp, u, dt, "Refrigerant", rstore[ridx]["item"],
                            getattr(self.controller, "current_user", "")
                        )
                        rstore[ridx]["doc_path"] = saved
                        dl_lbl.setText(os.path.basename(saved))
                        dl_lbl.setStyleSheet(f"color:{SUCCESS};font-weight:700;font-size:11px;")
                return _upload

            up_btn.clicked.connect(_make_upload(doc_lbl_w, row_idx, self.entry_rows))

            self.entry_rows.append({
                "item": item_name,
                "unit": "kg",
                "val_widget": val_edit,
                "rem_widget": rem_edit,
                "doc_path": "",
                "doc_lbl": doc_lbl_w
            })

        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 0); grid.setColumnMinimumWidth(1, 45)
        grid.setColumnStretch(2, 2)
        grid.setColumnStretch(3, 3)
        grid.setColumnStretch(4, 2)
        f_lay.addLayout(grid)

        # Action Buttons
        self.btn_card = QWidget(self.entry_w)
        btn_lay = QHBoxLayout(self.btn_card)
        btn_lay.setContentsMargins(0, 8, 0, 8)
        btn_lay.setSpacing(12)

        save_btn = make_btn("✅  Save Refrigerant Data", SUCCESS, SUCCESS_HOVER)
        save_btn.setMinimumHeight(44); save_btn.setMinimumWidth(200)
        save_btn.clicked.connect(self.submit_refrigerant)

        clr_btn = QPushButton("🗑  Clear All")
        clr_btn.setMinimumHeight(44)
        clr_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {WARNING};
                border: 1.5px solid {WARNING}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{ background: #FEF3C7; }}
        """)
        clr_btn.clicked.connect(self.clear_all_fields)

        home_btn = QPushButton("← Home")
        home_btn.setMinimumHeight(44)
        home_btn.setStyleSheet(f"""
            QPushButton {{
                background: white; color: {TEXT_SECONDARY};
                border: 1.5px solid {BORDER_COLOR}; border-radius: 8px;
                padding: 9px 18px; font-weight: 600; font-size: 12px;
            }}
            QPushButton:hover {{
                background: {PRIMARY_LIGHT}; color: {PRIMARY};
                border-color: {PRIMARY};
            }}
        """)
        home_btn.clicked.connect(lambda: self.controller.show_frame("HomePage"))

        btn_lay.addWidget(save_btn)
        btn_lay.addWidget(clr_btn)
        btn_lay.addWidget(home_btn)
        btn_lay.addStretch()
        sc_lay.addWidget(self.btn_card)
        sc_lay.addStretch()

        # TAB 2 - DATA VIEW
        self.view_tab = QWidget()
        self.tabs.addTab(self.view_tab, "📊  Data View")
        self._build_view()

        # TAB 3 - ANALYSIS
        self.analysis_tab = QWidget()
        self.tabs.addTab(self.analysis_tab, "📈  Analysis")
        self._build_refrigerant_analysis()
        self.tabs.currentChanged.connect(self._on_refrigerant_tab_changed)

    @staticmethod
    def _upload_btn_style():
        return (
            f"QPushButton{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:6px;font-size:11px;font-weight:700;color:{TEXT_SECONDARY};"
            f"padding:0 10px;}}"
            f"QPushButton:hover{{background:{PRIMARY_LIGHT};border-color:{PRIMARY};"
            f"color:{PRIMARY};}}"
        )

    def _build_view(self):
        if self.view_tab.layout():
            return
        lay = QVBoxLayout(self.view_tab)
        lay.setContentsMargins(20, 20, 20, 20)
        lay.setSpacing(12)

        # Filters card
        filter_box = create_card()
        f_main = QVBoxLayout(filter_box)
        f_main.setContentsMargins(16, 12, 16, 12)
        f_main.setSpacing(10)

        fl = QHBoxLayout()
        fl.setSpacing(14)

        _lbl_s = (f"color:{TEXT_MUTED};font-size:9px;font-weight:700;"
                  f"letter-spacing:0.8px;border:none;")

        def _col(label, widget):
            vb = QVBoxLayout(); vb.setSpacing(4)
            lb = QLabel(label.upper()); lb.setStyleSheet(_lbl_s)
            vb.addWidget(lb); vb.addWidget(widget); fl.addLayout(vb)

        self.v_unit = QComboBox(); self.v_unit.addItems(["All"] + system_config["units"])
        self.v_item = QComboBox(); self.v_item.addItems(["All", "R-410 A", "R-22", "R-32"])
        
        self.v_s_mon = QComboBox()
        self.v_s_mon.addItems(MONTH_NAMES)
        self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_mon.setFixedHeight(42)

        self.v_s_year = QComboBox()
        self.v_s_year.addItems([str(y) for y in range(2020, 2032)])
        self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_s_year.setFixedHeight(42)

        self.v_e_mon = QComboBox()
        self.v_e_mon.addItems(MONTH_NAMES)
        self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_mon.setFixedHeight(42)

        self.v_e_year = QComboBox()
        self.v_e_year.addItems([str(y) for y in range(2020, 2032)])
        self.v_e_year.setCurrentText(str(datetime.now().year))
        self.v_e_year.setFixedHeight(42)

        _col("Unit", self.v_unit)
        _col("Item", self.v_item)
        _col("Start Month", self.v_s_mon)
        _col("Start Year", self.v_s_year)
        _col("End Month", self.v_e_mon)
        _col("End Year", self.v_e_year)

        fl.addStretch()
        f_main.addLayout(fl)

        bl = QHBoxLayout()
        bl.setSpacing(14)
        apply_btn = QPushButton("Apply Filter"); apply_btn.setMinimumHeight(40)
        apply_btn.setObjectName("AccentBtn"); apply_btn.clicked.connect(self.refresh_view)
        bl.addWidget(apply_btn)

        clr_btn = QPushButton("Clear Filter"); clr_btn.setMinimumHeight(40)
        clr_btn.clicked.connect(self.clear_view_filters); bl.addWidget(clr_btn)

        self.edit_btn = QPushButton("Edit Entry"); self.edit_btn.setMinimumHeight(40)
        self.edit_btn.clicked.connect(self.edit_entry); bl.addWidget(self.edit_btn)

        self.delete_btn = QPushButton("Delete Entry"); self.delete_btn.setMinimumHeight(40)
        self.delete_btn.setStyleSheet(f"color:{DANGER};")
        self.delete_btn.clicked.connect(self.delete_entry); bl.addWidget(self.delete_btn)

        exp_btn = QPushButton("Export"); exp_btn.setMinimumHeight(40)
        exp_btn.clicked.connect(self.export_data); bl.addWidget(exp_btn)

        self.r_imp_btn = QPushButton("📥 Import Excel"); self.r_imp_btn.setMinimumHeight(40)
        self.r_imp_btn.setObjectName("AccentBtn"); self.r_imp_btn.clicked.connect(self.import_refrigerant_excel); bl.addWidget(self.r_imp_btn)
        bl.addStretch()
        f_main.addLayout(bl)
        lay.addWidget(filter_box)

        # KPI row
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(15)
        self.kpi_total_qty = StatCard("Total Quantity (kg)", "0.00", PRIMARY)
        self.kpi_total_qty.setFixedSize(240, 90)
        kpi_row.addWidget(self.kpi_total_qty)
        kpi_row.addStretch()
        lay.addLayout(kpi_row)

        # Results table
        cols = ["Unit", "Month", "Year", "Date", "Item", "Unit (kg)", "Quantity (kg)", "Remarks", "Document", "Email", "ID"]
        self.view_table = QTableWidget(0, len(cols))
        self.view_table.setHorizontalHeaderLabels(cols)
        self.view_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.view_table.setAlternatingRowColors(True)
        self.view_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view_table.cellDoubleClicked.connect(
            lambda r, c: open_file(
                self.view_table.item(r, 8).data(Qt.ItemDataRole.UserRole)
            ) if c == 8 else None
        )
        lay.addWidget(self.view_table, stretch=1)

    def submit_refrigerant(self):
        email = getattr(self.controller, "current_user", "")
        unit = self.unit_sel.currentText()
        mon = self.mon_sel.currentText()
        year = self.year_sel.currentText()
        date = self.date_sel.date().toString("yyyy-MM-dd")

        recs = []
        for r in self.entry_rows:
            val_txt = r["val_widget"].text().strip()
            if not val_txt or float(val_txt or 0) == 0:
                continue
            rem_txt = r["rem_widget"].text().strip()
            qty = float(val_txt)

            recs.append((
                email, date, mon, year, unit,
                r["item"], r["unit"], qty, rem_txt, r["doc_path"]
            ))

        if not recs:
            QMessageBox.warning(self, "No Data", "Please enter at least one quantity before saving.")
            return

        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            cur.executemany(
                """INSERT INTO refrigerant_records
                   (email, entry_date, month, year, company_unit,
                    item, unit, quantity, remarks, document, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,GETDATE())""",
                recs
            )
            conn.commit()
            conn.close()
            QMessageBox.information(self, "Success", f"{len(recs)} record(s) saved successfully.")
            self.clear_all_fields()
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Save failed:\n{e}")

    def clear_all_fields(self):
        for r in self.entry_rows:
            r["val_widget"].clear()
            r["rem_widget"].clear()
            r["doc_path"] = ""
            r["doc_lbl"].setText("No file")
            r["doc_lbl"].setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")

    def refresh_view(self):
        u = self.v_unit.currentText()
        item_filt = self.v_item.currentText()
        sm = self.v_s_mon.currentText(); sy = self.v_s_year.currentText()
        em = self.v_e_mon.currentText(); ey = self.v_e_year.currentText()
 
        start_month_idx = MONTH_NAMES.index(sm) + 1
        end_month_idx = MONTH_NAMES.index(em) + 1
        
        valid_ym_conds = []
        par = []
        sy_int, ey_int = int(sy), int(ey)
        for y in range(sy_int, ey_int + 1):
            start_m = start_month_idx if y == sy_int else 1
            end_m = end_month_idx if y == ey_int else 12
            if sy_int == ey_int:
                start_m = start_month_idx
                end_m = end_month_idx
            
            for m in range(start_m, end_m + 1):
                m_prefix = MONTH_NAMES[m-1][:3] + "%"
                valid_ym_conds.append("([month] LIKE ? AND [year]=?)")
                par.extend([m_prefix, str(y)])
        
        cond = []
        if valid_ym_conds:
            cond.append(f"({' OR '.join(valid_ym_conds)})")
        else:
            cond.append("1=0")
 
        if u != "All":
            cond.append("company_unit = ?")
            par.append(u)
        if item_filt != "All":
            cond.append("item = ?")
            par.append(item_filt)
 
        where = "WHERE " + " AND ".join(cond)
 
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute(
                f"""SELECT company_unit, month, year, entry_date,
                           item, unit, quantity,
                           ISNULL(remarks,''), ISNULL(document,''), email, id
                    FROM refrigerant_records {where}
                    ORDER BY entry_date DESC""",
                par
            )
            rows = cur.fetchall()
            conn.close()
 
            self.view_table.setRowCount(0)
            tot_qty = 0.0
 
            for ri, r in enumerate(rows):
                self.view_table.insertRow(ri)
                qty = float(r[6] or 0)
                tot_qty += qty
 
                display = [
                    r[0],                                       # Unit
                    r[1],                                       # Month
                    r[2],                                       # Year
                    r[3].strftime("%Y-%m-%d") if hasattr(r[3], "strftime") else str(r[3]), # Date
                    r[4],                                       # Item
                    r[5] or "kg",                               # Unit kg
                    f"{qty:.2f}",                               # Quantity
                    r[7],                                       # Remarks
                    r[8],                                       # Document
                    r[9],                                       # Email
                    str(r[10]),                                 # ID
                ]
 
                for ci, v in enumerate(display):
                    txt = str(v) if v is not None else ""
                    full_path = ""
                    if ci == 8:
                        full_path = txt
                        txt = os.path.basename(txt) if txt else ""
                    item = QTableWidgetItem(txt)
                    if ci == 8 and txt:
                        item.setData(Qt.ItemDataRole.UserRole, full_path)
                        item.setForeground(QColor(PRIMARY))
                    self.view_table.setItem(ri, ci, item)
 
            self.kpi_total_qty.set_value(f"{tot_qty:,.2f}")
 
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Database error in refresh_view: {exc}")
 
    def clear_view_filters(self):
        self.v_unit.setCurrentIndex(0)
        self.v_item.setCurrentIndex(0)
        self.v_s_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_s_year.setCurrentText(str(datetime.now().year))
        self.v_e_mon.setCurrentIndex(datetime.now().month - 1)
        self.v_e_year.setCurrentText(str(datetime.now().year))
        self.refresh_view()

    def delete_entry(self):
        r = self.view_table.currentRow()
        if r < 0: return
        rid = self.view_table.item(r, 10).text()
        if QMessageBox.question(self, "Confirm", "Delete this record?") == QMessageBox.StandardButton.Yes:
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute("DELETE FROM refrigerant_records WHERE id=?", (rid,))
                conn.commit(); conn.close(); self.refresh_view()
            except Exception as exc:
                QMessageBox.critical(self, "Error", str(exc))

    def edit_entry(self):
        r = self.view_table.currentRow()
        if r < 0: return
        dlg = QDialog(self); dlg.setWindowTitle("Edit Refrigerant Record")
        gl = QGridLayout(dlg)
        gl.setContentsMargins(20, 20, 20, 20); gl.setSpacing(12)
        inputs = {}
        fields = [
            ("Company Unit", 0),
            ("Item",         4),
            ("Quantity (kg)", 6),
            ("Remarks",      7),
        ]
        for i, (label, col) in enumerate(fields):
            gl.addWidget(QLabel(label), i, 0)
            inp = QLineEdit(self.view_table.item(r, col).text())
            gl.addWidget(inp, i, 1); inputs[label] = inp

        btn = QPushButton("Save Changes"); gl.addWidget(btn, len(fields), 0, 1, 2)

        def _save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                qty = float(inputs["Quantity (kg)"].text() or 0)
                item_name = inputs["Item"].text().strip()

                cur.execute(
                    """UPDATE refrigerant_records
                       SET company_unit=?, item=?, quantity=?, remarks=?
                       WHERE id=?""",
                    (
                        inputs["Company Unit"].text(),
                        item_name,
                        qty,
                        inputs["Remarks"].text(),
                        self.view_table.item(r, 10).text()
                    )
                )
                conn.commit(); conn.close(); dlg.accept(); self.refresh_view()
            except Exception as exc:
                QMessageBox.critical(dlg, "Error", str(exc))

        btn.clicked.connect(_save); dlg.exec()

    def export_data(self):
        p, _ = QFileDialog.getSaveFileName(self, "Export Data", "", "Excel (*.xlsx)")
        if not p: return
        nc = self.view_table.columnCount()
        data = [
            [self.view_table.item(i, j).text() for j in range(nc)]
            for i in range(self.view_table.rowCount())
        ]
        headers = ["Unit", "Month", "Year", "Date", "Item", "Unit (kg)", "Quantity (kg)", "Remarks", "Document", "Email", "ID"]
        pd.DataFrame(data, columns=headers).to_excel(p, index=False)
        QMessageBox.information(self, "Done", "Data exported successfully.")

    def import_refrigerant_excel(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Refrigerant Data from Excel", "",
            "Excel Files (*.xlsx *.xls)"
        )
        if not path:
            return

        try:
            df = pd.read_excel(path)
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Could not read file:\n{e}")
            return

        if df.empty:
            QMessageBox.warning(self, "Empty File", "The selected file contains no data.")
            return

        df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]

        required = {"company_unit", "month", "year", "item", "quantity"}
        missing = required - set(df.columns)
        if missing:
            QMessageBox.warning(
                self, "Missing Columns",
                f"The file is missing required columns:\n  {', '.join(sorted(missing))}\n\n"
                "Required: month, year, company_unit, item, quantity\n\n"
                "Optional: entry_date, unit, remarks, document"
            )
            return

        def _safe_str(val, default=""):
            if val is None: return default
            s = str(val).strip()
            return default if s.lower() in ("nan", "none", "null", "") else s

        def _safe_float(val, default=0.0):
            try:
                if val is None or (isinstance(val, float) and pd.isna(val)): return default
                return float(val)
            except (ValueError, TypeError): return default

        email = getattr(self.controller, "current_user", "")
        rows, errors = [], []

        for idx, row in df.iterrows():
            try:
                raw_date = row.get("entry_date", None)
                if raw_date is None or (isinstance(raw_date, float) and pd.isna(raw_date)):
                    entry_date = datetime.now().strftime("%Y-%m-%d")
                elif hasattr(raw_date, "strftime"):
                    entry_date = raw_date.strftime("%Y-%m-%d")
                else:
                    s = str(raw_date).strip()
                    entry_date = s[:10] if s and s.lower() not in ("nan", "none", "null") else datetime.now().strftime("%Y-%m-%d")

                month        = _safe_str(row.get("month", ""))
                year         = _safe_str(row.get("year", ""))
                company_unit = _safe_str(row.get("company_unit", ""))
                item         = _safe_str(row.get("item", ""))
                unit         = _safe_str(row.get("unit", ""), default="kg")
                remarks      = _safe_str(row.get("remarks", ""), default="")
                document     = _safe_str(row.get("document", ""), default="")
                quantity     = float(_safe_float(row.get("quantity", 0.0)))

                rows.append((
                    email, entry_date, month, year, company_unit,
                    item, unit, quantity, remarks, document
                ))
            except Exception as e:
                errors.append(f"Row {idx + 2}: {e}")

        if not rows:
            QMessageBox.warning(self, "No Data", "No valid rows found to import.")
            return

        try:
            conn = get_db_connection()
            if not conn:
                raise Exception("Database connection not available.")
            cur = conn.cursor()
            failed = []
            for i, r in enumerate(rows):
                try:
                    cur.execute(
                        """INSERT INTO refrigerant_records
                           (email, entry_date, month, year, company_unit,
                            item, unit, quantity, remarks, document, created_at)
                           VALUES (?,?,?,?,?,?,?,?,?,?,GETDATE())""",
                        r
                    )
                except Exception as row_err:
                    failed.append(f"Row {i + 1}: {row_err}")
            conn.commit()
            conn.close()

            imported = len(rows) - len(failed)
            msg = f"✅  Imported {imported} of {len(rows)} record(s) successfully."
            if failed:
                msg += f"\n\n⚠️  {len(failed)} row(s) failed:\n" + "\n".join(failed[:10])
            if errors:
                msg += f"\n\n⚠️  {len(errors)} row(s) skipped:\n" + "\n".join(errors[:10])
            QMessageBox.information(self, "Import Complete", msg)
            self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self, "Import Error", f"Database error:\n{e}")

    def _on_refrigerant_tab_changed(self, index):
        if index == 2:
            self._refresh_refrigerant_analysis()

    def about_to_show(self):
        self.refresh_view()
        is_admin = (getattr(self.controller, "user_role", "") == "Admin")
        self.edit_btn.setVisible(is_admin)
        self.delete_btn.setVisible(is_admin)
        self.r_imp_btn.setVisible(is_admin)

    def _build_refrigerant_analysis(self):
        """Dashboard analysis tab for Refrigerant page."""
        if self.analysis_tab.layout():
            return
        from PyQt6.QtCore import QEvent as _QEvent

        class _WF(QWidget):
            def __init__(self, sa): super().__init__(); self._sa = sa
            def eventFilter(self, obj, event):
                if event.type() == _QEvent.Type.Wheel:
                    self._sa.verticalScrollBar().setValue(self._sa.verticalScrollBar().value() - event.angleDelta().y())
                    return True
                return False

        scroll = QScrollArea(); scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        self._ra_wf = _WF(scroll); scroll.viewport().installEventFilter(self._ra_wf)
        root = QVBoxLayout(self.analysis_tab); root.setContentsMargins(0,0,0,0); root.addWidget(scroll)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(16,16,16,16); bl.setSpacing(14)
        scroll.setWidget(body)

        # ── Filter bar ──
        fc = create_card(); fl = QHBoxLayout(fc); fl.setContentsMargins(16,10,16,10); fl.setSpacing(14)
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        def _col(lbl, w):
            vb = QVBoxLayout(); vb.setSpacing(3); lb = QLabel(lbl.upper()); lb.setStyleSheet(_s)
            vb.addWidget(lb); vb.addWidget(w); fl.addLayout(vb)
        self.ra_unit = QComboBox(); self.ra_unit.addItems(["All"]+system_config["units"])
        self.ra_item = QComboBox(); self.ra_item.addItems(["All","R-22","R-410A","R32"])
        self.ra_year = QComboBox(); self.ra_year.addItems(["All"]+[str(y) for y in range(2020,2032)])
        _col("Unit", self.ra_unit); _col("Refrigerant", self.ra_item); _col("Year", self.ra_year)
        upd_btn = QPushButton("🔄  Update"); upd_btn.setMinimumHeight(40); upd_btn.setObjectName("AccentBtn")
        upd_btn.clicked.connect(self._refresh_refrigerant_analysis); fl.addWidget(upd_btn)
        rst_btn = QPushButton("Reset"); rst_btn.setMinimumHeight(40)
        rst_btn.clicked.connect(lambda: [w.setCurrentIndex(0) for w in (self.ra_unit,self.ra_item,self.ra_year)] or self._refresh_refrigerant_analysis())
        fl.addWidget(rst_btn); fl.addStretch(); bl.addWidget(fc)

        P = ["#2563EB","#0EA5E9","#8B5CF6","#D97706","#059669","#DC2626","#0891B2"]
        def _mkpi(lbl, sub, color):
            c = QFrame(); c.setStyleSheet(f"QFrame{{background:{CARD_COLOR};border-radius:{CARD_RADIUS};border:1.5px solid {BORDER_COLOR};}}")
            c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed); c.setFixedHeight(100)
            vl = QVBoxLayout(c); vl.setContentsMargins(16,12,16,12); vl.setSpacing(2)
            bar = QFrame(); bar.setFixedHeight(4); bar.setStyleSheet(f"background:{color};border-radius:2px;border:none;"); vl.addWidget(bar)
            val = QLabel("—"); val.setFont(QFont(FONT_FAMILY,17,QFont.Weight.Bold)); val.setStyleSheet(f"color:{color};border:none;")
            nm  = QLabel(lbl); nm.setFont(QFont(FONT_FAMILY,9,QFont.Weight.Bold)); nm.setStyleSheet(f"color:{TEXT_MUTED};border:none;")
            sb  = QLabel(sub); sb.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;border:none;")
            vl.addWidget(val); vl.addWidget(nm); vl.addWidget(sb); return c, val

        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)
        self._ra_kpi_total,  self._ra_kv_total  = _mkpi("TOTAL QUANTITY (kg)",  "All refrigerants",      P[0])
        self._ra_kpi_r22,    self._ra_kv_r22    = _mkpi("R-22 (kg)",            "HCFC refrigerant",      P[2])
        self._ra_kpi_r410,   self._ra_kv_r410   = _mkpi("R-410A (kg)",          "HFC refrigerant",       P[1])
        self._ra_kpi_r32,    self._ra_kv_r32    = _mkpi("R-32 (kg)",            "Lower GWP HFC",         P[3])
        self._ra_kpi_topunit,self._ra_kv_topunit= _mkpi("TOP UNIT",             "Highest leakage",       P[4])
        for c in (self._ra_kpi_total,self._ra_kpi_r22,self._ra_kpi_r410,self._ra_kpi_r32,self._ra_kpi_topunit):
            kpi_row.addWidget(c)
        bl.addLayout(kpi_row)

        if MATPLOTLIB_AVAILABLE:
            self._ra_chart_tabs = QTabWidget()
            for title, fn, an in [
                ("Monthly Leakage",  "ra_fig1","ra_ax1"),
                ("By Unit",          "ra_fig2","ra_ax2"),
                ("By Refrigerant",   "ra_fig3","ra_ax3"),
                ("Yearly Trend",     "ra_fig4","ra_ax4"),
                ("Unit × Refrigerant","ra_fig5","ra_ax5"),
            ]:
                tab = QWidget(); tl = QVBoxLayout(tab); tl.setContentsMargins(8,8,8,8)
                fig = Figure(figsize=(12,5), dpi=100); fig.patch.set_facecolor("#FFFFFF")
                ax = fig.add_subplot(111); fig.subplots_adjust(left=0.08,right=0.97,top=0.88,bottom=0.20)
                canvas = FigureCanvasQTAgg(fig); canvas.setMinimumHeight(320); canvas.setMaximumHeight(360)
                canvas.installEventFilter(self._ra_wf)
                tl.addWidget(canvas); setattr(self,fn,fig); setattr(self,an,ax); setattr(self,fn+"_canvas",canvas)
                self._ra_chart_tabs.addTab(tab, title)
            bl.addWidget(self._ra_chart_tabs)

        ins_c = create_card(bl); il = QVBoxLayout(ins_c); il.setContentsMargins(16,14,16,14)
        il.addWidget(make_section_label("❄️  Refrigerant Insights"))
        ir = QHBoxLayout(); ir.setSpacing(12)
        for attr, title in [("_ra_ins1","General Insights"),("_ra_ins2","Per-Refrigerant Breakdown")]:
            f = QFrame(); f.setStyleSheet(f"QFrame{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};border-radius:8px;padding:4px;}}")
            vl = QVBoxLayout(f); vl.setContentsMargins(8,8,8,8)
            t = QLabel(title); t.setFont(QFont(FONT_FAMILY,10,QFont.Weight.Bold)); t.setStyleSheet(f"color:{PRIMARY};border:none;")
            v = QLabel("—"); v.setWordWrap(True); v.setStyleSheet(f"color:{TEXT_SECONDARY};border:none;font-size:11px;")
            vl.addWidget(t); vl.addWidget(v); ir.addWidget(f, stretch=1); setattr(self, attr, v)
        il.addLayout(ir)

    def _ax_style_r(self, ax, title="", xlabel="", ylabel=""):
        ax.set_facecolor("#F8FAFC"); ax.tick_params(colors="#64748B", labelsize=9)
        for sp in ax.spines.values(): sp.set_color("#E2E8F0"); sp.set_linewidth(0.8)
        if title: ax.set_title(title, fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        if xlabel: ax.set_xlabel(xlabel, fontsize=9, color="#64748B", labelpad=6)
        if ylabel: ax.set_ylabel(ylabel, fontsize=9, color="#64748B", labelpad=6)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1"); ax.xaxis.grid(False); ax.set_axisbelow(True)

    def _refresh_refrigerant_analysis(self):
        u = self.ra_unit.currentText(); item = self.ra_item.currentText(); yr = self.ra_year.currentText()
        cond = []; par = []
        if u != "All": cond.append("company_unit=?"); par.append(u)
        if item != "All": cond.append("item=?"); par.append(item)
        if yr != "All": cond.append("year=?"); par.append(yr)
        where = ("WHERE " + " AND ".join(cond)) if cond else ""
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            sql_r = (f"SELECT company_unit, month, year, ISNULL(item,'') AS item, "
                     f"ISNULL(quantity,0) AS quantity FROM refrigerant_records {where} ORDER BY year, month")
            cur.execute(sql_r, par)
            rows = [tuple(r) for r in cur.fetchall()]; conn.close()
        except Exception as e:
            QMessageBox.critical(self,"Error",str(e)); return

        if not rows:
            for lbl in (self._ra_kv_total,self._ra_kv_r22,self._ra_kv_r410,self._ra_kv_r32,self._ra_kv_topunit):
                lbl.setText("0.00")
            self._ra_ins1.setText("No data for selected filters."); return

        import pandas as _pd
        df = _pd.DataFrame(rows, columns=["unit","month","year","item","quantity"])
        df["quantity"] = _pd.to_numeric(df["quantity"], errors="coerce").fillna(0)
        df["year"] = df["year"].astype(str)
        month_order = {m:i for i,m in enumerate(MONTH_NAMES,1)}
        df["month_num"] = df["month"].map(month_order).fillna(99).astype(int)

        total = df["quantity"].sum()
        r22   = df[df["item"].str.upper().str.contains("R-22|R22", na=False)]["quantity"].sum()
        r410  = df[df["item"].str.upper().str.contains("R-410|R410", na=False)]["quantity"].sum()
        r32   = df[df["item"].str.upper().str.contains("R-32|R32", na=False)]["quantity"].sum()
        ug = df.groupby("unit")["quantity"].sum(); top_unit = ug.idxmax() if not ug.empty else "—"

        self._ra_kv_total.setText(f"{total:,.2f}")
        self._ra_kv_r22.setText(f"{r22:,.2f}")
        self._ra_kv_r410.setText(f"{r410:,.2f}")
        self._ra_kv_r32.setText(f"{r32:,.2f}")
        self._ra_kv_topunit.setText(str(top_unit))

        ig = df.groupby("item")["quantity"].sum()
        self._ra_ins1.setText(f"{len(df):,} records · {df['unit'].nunique()} unit(s)\nTotal leakage: {total:,.2f} kg\nR-22: {r22:,.2f} kg\nR-410A: {r410:,.2f} kg\nR-32: {r32:,.2f} kg")
        self._ra_ins2.setText(ig.sort_values(ascending=False).apply(lambda v:f"{v:,.2f} kg").to_string() if not ig.empty else "—")

        if not MATPLOTLIB_AVAILABLE: return
        P = ["#2563EB","#0EA5E9","#8B5CF6","#D97706","#059669","#DC2626","#0891B2"]
        item_colors = {"R-22": P[0], "R-410A": P[2], "R-410 A": P[2], "R32": P[1], "R-32": P[1]}

        def _fin(fig, canvas):
            try: fig.tight_layout(rect=[0,0,1,0.94])
            except: pass
            canvas.draw()

        # Chart 1: Monthly stacked by refrigerant type
        self.ra_ax1.clear()
        grp = df.groupby(["month_num","month","item"])["quantity"].sum().reset_index().sort_values("month_num")
        m_pairs = grp[["month_num","month"]].drop_duplicates().sort_values("month_num")
        months_s = m_pairs["month"].tolist(); items = sorted(grp["item"].unique())
        x = list(range(len(months_s))); bottom = [0.0]*len(months_s)
        for i, it in enumerate(items):
            clr = item_colors.get(it, P[i%len(P)])
            vals = [float(grp[(grp["month"]==m)&(grp["item"]==it)]["quantity"].sum()) for m in months_s]
            if any(v>0 for v in vals):
                self.ra_ax1.bar(x, vals, bottom=bottom, label=it, color=clr, alpha=0.9, width=0.65, edgecolor="white")
                bottom = [b+v for b,v in zip(bottom,vals)]
        self.ra_ax1.set_xticks(x); self.ra_ax1.set_xticklabels(months_s, rotation=35, ha="right", fontsize=9)
        self._ax_style_r(self.ra_ax1, "Monthly Refrigerant Leakage (kg)", "Month", "kg")
        if items: self.ra_ax1.legend(fontsize=8, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.ra_fig1, self.ra_fig1_canvas)

        # Chart 2: By Unit horizontal bar
        self.ra_ax2.clear()
        ug2 = df.groupby("unit")["quantity"].sum().sort_values(ascending=True)
        if not ug2.empty:
            bars = self.ra_ax2.barh(ug2.index.tolist(), ug2.values.tolist(), color=[P[i%len(P)] for i in range(len(ug2))], alpha=0.9, height=0.55, edgecolor="white")
            mx = ug2.max()
            for bar,v in zip(bars,ug2.values):
                if v <= 0: continue
                self.ra_ax2.text(bar.get_width()+mx*0.015, bar.get_y()+bar.get_height()/2, f"{v:,.2f} kg", va="center", ha="left", fontsize=9, color="#334155", fontweight="600")
            self.ra_ax2.set_xlim(0, max(mx*1.22, 1e-9))
        self._ax_style_r(self.ra_ax2, "Total Refrigerant by Company Unit (kg)", ylabel=""); self.ra_ax2.set_xlabel("kg", fontsize=9, color="#64748B")
        _fin(self.ra_fig2, self.ra_fig2_canvas)

        # Chart 3: Pie by refrigerant type
        self.ra_ax3.clear()
        ig3 = df.groupby("item")["quantity"].sum()
        if not ig3.empty:
            c3 = [item_colors.get(i, P[idx%len(P)]) for idx,i in enumerate(ig3.index)]
            self.ra_ax3.pie(ig3.values, labels=ig3.index.tolist(), autopct="%1.1f%%", colors=c3, startangle=90, pctdistance=0.82, wedgeprops={"edgecolor":"white","linewidth":1.5})
        self.ra_ax3.set_title("Refrigerant Leakage by Type", fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        _fin(self.ra_fig3, self.ra_fig3_canvas)

        # Chart 4: Yearly trend
        self.ra_ax4.clear()
        yg = df.groupby("year")["quantity"].sum().reset_index().sort_values("year")
        if not yg.empty:
            x4 = list(range(len(yg)))
            self.ra_ax4.plot(x4, yg["quantity"].tolist(), marker="o", linewidth=2.5, markersize=8, color=P[0], markerfacecolor="white", markeredgewidth=2.5)
            self.ra_ax4.fill_between(x4, yg["quantity"].tolist(), alpha=0.1, color=P[0])
            for xi,v in zip(x4, yg["quantity"].tolist()):
                if v>0: self.ra_ax4.annotate(f"{v:,.2f}", (xi,v), textcoords="offset points", xytext=(0,10), ha="center", fontsize=9, color=P[0], fontweight="bold")
            self.ra_ax4.set_xticks(x4); self.ra_ax4.set_xticklabels(yg["year"].tolist(), fontsize=10)
        self._ax_style_r(self.ra_ax4, "Annual Refrigerant Leakage Trend (kg)", "Year", "kg")
        _fin(self.ra_fig4, self.ra_fig4_canvas)

        # Chart 5: Grouped bar — unit × refrigerant
        self.ra_ax5.clear()
        pg = df.groupby(["unit","item"])["quantity"].sum().reset_index()
        units5 = sorted(pg["unit"].unique()); items5 = sorted(pg["item"].unique())
        n_it = max(len(items5),1); w5 = min(0.7/n_it,0.3); x5 = list(range(len(units5)))
        for si, it in enumerate(items5):
            clr = item_colors.get(it, P[si%len(P)])
            vals = [float(pg[(pg["unit"]==u)&(pg["item"]==it)]["quantity"].sum()) if not pg[(pg["unit"]==u)&(pg["item"]==it)].empty else 0.0 for u in units5]
            offset = (si - n_it/2 + 0.5)*w5
            self.ra_ax5.bar([xi+offset for xi in x5], vals, width=w5*0.9, label=it, color=clr, alpha=0.9, edgecolor="white")
        self.ra_ax5.set_xticks(x5); self.ra_ax5.set_xticklabels(units5, rotation=20, ha="right", fontsize=9)
        self._ax_style_r(self.ra_ax5, "Refrigerant Usage by Unit & Type (kg)", "Unit", "kg")
        if items5: self.ra_ax5.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.ra_fig5, self.ra_fig5_canvas)

# ─────────────────────────────────────────────────────────────
# PRODUCTION PAGE
# ─────────────────────────────────────────────────────────────
class ProductionPage(QWidget):
    """
    Production data entry, view, and analysis page.

    Columns: Ship Date | Ship No | Unit | Qty | NetWt | GrossWt

    Tab 1 – Data Entry
    Tab 2 – Data View   (filters, KPI cards, sortable table, edit/delete/export/import)
    Tab 3 – Analysis    (KPI cards + 5 charts: monthly shipments, by unit, trend, weight breakdown, top ship-no)
    """

    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self.setStyleSheet(f"background:{BG_COLOR};")

        root = QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0)
        root.addWidget(GradientHeader("🏭  Production", "Shipment records — qty, net weight & gross weight"))

        self.tabs = QTabWidget(); self.tabs.setDocumentMode(True)
        self.tabs.setStyleSheet(f"""
            QTabWidget::pane{{border:none;background:{BG_COLOR};}}
            QTabBar::tab{{background:{CARD_COLOR};color:{TEXT_MUTED};padding:10px 24px;font-size:12px;font-weight:600;border:none;border-bottom:2px solid transparent;min-width:130px;}}
            QTabBar::tab:selected{{color:{PRIMARY};border-bottom:2px solid {PRIMARY};background:{BG_COLOR};}}
            QTabBar::tab:hover{{color:{PRIMARY};background:{PRIMARY_LIGHT};}}
        """)
        root.addWidget(self.tabs)

        # ── TAB 1 – Data Entry ─────────────────────────────────
        self.entry_tab = QWidget()
        self.tabs.addTab(self.entry_tab, "📝  Data Entry")
        self._build_entry()

        # ── TAB 2 – Data View ──────────────────────────────────
        self.view_tab = QWidget()
        self.tabs.addTab(self.view_tab, "📊  Data View")
        self._build_view()

        # ── TAB 3 – Analysis ───────────────────────────────────
        self.analysis_tab = QWidget()
        self.tabs.addTab(self.analysis_tab, "📈  Analysis")
        self._build_analysis()
        self.tabs.currentChanged.connect(self._on_tab_changed)

    # ──────────────────────────────────────────────────────────
    # DATA ENTRY TAB
    # ──────────────────────────────────────────────────────────
    def _build_entry(self):
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        lay = QVBoxLayout(self.entry_tab); lay.setContentsMargins(0,0,0,0); lay.addWidget(scroll)

        w = QWidget(); w.setStyleSheet(f"background:{BG_COLOR};")
        sc_lay = QVBoxLayout(w); sc_lay.setContentsMargins(24,20,24,20); sc_lay.setSpacing(18)
        scroll.setWidget(w)

        # ── Selection header card ──
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;"
        sel_card = create_card(); sc_lay.addWidget(sel_card)
        sel_g = QGridLayout(sel_card); sel_g.setContentsMargins(20,14,20,14)
        sel_g.setHorizontalSpacing(16); sel_g.setVerticalSpacing(6)

        for ci, txt in enumerate(["COMPANY UNIT","MONTH","YEAR","Entry DATE"]):
            lbl = QLabel(txt, sel_card); lbl.setStyleSheet(_s); sel_g.addWidget(lbl, 0, ci)

        self.e_unit = QComboBox(sel_card); self.e_unit.addItems(system_config["units"]); self.e_unit.setFixedHeight(42)
        self.e_mon  = QComboBox(sel_card); self.e_mon.addItems(MONTH_NAMES); self.e_mon.setCurrentIndex(datetime.now().month-1); self.e_mon.setFixedHeight(42)
        self.e_year = QComboBox(sel_card); self.e_year.addItems([str(y) for y in range(2020,2032)]); self.e_year.setCurrentText(str(datetime.now().year)); self.e_year.setFixedHeight(42)
        self.e_date = QDateEdit(sel_card); self.e_date.setCalendarPopup(True); self.e_date.setDate(QDate.currentDate()); self.e_date.setFixedHeight(42)

        sel_g.addWidget(self.e_unit,0+1,0); sel_g.addWidget(self.e_mon,1,1)
        sel_g.addWidget(self.e_year,1,2);   sel_g.addWidget(self.e_date,1,3)
        for c in range(4): sel_g.setColumnStretch(c,1)

        # ── Entry grid card ──
        entry_card = create_card(); sc_lay.addWidget(entry_card)
        ec_lay = QVBoxLayout(entry_card); ec_lay.setContentsMargins(24,20,24,20); ec_lay.setSpacing(16)
        ec_lay.addWidget(make_section_label("Shipment Records"))

        hdr_lbl = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;"
        col_hdrs = ["Comp C", "Ship No", "Qty", "Net Wt (kg)", "Gross Wt (kg)", "Remarks", "Document"]
        grid = QGridLayout(); grid.setHorizontalSpacing(12); grid.setVerticalSpacing(14)
        for ci, h in enumerate(col_hdrs):
            lbl = QLabel(h); lbl.setStyleSheet(hdr_lbl); grid.addWidget(lbl, 0, ci)
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine); sep.setStyleSheet(f"color:{BORDER_COLOR};")
        grid.addWidget(sep, 1, 0, 1, 7)

        self.entry_rows = []
        for i in range(10):
            row = i + 2
            comp_c   = QLineEdit(); comp_c.setPlaceholderText("Comp C"); comp_c.setMinimumSize(80,38)
            ship_no  = QLineEdit(); ship_no.setPlaceholderText(f"SH-{i+1:03d}"); ship_no.setMinimumSize(100,38)
            qty      = NumericLineEdit(); qty.setPlaceholderText("0"); qty.setMinimumSize(80,38)
            netwt    = NumericLineEdit(); netwt.setPlaceholderText("0.00"); netwt.setMinimumSize(90,38)
            grosswt  = NumericLineEdit(); grosswt.setPlaceholderText("0.00"); grosswt.setMinimumSize(90,38)
            remarks  = QLineEdit(); remarks.setPlaceholderText("Notes..."); remarks.setMinimumSize(100,38)

            doc_path = [""]
            doc_lbl = QLabel("No file"); doc_lbl.setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")
            up_btn  = QPushButton("📎 Upload"); up_btn.setMinimumSize(80,36)
            up_btn.setStyleSheet(f"QPushButton{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};border-radius:6px;font-size:11px;font-weight:700;color:{TEXT_SECONDARY};padding:0 10px;}}QPushButton:hover{{background:{PRIMARY_LIGHT};border-color:{PRIMARY};color:{PRIMARY};}}")
            up_btn.setCursor(Qt.CursorShape.PointingHandCursor)

            def _upload(checked, dp=doc_path, dl=doc_lbl):
                fp, _ = QFileDialog.getOpenFileName(self, "Upload Document", "", "All Files (*.*)")
                if fp:
                    unit = self.e_unit.currentText()
                    date = self.e_date.date().toString("yyyy-MM-dd")
                    saved = doc_manager.save_document(fp, unit, date, "Production", "Shipment", getattr(self.controller,"current_user",""))
                    dp[0] = saved; dl.setText(os.path.basename(saved)); dl.setStyleSheet(f"color:{SUCCESS};font-weight:700;font-size:11px;")
            up_btn.clicked.connect(_upload)

            doc_w = QWidget(); dl2 = QHBoxLayout(doc_w); dl2.setContentsMargins(0,0,0,0); dl2.setSpacing(8)
            dl2.addWidget(up_btn); dl2.addWidget(doc_lbl, stretch=1)

            grid.addWidget(comp_c, row, 0);  grid.addWidget(ship_no, row, 1); grid.addWidget(qty, row, 2)
            grid.addWidget(netwt, row, 3);   grid.addWidget(grosswt, row, 4)
            grid.addWidget(remarks, row, 5); grid.addWidget(doc_w, row, 6)
            grid.setRowMinimumHeight(row, 56)

            self.entry_rows.append({
                "comp_c": comp_c, "ship_no": ship_no, "qty": qty, "netwt": netwt, "grosswt": grosswt,
                "remarks": remarks, "doc_path": doc_path, "doc_lbl": doc_lbl
            })

        grid.setColumnStretch(0,2); grid.setColumnStretch(1,2); grid.setColumnStretch(2,1)
        grid.setColumnStretch(3,1); grid.setColumnStretch(4,1); grid.setColumnStretch(5,3); grid.setColumnStretch(6,2)
        ec_lay.addLayout(grid)

        # ── Action buttons ──
        btn_w = QWidget(); btn_lay = QHBoxLayout(btn_w); btn_lay.setContentsMargins(0,8,0,8); btn_lay.setSpacing(12)
        save_btn = make_btn("✅  Save Production Data", SUCCESS, SUCCESS_HOVER)
        save_btn.setMinimumHeight(44); save_btn.setMinimumWidth(220); save_btn.clicked.connect(self._submit)
        clr_btn  = make_btn("🗑  Clear Form", WARNING, "#b45309")
        clr_btn.setMinimumHeight(44); clr_btn.clicked.connect(self._clear_form)
        home_btn = QPushButton("← Home"); home_btn.setMinimumHeight(44)
        home_btn.setStyleSheet(f"QPushButton{{background:white;color:{TEXT_SECONDARY};border:1.5px solid {BORDER_COLOR};border-radius:8px;padding:9px 18px;font-weight:600;font-size:12px;}}QPushButton:hover{{background:{PRIMARY_LIGHT};color:{PRIMARY};border-color:{PRIMARY};}}")
        home_btn.clicked.connect(lambda: self.controller.show_frame("HomePage"))
        btn_lay.addWidget(save_btn); btn_lay.addWidget(clr_btn); btn_lay.addWidget(home_btn); btn_lay.addStretch()
        sc_lay.addWidget(btn_w); sc_lay.addStretch()

    def _clear_form(self):
        for r in self.entry_rows:
            r["comp_c"].clear(); r["ship_no"].clear(); r["qty"].clear(); r["netwt"].clear()
            r["grosswt"].clear(); r["remarks"].clear(); r["doc_path"][0] = ""
            r["doc_lbl"].setText("No file"); r["doc_lbl"].setStyleSheet(f"color:{TEXT_MUTED};font-size:11px;")

    def _submit(self):
        email = getattr(self.controller, "current_user", "")
        unit  = self.e_unit.currentText()
        mon   = self.e_mon.currentText()
        year  = self.e_year.currentText()
        date  = self.e_date.date().toString("yyyy-MM-dd")
        recs  = []
        for r in self.entry_rows:
            compc = r["comp_c"].text().strip()
            sno   = r["ship_no"].text().strip()
            qty   = r["qty"].text().strip()
            netwt = r["netwt"].text().strip()
            gwt   = r["grosswt"].text().strip()
            if not compc and not sno and not qty: continue
            try:
                recs.append((email, date, mon, year, unit, compc or None, sno or None,
                             float(qty or 0), float(netwt or 0), float(gwt or 0),
                             r["remarks"].text(), r["doc_path"][0]))
            except ValueError:
                continue
        if not recs:
            QMessageBox.warning(self,"No Data","Enter at least one shipment row."); return
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.executemany(
                "INSERT INTO production_records (email,entry_date,month,year,company_unit,comp_c,ship_no,qty,net_wt,gross_wt,remarks,document) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", recs)
            conn.commit(); conn.close()
            QMessageBox.information(self,"Saved",f"Saved {len(recs)} record(s).")
            self._clear_form(); self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self,"Error",str(e))

    # ──────────────────────────────────────────────────────────
    # DATA VIEW TAB
    # ──────────────────────────────────────────────────────────
    def _build_view(self):
        if self.view_tab.layout(): return
        lay = QVBoxLayout(self.view_tab); lay.setContentsMargins(20,20,20,20); lay.setSpacing(12)

        # ── Filter card ──
        fc = create_card(); fl_main = QVBoxLayout(fc); fl_main.setContentsMargins(16,10,16,10); fl_main.setSpacing(10)
        fl = QHBoxLayout(); fl.setSpacing(14)
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"

        self.vw_unit   = QComboBox(); self.vw_unit.addItems(["All"]+system_config["units"])
        self.vw_s_mon  = QComboBox(); self.vw_s_mon.addItems(MONTH_NAMES); self.vw_s_mon.setCurrentIndex(datetime.now().month-1)
        self.vw_s_year = QComboBox(); self.vw_s_year.addItems([str(y) for y in range(2020,2032)]); self.vw_s_year.setCurrentText(str(datetime.now().year))
        self.vw_e_mon  = QComboBox(); self.vw_e_mon.addItems(MONTH_NAMES); self.vw_e_mon.setCurrentIndex(datetime.now().month-1)
        self.vw_e_year = QComboBox(); self.vw_e_year.addItems([str(y) for y in range(2020,2032)]); self.vw_e_year.setCurrentText(str(datetime.now().year))

        for lbl_txt, w in [("Unit",self.vw_unit),("Start Month",self.vw_s_mon),("Start Year",self.vw_s_year),("End Month",self.vw_e_mon),("End Year",self.vw_e_year)]:
            vb = QVBoxLayout(); vb.setSpacing(4)
            lb = QLabel(lbl_txt.upper()); lb.setStyleSheet(_s)
            vb.addWidget(lb); vb.addWidget(w); fl.addLayout(vb)
        fl.addStretch(); fl_main.addLayout(fl)

        bl = QHBoxLayout(); bl.setSpacing(12)
        apply_btn = QPushButton("Apply Filter"); apply_btn.setMinimumHeight(40); apply_btn.setObjectName("AccentBtn"); apply_btn.clicked.connect(self.refresh_view)
        clr_btn   = QPushButton("Clear Filter"); clr_btn.setMinimumHeight(40); clr_btn.clicked.connect(self._clear_vw_filters)
        self.edit_btn   = QPushButton("✏️ Edit");   self.edit_btn.setMinimumHeight(40);   self.edit_btn.clicked.connect(self._edit_entry)
        self.delete_btn = QPushButton("🗑 Delete"); self.delete_btn.setMinimumHeight(40);  self.delete_btn.setStyleSheet(f"color:{DANGER};"); self.delete_btn.clicked.connect(self._delete_entry)
        exp_btn   = QPushButton("📤 Export");  exp_btn.setMinimumHeight(40);  exp_btn.clicked.connect(self._export)
        self.imp_btn = QPushButton("📥 Import Excel"); self.imp_btn.setMinimumHeight(40); self.imp_btn.setObjectName("AccentBtn"); self.imp_btn.clicked.connect(self._import_excel)
        for b in (apply_btn, clr_btn, self.edit_btn, self.delete_btn, exp_btn, self.imp_btn): bl.addWidget(b)
        bl.addStretch(); fl_main.addLayout(bl)
        lay.addWidget(fc)

        # ── KPI row ──
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(14)
        self.kpi_shipments = StatCard("Total Shipments",  "0",      PRIMARY)
        self.kpi_qty       = StatCard("Total Qty",        "0",      ACCENT)
        self.kpi_netwt     = StatCard("Total Net Wt (kg)","0.00",   SUCCESS)
        self.kpi_grosswt   = StatCard("Total Gross Wt (kg)","0.00", WARNING)
        for k in (self.kpi_shipments, self.kpi_qty, self.kpi_netwt, self.kpi_grosswt):
            k.setFixedSize(210,90); kpi_row.addWidget(k)
        kpi_row.addStretch(); lay.addLayout(kpi_row)

        # ── Table ──
        self.view_table = QTableWidget(0, 11)
        self.view_table.setHorizontalHeaderLabels(["Unit","Comp C","Month","Year","Ship Date","Ship No","Qty","Net Wt (kg)","Gross Wt (kg)","Remarks","ID"])
        self.view_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.view_table.setAlternatingRowColors(True)
        self.view_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        lay.addWidget(self.view_table, stretch=1)

    def _clear_vw_filters(self):
        self.vw_unit.setCurrentIndex(0)
        self.vw_s_mon.setCurrentIndex(datetime.now().month-1)
        self.vw_s_year.setCurrentText(str(datetime.now().year))
        self.vw_e_mon.setCurrentIndex(datetime.now().month-1)
        self.vw_e_year.setCurrentText(str(datetime.now().year))
        self.refresh_view()

    def refresh_view(self):
        u  = self.vw_unit.currentText()
        sm = self.vw_s_mon.currentText();  sy = self.vw_s_year.currentText()
        em = self.vw_e_mon.currentText();  ey = self.vw_e_year.currentText()
        start_mi = MONTH_NAMES.index(sm)+1; end_mi = MONTH_NAMES.index(em)+1
        valid_ym = []; par = []
        for y in range(int(sy), int(ey)+1):
            s_m = start_mi if y==int(sy) else 1
            e_m = end_mi   if y==int(ey) else 12
            if int(sy)==int(ey): s_m,e_m = start_mi,end_mi
            for m in range(s_m, e_m+1):
                valid_ym.append("([month] LIKE ? AND [year]=?)"); par.extend([MONTH_NAMES[m-1][:3]+"%", str(y)])
        cond = [f"({' OR '.join(valid_ym)})"] if valid_ym else ["1=0"]
        if u != "All": cond.append("company_unit=?"); par.append(u)
        where = "WHERE " + " AND ".join(cond)
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.execute(
                f"SELECT company_unit, ISNULL(comp_c,'') AS comp_c, month, year, entry_date, "
                f"ISNULL(ship_no,'') AS ship_no, "
                f"ISNULL(qty,0) AS qty, ISNULL(net_wt,0) AS net_wt, "
                f"ISNULL(gross_wt,0) AS gross_wt, "
                f"ISNULL(remarks,'') AS remarks, id "
                f"FROM production_records {where} ORDER BY entry_date DESC", par)
            rows = [tuple(r) for r in cur.fetchall()]; conn.close()
        except Exception as e:
            QMessageBox.critical(self,"Error",str(e)); return

        self.view_table.setRowCount(0)
        tot_q = 0.0; tot_nw = 0.0; tot_gw = 0.0
        for ri, r in enumerate(rows):
            self.view_table.insertRow(ri)
            for ci, val in enumerate(r):
                disp = str(val.strftime("%Y-%m-%d") if hasattr(val,"strftime") else val) if val is not None else ""
                item = QTableWidgetItem(disp)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.view_table.setItem(ri, ci, item)
            try: tot_q  += float(r[6] or 0)
            except: pass
            try: tot_nw += float(r[7] or 0)
            except: pass
            try: tot_gw += float(r[8] or 0)
            except: pass

        self.kpi_shipments.set_value(f"{len(rows):,}")
        self.kpi_qty.set_value(f"{tot_q:,.0f}")
        self.kpi_netwt.set_value(f"{tot_nw:,.2f}")
        self.kpi_grosswt.set_value(f"{tot_gw:,.2f}")

    def _edit_entry(self):
        r = self.view_table.currentRow()
        if r < 0: QMessageBox.warning(self,"Select Row","Select a record to edit."); return
        rec_id = self.view_table.item(r, 10).text()
        dlg = QDialog(self); dlg.setWindowTitle("Edit Production Record"); dlg.setMinimumWidth(380)
        gl = QFormLayout(dlg)
        fields = [("Comp C",1), ("Ship No",5), ("Qty",6), ("Net Wt",7), ("Gross Wt",8), ("Remarks",9)]
        inputs = {}
        for lbl, ci in fields:
            inp = QLineEdit(self.view_table.item(r,ci).text())
            gl.addRow(lbl, inp); inputs[lbl] = inp
        save_btn = QPushButton("Save Changes"); gl.addRow(save_btn)
        def _save():
            try:
                conn = get_db_connection(); cur = conn.cursor()
                cur.execute(
                    "UPDATE production_records SET comp_c=?, ship_no=?, qty=?, net_wt=?, gross_wt=?, remarks=? WHERE id=?",
                    (inputs["Comp C"].text(),
                     inputs["Ship No"].text(),
                     float(inputs["Qty"].text() or 0),
                     float(inputs["Net Wt"].text() or 0),
                     float(inputs["Gross Wt"].text() or 0),
                     inputs["Remarks"].text(), rec_id))
                conn.commit(); conn.close(); dlg.accept(); self.refresh_view()
            except Exception as e: QMessageBox.critical(dlg,"Error",str(e))
        save_btn.clicked.connect(_save); dlg.exec()

    def _delete_entry(self):
        r = self.view_table.currentRow()
        if r < 0: QMessageBox.warning(self,"Select Row","Select a record to delete."); return
        rec_id = self.view_table.item(r, 10).text()
        if QMessageBox.question(self,"Confirm","Delete this record?") != QMessageBox.StandardButton.Yes: return
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.execute("DELETE FROM production_records WHERE id=?", (rec_id,))
            conn.commit(); conn.close(); self.refresh_view()
        except Exception as e: QMessageBox.critical(self,"Error",str(e))

    def _export(self):
        p, _ = QFileDialog.getSaveFileName(self,"Export","","Excel (*.xlsx)")
        if not p: return
        nc = self.view_table.columnCount()
        data = [[self.view_table.item(i,j).text() for j in range(nc)] for i in range(self.view_table.rowCount())]
        pd.DataFrame(data).to_excel(p, index=False); QMessageBox.information(self,"Done","Exported.")

    def _import_excel(self):
        path, _ = QFileDialog.getOpenFileName(self,"Import Production Data","","Excel Files (*.xlsx *.xls)")
        if not path: return
        try:
            df = pd.read_excel(path)
        except Exception as e:
            QMessageBox.critical(self,"Import Error",str(e)); return
        if df.empty:
            QMessageBox.warning(self,"Empty File","No data in file."); return
        df.columns = [str(c).strip().lower().replace(" ","_") for c in df.columns]
        required = {"month","year","company_unit","ship_no","comp_c"}
        missing = required - set(df.columns)
        if missing:
            QMessageBox.warning(self,"Missing Columns",f"Required: {', '.join(sorted(missing))}"); return

        def _ss(v, d=""): return d if (v is None or str(v).strip().lower() in ("nan","none","null","")) else str(v).strip()
        def _sf(v, d=0.0):
            try: return float(v) if v is not None and not (isinstance(v,float) and pd.isna(v)) else d
            except: return d

        email = getattr(self.controller,"current_user",""); recs = []; errs = []
        for idx, row in df.iterrows():
            try:
                raw_date = row.get("ship_date", row.get("entry_date", None))
                if raw_date is None or (isinstance(raw_date,float) and pd.isna(raw_date)):
                    edate = datetime.now().strftime("%Y-%m-%d")
                elif hasattr(raw_date,"strftime"):
                    edate = raw_date.strftime("%Y-%m-%d")
                else:
                    s = str(raw_date).strip()
                    edate = s[:10] if s.lower() not in ("nan","none","null","") else datetime.now().strftime("%Y-%m-%d")

                recs.append((
                    email, edate,
                    _ss(row.get("month","")), _ss(row.get("year","")),
                    _ss(row.get("company_unit","")),
                    _ss(row.get("comp_c","")),
                    _ss(row.get("ship_no","")),
                    _sf(row.get("qty",0)), _sf(row.get("net_wt",0)),
                    _sf(row.get("gross_wt",0)),
                    _ss(row.get("remarks","")), _ss(row.get("document",""))
                ))
            except Exception as ex: errs.append(f"Row {idx+2}: {ex}")

        if not recs:
            QMessageBox.warning(self,"No Data","No valid rows found."); return
        try:
            conn = get_db_connection(); cur = conn.cursor()
            cur.executemany(
                "INSERT INTO production_records (email,entry_date,month,year,company_unit,comp_c,ship_no,qty,net_wt,gross_wt,remarks,document) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", recs)
            conn.commit(); conn.close()
            msg = f"Imported {len(recs)} records."
            if errs: msg += f"\n{len(errs)} rows skipped."
            QMessageBox.information(self,"Import Complete",msg); self.refresh_view()
        except Exception as e:
            QMessageBox.critical(self,"Import Error",str(e))

    # ──────────────────────────────────────────────────────────
    # ANALYSIS TAB
    # ──────────────────────────────────────────────────────────
    def _build_analysis(self):
        if self.analysis_tab.layout(): return
        from PyQt6.QtCore import QEvent as _QEvent

        class _WF(QWidget):
            def __init__(self, sa): super().__init__(); self._sa = sa
            def eventFilter(self, obj, event):
                if event.type() == _QEvent.Type.Wheel:
                    self._sa.verticalScrollBar().setValue(self._sa.verticalScrollBar().value() - event.angleDelta().y())
                    return True
                return False

        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"background:{BG_COLOR};border:none;")
        self._an_wf = _WF(scroll); scroll.viewport().installEventFilter(self._an_wf)
        root = QVBoxLayout(self.analysis_tab); root.setContentsMargins(0,0,0,0); root.addWidget(scroll)
        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(16,16,16,16); bl.setSpacing(14)
        scroll.setWidget(body)

        # ── Filter bar ──
        fc = create_card(); fl = QHBoxLayout(fc); fl.setContentsMargins(16,10,16,10); fl.setSpacing(14)
        _s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        def _col(lbl, w):
            vb = QVBoxLayout(); vb.setSpacing(3); lb = QLabel(lbl.upper()); lb.setStyleSheet(_s)
            vb.addWidget(lb); vb.addWidget(w); fl.addLayout(vb)
        self.an_unit = QComboBox(); self.an_unit.addItems(["All"]+system_config["units"])
        self.an_year = QComboBox(); self.an_year.addItems(["All"]+[str(y) for y in range(2020,2032)])
        _col("Unit", self.an_unit); _col("Year", self.an_year)
        fl.addSpacing(10)
        upd_btn = QPushButton("🔄  Update"); upd_btn.setMinimumHeight(40); upd_btn.setObjectName("AccentBtn")
        upd_btn.clicked.connect(self._refresh_analysis); fl.addWidget(upd_btn)
        rst_btn = QPushButton("Reset"); rst_btn.setMinimumHeight(40)
        rst_btn.clicked.connect(lambda: [w.setCurrentIndex(0) for w in (self.an_unit, self.an_year)] or self._refresh_analysis())
        fl.addWidget(rst_btn); fl.addStretch(); bl.addWidget(fc)

        # ── KPI cards ──
        P = ["#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6","#DC2626"]
        def _mkpi(lbl, sub, color):
            c = QFrame(); c.setStyleSheet(f"QFrame{{background:{CARD_COLOR};border-radius:{CARD_RADIUS};border:1.5px solid {BORDER_COLOR};}}")
            c.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed); c.setFixedHeight(104)
            vl = QVBoxLayout(c); vl.setContentsMargins(16,12,16,12); vl.setSpacing(2)
            bar = QFrame(); bar.setFixedHeight(4); bar.setStyleSheet(f"background:{color};border-radius:2px;border:none;"); vl.addWidget(bar)
            val = QLabel("—"); val.setFont(QFont(FONT_FAMILY,17,QFont.Weight.Bold)); val.setStyleSheet(f"color:{color};border:none;")
            nm  = QLabel(lbl); nm.setFont(QFont(FONT_FAMILY,9,QFont.Weight.Bold)); nm.setStyleSheet(f"color:{TEXT_MUTED};border:none;")
            sb  = QLabel(sub); sb.setStyleSheet(f"color:{TEXT_MUTED};font-size:9px;border:none;")
            vl.addWidget(val); vl.addWidget(nm); vl.addWidget(sb)
            return c, val

        kpi_row = QHBoxLayout(); kpi_row.setSpacing(12)
        self._an_kpi_ships,    self._an_kv_ships    = _mkpi("TOTAL SHIPMENTS",     "Count of records",          P[0])
        self._an_kpi_qty,      self._an_kv_qty      = _mkpi("TOTAL QTY",           "Units shipped",             P[1])
        self._an_kpi_netwt,    self._an_kv_netwt    = _mkpi("TOTAL NET WT (kg)",   "Combined net weight",       P[2])
        self._an_kpi_grosswt,  self._an_kv_grosswt  = _mkpi("TOTAL GROSS WT (kg)", "Combined gross weight",     P[3])
        self._an_kpi_topunit,  self._an_kv_topunit  = _mkpi("TOP UNIT",            "Highest shipping volume",   P[4])
        self._an_kpi_avgwt,    self._an_kv_avgwt    = _mkpi("AVG NET WT / SHIP",   "Net wt per shipment",       P[5])
        for c in (self._an_kpi_ships, self._an_kpi_qty, self._an_kpi_netwt,
                  self._an_kpi_grosswt, self._an_kpi_topunit, self._an_kpi_avgwt):
            kpi_row.addWidget(c)
        bl.addLayout(kpi_row)

        # ── Chart tabs ──
        if MATPLOTLIB_AVAILABLE:
            self._an_chart_tabs = QTabWidget()
            for title, fn, an in [
                ("Monthly Shipments",  "an_fig1","an_ax1"),
                ("Net Wt by Unit",     "an_fig2","an_ax2"),
                ("Qty vs Weight",      "an_fig3","an_ax3"),
                ("Yearly Trend",       "an_fig4","an_ax4"),
                ("Unit Comparison",    "an_fig5","an_ax5"),
            ]:
                tab = QWidget(); tl = QVBoxLayout(tab); tl.setContentsMargins(8,8,8,8)
                fig = Figure(figsize=(12,5), dpi=100); fig.patch.set_facecolor("#FFFFFF")
                ax  = fig.add_subplot(111); fig.subplots_adjust(left=0.08,right=0.97,top=0.88,bottom=0.20)
                canvas = FigureCanvasQTAgg(fig); canvas.setMinimumHeight(320); canvas.setMaximumHeight(360)
                canvas.installEventFilter(self._an_wf)
                tl.addWidget(canvas)
                setattr(self,fn,fig); setattr(self,an,ax); setattr(self,fn+"_canvas",canvas)
                self._an_chart_tabs.addTab(tab, title)
            bl.addWidget(self._an_chart_tabs)

        # ── Insights card ──
        ins_c = create_card(bl); il = QVBoxLayout(ins_c); il.setContentsMargins(16,14,16,14)
        il.addWidget(make_section_label("🏭  Production Insights"))
        ir = QHBoxLayout(); ir.setSpacing(12)
        for attr, title in [("_an_ins1","General Insights"),("_an_ins2","Unit Breakdown (Net Wt)")]:
            f = QFrame(); f.setStyleSheet(f"QFrame{{background:{INPUT_BG};border:1px solid {BORDER_COLOR};border-radius:8px;padding:4px;}}")
            vl = QVBoxLayout(f); vl.setContentsMargins(8,8,8,8)
            t = QLabel(title); t.setFont(QFont(FONT_FAMILY,10,QFont.Weight.Bold)); t.setStyleSheet(f"color:{PRIMARY};border:none;")
            v = QLabel("—"); v.setWordWrap(True); v.setStyleSheet(f"color:{TEXT_SECONDARY};border:none;font-size:11px;")
            vl.addWidget(t); vl.addWidget(v); ir.addWidget(f, stretch=1); setattr(self, attr, v)
        il.addLayout(ir)

    def _ax_style(self, ax, title="", xlabel="", ylabel=""):
        ax.set_facecolor("#F8FAFC"); ax.tick_params(colors="#64748B", labelsize=9)
        for sp in ax.spines.values(): sp.set_color("#E2E8F0"); sp.set_linewidth(0.8)
        if title: ax.set_title(title, fontsize=11, fontweight="bold", color="#0F172A", pad=10)
        if xlabel: ax.set_xlabel(xlabel, fontsize=9, color="#64748B", labelpad=6)
        if ylabel: ax.set_ylabel(ylabel, fontsize=9, color="#64748B", labelpad=6)
        ax.yaxis.grid(True, linestyle="--", alpha=0.45, color="#CBD5E1"); ax.xaxis.grid(False); ax.set_axisbelow(True)

    def _refresh_analysis(self):
        u  = self.an_unit.currentText()
        yr = self.an_year.currentText()
        cond = []; par = []
        if u  != "All": cond.append("company_unit=?"); par.append(u)
        if yr != "All": cond.append("year=?");         par.append(yr)
        where = ("WHERE " + " AND ".join(cond)) if cond else ""
        try:
            conn = get_db_connection()
            if not conn: return
            cur = conn.cursor()
            cur.execute(
                "SELECT company_unit, month, year, "
                "ISNULL(ship_no,'') AS ship_no, "
                "ISNULL(qty,0) AS qty, ISNULL(net_wt,0) AS net_wt, "
                "ISNULL(gross_wt,0) AS gross_wt "
                f"FROM production_records {where} ORDER BY year, month",
                par
            )
            rows = [tuple(r) for r in cur.fetchall()]; conn.close()
        except Exception as e:
            QMessageBox.critical(self,"Error",str(e)); return

        if not rows:
            for lbl in (self._an_kv_ships,self._an_kv_qty,self._an_kv_netwt,
                        self._an_kv_grosswt,self._an_kv_topunit,self._an_kv_avgwt):
                lbl.setText("0")
            self._an_ins1.setText("No data for selected filters."); return

        import pandas as _pd
        df = _pd.DataFrame(rows, columns=["unit","month","year","ship_no","qty","net_wt","gross_wt"])
        for c in ("qty","net_wt","gross_wt"): df[c] = _pd.to_numeric(df[c], errors="coerce").fillna(0)
        df["year"] = df["year"].astype(str)
        month_order = {m:i for i,m in enumerate(MONTH_NAMES,1)}
        df["month_num"] = df["month"].map(month_order).fillna(99).astype(int)

        n_ships  = len(df)
        tot_qty  = df["qty"].sum()
        tot_nw   = df["net_wt"].sum()
        tot_gw   = df["gross_wt"].sum()
        avg_wt   = tot_nw / n_ships if n_ships > 0 else 0
        ug = df.groupby("unit")["net_wt"].sum()
        top_unit = ug.idxmax() if not ug.empty else "—"

        self._an_kv_ships.setText(f"{n_ships:,}")
        self._an_kv_qty.setText(f"{tot_qty:,.0f}")
        self._an_kv_netwt.setText(f"{tot_nw:,.2f}")
        self._an_kv_grosswt.setText(f"{tot_gw:,.2f}")
        self._an_kv_topunit.setText(str(top_unit))
        self._an_kv_avgwt.setText(f"{avg_wt:,.2f}")

        self._an_ins1.setText(
            f"{n_ships:,} shipments · {df['unit'].nunique()} unit(s)\n"
            f"Total Qty: {tot_qty:,.0f}\n"
            f"Net Wt: {tot_nw:,.2f} kg  |  Gross Wt: {tot_gw:,.2f} kg\n"
            f"Avg Net Wt/Ship: {avg_wt:,.2f} kg")
        self._an_ins2.setText(ug.sort_values(ascending=False).apply(lambda v:f"{v:,.2f} kg").to_string() if not ug.empty else "—")

        if not MATPLOTLIB_AVAILABLE: return
        P = ["#2563EB","#0EA5E9","#059669","#D97706","#8B5CF6","#DC2626","#0891B2"]

        def _fin(fig, canvas):
            try: fig.tight_layout(rect=[0,0,1,0.94])
            except: pass
            canvas.draw()

        # Chart 1: Monthly shipments count + net wt (dual axis)
        self.an_ax1.clear()
        mg = df.groupby(["month_num","month"]).agg(ships=("qty","count"), net_wt=("net_wt","sum")).reset_index().sort_values("month_num")
        if not mg.empty:
            x1 = list(range(len(mg))); months_s = mg["month"].tolist()
            bars = self.an_ax1.bar(x1, mg["net_wt"].tolist(), color=P[0], alpha=0.75, width=0.5, edgecolor="white", label="Net Wt (kg)")
            ax1b = self.an_ax1.twinx()
            ax1b.plot(x1, mg["ships"].tolist(), color=P[1], marker="o", linewidth=2, markersize=7, markerfacecolor="white", markeredgewidth=2, label="Shipments")
            ax1b.set_ylabel("Shipment Count", fontsize=9, color=P[1], labelpad=6); ax1b.tick_params(colors=P[1], labelsize=9)
            self.an_ax1.set_xticks(x1); self.an_ax1.set_xticklabels(months_s, rotation=35, ha="right", fontsize=9)
            lines1, labels1 = self.an_ax1.get_legend_handles_labels()
            lines2, labels2 = ax1b.get_legend_handles_labels()
            self.an_ax1.legend(lines1+lines2, labels1+labels2, fontsize=8, framealpha=0.85, loc="upper left", edgecolor=BORDER_COLOR)
        self._ax_style(self.an_ax1, "Monthly Net Weight & Shipment Count", "Month", "Net Wt (kg)")
        _fin(self.an_fig1, self.an_fig1_canvas)

        # Chart 2: Net Wt by Unit (horizontal bar)
        self.an_ax2.clear()
        ug2 = df.groupby("unit")["net_wt"].sum().sort_values(ascending=True)
        if not ug2.empty:
            bars2 = self.an_ax2.barh(ug2.index.tolist(), ug2.values.tolist(),
                                     color=[P[i%len(P)] for i in range(len(ug2))],
                                     alpha=0.9, height=0.55, edgecolor="white")
            mx2 = ug2.max()
            for bar, v in zip(bars2, ug2.values):
                if v > 0:
                    self.an_ax2.text(bar.get_width()+max(mx2*1.22,1e-9)*0.015,
                                     bar.get_y()+bar.get_height()/2,
                                     f"{v:,.2f} kg", va="center", ha="left", fontsize=9, color="#334155", fontweight="600")
            self.an_ax2.set_xlim(0, max(mx2*1.22, 1e-9))
        self._ax_style(self.an_ax2, "Total Net Weight by Company Unit (kg)", ylabel=""); self.an_ax2.set_xlabel("kg", fontsize=9, color="#64748B")
        _fin(self.an_fig2, self.an_fig2_canvas)

        # Chart 3: Qty vs Net Wt scatter by unit
        self.an_ax3.clear()
        units_all = sorted(df["unit"].unique())
        for i, uu in enumerate(units_all):
            sub = df[df["unit"]==uu]
            self.an_ax3.scatter(sub["qty"].tolist(), sub["net_wt"].tolist(),
                                label=uu, color=P[i%len(P)], alpha=0.8, s=60, edgecolors="white", linewidths=0.8)
        self._ax_style(self.an_ax3, "Qty vs Net Weight per Shipment", "Qty", "Net Wt (kg)")
        if units_all: self.an_ax3.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.an_fig3, self.an_fig3_canvas)

        # Chart 4: Yearly trend — net wt + gross wt line
        self.an_ax4.clear()
        yg = df.groupby("year")[["net_wt","gross_wt"]].sum().reset_index().sort_values("year")
        if not yg.empty:
            x4 = list(range(len(yg)))
            self.an_ax4.plot(x4, yg["net_wt"].tolist(),   marker="o", linewidth=2.5, markersize=8, color=P[2],
                             markerfacecolor="white", markeredgewidth=2.5, label="Net Wt")
            self.an_ax4.plot(x4, yg["gross_wt"].tolist(), marker="s", linewidth=2.5, markersize=8, color=P[3],
                             markerfacecolor="white", markeredgewidth=2.5, label="Gross Wt")
            self.an_ax4.fill_between(x4, yg["net_wt"].tolist(), alpha=0.08, color=P[2])
            self.an_ax4.set_xticks(x4); self.an_ax4.set_xticklabels(yg["year"].tolist(), fontsize=10)
            self.an_ax4.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        self._ax_style(self.an_ax4, "Annual Net & Gross Weight Trend (kg)", "Year", "kg")
        _fin(self.an_fig4, self.an_fig4_canvas)

        # Chart 5: Grouped bar — unit × year (qty)
        self.an_ax5.clear()
        pg = df.groupby(["year","unit"])["qty"].sum().reset_index()
        years5  = sorted(pg["year"].unique()); units5 = sorted(pg["unit"].unique())
        n_u = max(len(units5),1); w5 = min(0.7/n_u, 0.3); x5 = list(range(len(years5)))
        for si, uu in enumerate(units5):
            vals = [float(pg[(pg["year"]==y)&(pg["unit"]==uu)]["qty"].sum())
                    if not pg[(pg["year"]==y)&(pg["unit"]==uu)].empty else 0.0 for y in years5]
            offset = (si - n_u/2 + 0.5)*w5
            self.an_ax5.bar([xi+offset for xi in x5], vals, width=w5*0.9, label=uu,
                            color=P[si%len(P)], alpha=0.9, edgecolor="white")
        self.an_ax5.set_xticks(x5); self.an_ax5.set_xticklabels(years5, fontsize=10)
        self._ax_style(self.an_ax5, "Annual Qty by Company Unit", "Year", "Qty")
        if units5: self.an_ax5.legend(fontsize=9, framealpha=0.85, edgecolor=BORDER_COLOR)
        _fin(self.an_fig5, self.an_fig5_canvas)

    def _on_tab_changed(self, index):
        if index == 1:
            self.refresh_view()
        elif index == 2:
            self._refresh_analysis()

    def about_to_show(self):
        self.refresh_view()
        is_admin = (getattr(self.controller,"user_role","") == "Admin")
        self.edit_btn.setVisible(is_admin)
        self.delete_btn.setVisible(is_admin)
        self.imp_btn.setVisible(is_admin)


# ══════════════════════════════════════════════════════════════════════════════
#  SCOPE 3 — HUB PAGE
# ══════════════════════════════════════════════════════════════════════════════
class Scope3Page(QWidget):
    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── Gradient header ───────────────────────────────────────────────────
        hdr = GradientHeader("🌍  Scope 3 Emissions",
                             "Indirect value-chain emissions — select a category below")
        hdr.setFixedHeight(80)
        root.addWidget(hdr)

        # ── Body scroll ───────────────────────────────────────────────────────
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet(f"QScrollArea {{ border:none; background:{BG_COLOR}; }}")
        root.addWidget(scroll, stretch=1)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body)
        bl.setContentsMargins(32, 28, 32, 28)
        bl.setSpacing(24)
        scroll.setWidget(body)

        # ── Summary bar ───────────────────────────────────────────────────────
        summary_bar = QFrame()
        summary_bar.setStyleSheet(f"""
            QFrame {{
                background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
                    stop:0 {PRIMARY_LIGHT}, stop:1 #EDE9FE);
                border-radius: 12px;
                border: 1px solid {PRIMARY}30;
            }}
        """)
        sb_lay = QHBoxLayout(summary_bar)
        sb_lay.setContentsMargins(20, 14, 20, 14)
        sb_lay.setSpacing(32)
        for icon, count, desc in [
            ("✅", "3", "Categories Active"),
            ("⏳", "4", "Coming Soon"),
            ("📊", "Scope 3", "GHG Protocol Category"),
        ]:
            col = QVBoxLayout(); col.setSpacing(1)
            val_lbl = QLabel(f"{icon}  {count}")
            val_lbl.setFont(QFont(FONT_FAMILY, 14, QFont.Weight.Bold))
            val_lbl.setStyleSheet(f"color:{PRIMARY}; background:transparent;")
            desc_lbl = QLabel(desc)
            desc_lbl.setFont(QFont(FONT_FAMILY, 9))
            desc_lbl.setStyleSheet(f"color:{TEXT_MUTED}; background:transparent;")
            col.addWidget(val_lbl); col.addWidget(desc_lbl)
            sb_lay.addLayout(col)
        sb_lay.addStretch()
        bl.addWidget(summary_bar)

        # ── Section label ─────────────────────────────────────────────────────
        sec_lbl = QLabel("EMISSION CATEGORIES")
        sec_lbl.setFont(QFont(FONT_FAMILY, 8, QFont.Weight.Bold))
        sec_lbl.setStyleSheet(f"color:{TEXT_MUTED}; letter-spacing:1.4px;")
        bl.addWidget(sec_lbl)

        # ── Category cards ────────────────────────────────────────────────────
        categories = [
            ("✈️",  "Business Travel",              "BusinessTravelPage",  True,
             "Flights, hotel stays & vehicle trips by employees.",
             PRIMARY, PRIMARY_LIGHT),
            ("🚗",  "Employee Commuting",            "EmployeeCommutePage", True,
             "Daily home-to-office commute, auto-sourced from HR.",
             ACCENT, ACCENT_LIGHT),
            ("📦",  "Purchased Goods & Services",   "PurchaseGoodsPage",   True,
             "Upstream supply-chain emissions from purchased materials.",
             SECONDARY, "#DCFCE7"),
            ("🏗",  "Capital Goods",                None,                  False,
             "Emissions from capital equipment procurement.",
             WARNING, "#FEF3C7"),
            ("⚡",  "Fuel & Energy-Related",         None,                  False,
             "Upstream extraction & transport of fuel/energy.",
             "#7C3AED", "#EDE9FE"),
            ("🚚",  "Upstream Transportation",       None,                  False,
             "Third-party logistics and inbound freight.",
             "#0284C7", "#E0F2FE"),
            ("🗑",  "Waste in Operations",           None,                  False,
             "Waste generated during manufacturing operations.",
             DANGER, "#FEE2E2"),
        ]

        grid = QGridLayout()
        grid.setSpacing(16)

        for idx, (icon, label, target, ready, desc, fg, bg) in enumerate(categories):
            card = QFrame()
            card.setFixedHeight(130)
            card.setCursor(Qt.CursorShape.PointingHandCursor if ready else Qt.CursorShape.ArrowCursor)
            card.setObjectName(f"s3card{idx}")
            base_style = f"""
                QFrame#s3card{idx} {{
                    background: {CARD_COLOR};
                    border: 1.5px solid {BORDER_COLOR};
                    border-radius: 12px;
                    border-left: 4px solid {fg};
                }}
            """
            hover_style = f"""
                QFrame#s3card{idx} {{
                    background: {bg};
                    border: 1.5px solid {fg}60;
                    border-radius: 12px;
                    border-left: 4px solid {fg};
                }}
            """
            card.setStyleSheet(base_style)

            vl = QVBoxLayout(card)
            vl.setContentsMargins(18, 14, 18, 14)
            vl.setSpacing(6)

            top = QHBoxLayout(); top.setSpacing(10)
            icon_lbl = QLabel(icon)
            icon_lbl.setStyleSheet("font-size:22px; background:transparent; border:none;")
            name_lbl = QLabel(label)
            name_lbl.setFont(QFont(FONT_FAMILY, 12, QFont.Weight.Bold))
            name_lbl.setStyleSheet(f"font-size:13px; font-weight:700; color:{fg}; background:transparent; border:none;")
            top.addWidget(icon_lbl); top.addWidget(name_lbl); top.addStretch()
            if ready:
                arr = QLabel("→")
                arr.setStyleSheet(f"color:{fg}; font-size:18px; font-weight:700; background:transparent; border:none;")
                top.addWidget(arr)
            else:
                badge = QLabel("Coming Soon")
                badge.setStyleSheet(f"background:{WARNING}20; color:{WARNING}; border-radius:6px; padding:2px 8px; font-size:9px; font-weight:700; border:1px solid {WARNING}50;")
                top.addWidget(badge)
            vl.addLayout(top)

            desc_lbl = QLabel(desc)
            desc_lbl.setFont(QFont(FONT_FAMILY, 10))
            desc_lbl.setWordWrap(True)
            desc_lbl.setStyleSheet(f"color:{TEXT_MUTED}; background:transparent; border:none;")
            vl.addWidget(desc_lbl)

            def _enter(e, c=card, hs=hover_style): c.setStyleSheet(hs)
            def _leave(e, c=card, bs=base_style): c.setStyleSheet(bs)

            def _make_handler(t=target, l=label, r=ready):
                def handler(event):
                    if r and t:
                        self.controller.show_frame(t)
                    else:
                        QMessageBox.information(self, "Coming Soon", f"'{l}' is not yet implemented.")
                return handler

            card.mousePressEvent = _make_handler()
            card.enterEvent      = _enter
            card.leaveEvent      = _leave
            grid.addWidget(card, idx // 3, idx % 3)

        bl.addLayout(grid)
        bl.addStretch()

    def about_to_show(self):
        pass


# ══════════════════════════════════════════════════════════════════════════════
#  SHARED HELPERS FOR SCOPE 3 PAGES
# ══════════════════════════════════════════════════════════════════════════════
def _s3_units():
    """Return company units list from system_config (same source as rest of app)."""
    return system_config.get("units", [])

def _s3_years():
    """Year range used across the app."""
    return [str(y) for y in range(2020, 2032)]

def _s3_primary_btn():
    return (f"QPushButton {{background:{PRIMARY}; color:white; border:none; border-radius:7px; "
            f"padding:7px 18px; font-size:12px; font-weight:700;}} "
            f"QPushButton:hover {{background:{PRIMARY_DARK};}}")

def _s3_secondary_btn():
    return (f"QPushButton {{background:{PRIMARY_LIGHT}; color:{PRIMARY}; border:none; border-radius:7px; "
            f"padding:7px 16px; font-size:12px; font-weight:700;}} "
            f"QPushButton:hover {{background:{PRIMARY}; color:white;}}")

def _s3_danger_btn():
    return (f"QPushButton {{background:{DANGER}; color:white; border:none; border-radius:7px; "
            f"padding:7px 16px; font-size:12px; font-weight:700;}} "
            f"QPushButton:hover {{background:{DANGER_HOVER};}}")

def _s3_lbl(text):
    l = QLabel(text)
    l.setStyleSheet(f"color:{TEXT_MUTED}; font-size:11px; background:transparent;")
    return l

def _s3_table_style():
    return (f"QTableWidget {{border:1px solid {BORDER_COLOR}; border-radius:10px; "
            f"alternate-background-color:{PRIMARY_LIGHT}; gridline-color:{BORDER_COLOR};}} "
            f"QHeaderView::section {{background:{CARD_COLOR}; color:{TEXT_PRIMARY}; "
            f"font-weight:700; border-bottom:1.5px solid {BORDER_COLOR}; padding:6px 10px;}}")


# ══════════════════════════════════════════════════════════════════════════════
#  SCOPE 3 — BUSINESS TRAVEL
# ══════════════════════════════════════════════════════════════════════════════
class BusinessTravelPage(QWidget):
    COLS = (
        "id","entry_date","month","year","company_unit","category","section",
        "origin","destination","travel_class","trip_type","flight_co2e",
        "country","rooms","nights","hotel_factor","hotel_co2e",
        "vehicle","vehicle_type","fuel","unit","vehicle_factor","distance","vehicle_co2e",
        "document","email",
    )

    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self.flight_rows  = []
        self.hotel_rows   = []
        self.vehicle_rows = []
        self._build_ui()

    # ── UI ────────────────────────────────────────────────────────────────────
    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0)

        # ── Gradient header ───────────────────────────────────────────────────
        hdr = GradientHeader("✈️  Business Travel",
                             "Scope 3 · Flights, hotel stays and vehicle trips")
        hdr.setFixedHeight(80)
        root.addWidget(hdr)

        # Back button row
        nav_bar = QFrame()
        nav_bar.setStyleSheet(f"background:{CARD_COLOR}; border-bottom:1px solid {BORDER_COLOR};")
        nav_bar.setFixedHeight(40)
        nb_lay = QHBoxLayout(nav_bar); nb_lay.setContentsMargins(16,0,16,0)
        back = QPushButton("← Back to Scope 3")
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.setStyleSheet(f"QPushButton{{background:transparent;color:{PRIMARY};border:none;font-size:12px;font-weight:700;}} QPushButton:hover{{color:{PRIMARY_DARK};}}")
        back.clicked.connect(lambda: self.controller.show_frame("Scope3Page"))
        nb_lay.addWidget(back); nb_lay.addStretch()
        root.addWidget(nav_bar)

        # Tabs
        self.tabs = QTabWidget()
        self.tabs.setStyleSheet(f"""
            QTabWidget::pane {{border:none; background:{BG_COLOR};}}
            QTabBar::tab {{padding:10px 22px; font-size:12px; font-weight:600;
                           background:{CARD_COLOR}; color:{TEXT_MUTED};
                           border-bottom:2px solid transparent;}}
            QTabBar::tab:selected {{color:{PRIMARY}; border-bottom:2px solid {PRIMARY};}}
        """)
        root.addWidget(self.tabs, stretch=1)

        entry_tab = QWidget(); self._build_entry_tab(entry_tab)
        self.tabs.addTab(entry_tab, "📝  Data Entry")
        view_tab = QWidget(); self._build_view_tab(view_tab)
        self.tabs.addTab(view_tab, "📋  View Data")
        self.tabs.currentChanged.connect(lambda i: self.refresh_view() if i == 1 else None)

    def _build_entry_tab(self, parent):
        lay = QVBoxLayout(parent); lay.setContentsMargins(20,16,20,16); lay.setSpacing(14)

        # Top controls card
        top = QFrame()
        top.setStyleSheet(f"""
            QFrame {{
                background:{CARD_COLOR};
                border:1px solid {BORDER_COLOR};
                border-radius:12px;
                border-left:4px solid {PRIMARY};
            }}
        """)
        tl = QHBoxLayout(top); tl.setContentsMargins(20,14,20,14); tl.setSpacing(20)

        _lbl_style = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;"

        for lbl_txt, attr, items, cur_fn in [
            ("COMPANY / UNIT", "company_cb", _s3_units(),  lambda: None),
            ("MONTH",          "month_cb",   MONTH_NAMES,  lambda: None),
            ("YEAR",           "year_cb",    _s3_years(),  lambda: None),
        ]:
            col = QVBoxLayout(); col.setSpacing(4)
            lbl = QLabel(lbl_txt); lbl.setStyleSheet(_lbl_style)
            cb = QComboBox(); cb.addItems(items); cb.setMinimumHeight(40); cb.setMinimumWidth(130)
            setattr(self, attr, cb)
            col.addWidget(lbl); col.addWidget(cb)
            tl.addLayout(col)

        self.month_cb.setCurrentIndex(datetime.now().month - 1)
        self.year_cb.setCurrentText(str(datetime.now().year))

        tl.addStretch()
        date_col = QVBoxLayout(); date_col.setSpacing(4)
        date_lbl_top = QLabel("ENTRY DATE"); date_lbl_top.setStyleSheet(_lbl_style)
        date_val = QLabel(f"📅  {datetime.now().strftime('%d %b %Y')}")
        date_val.setFont(QFont(FONT_FAMILY, 11, QFont.Weight.Bold))
        date_val.setStyleSheet(f"color:{TEXT_PRIMARY}; background:transparent;")
        date_col.addWidget(date_lbl_top); date_col.addWidget(date_val)
        tl.addLayout(date_col)
        lay.addWidget(top)

        # Scrollable sections
        scroll = QScrollArea(); scroll.setWidgetResizable(True); scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget(); inner.setStyleSheet(f"background:{BG_COLOR};")
        self.sections_layout = QVBoxLayout(inner)
        self.sections_layout.setContentsMargins(0,0,0,0); self.sections_layout.setSpacing(16)

        self.flights_section = self._make_section("✈️  Flights", "Add Flight", self._add_flight_row)
        self.flights_body    = self.flights_section.property("body")
        self.sections_layout.addWidget(self.flights_section)
        self._add_flight_row()

        self.hotels_section = self._make_section("🏨  Hotels", "Add Hotel", self._add_hotel_row)
        self.hotels_body    = self.hotels_section.property("body")
        self.sections_layout.addWidget(self.hotels_section)
        self._add_hotel_row()

        self.vehicles_section = self._make_section("🚗  Business Vehicles", "Add Vehicle", self._add_vehicle_row)
        self.vehicles_body    = self.vehicles_section.property("body")
        self.sections_layout.addWidget(self.vehicles_section)
        self._add_vehicle_row()

        self.sections_layout.addStretch()
        scroll.setWidget(inner); lay.addWidget(scroll, stretch=1)

        btns = QHBoxLayout(); btns.setSpacing(10)
        sub = QPushButton("💾  Submit All"); sub.setStyleSheet(_s3_primary_btn()); sub.clicked.connect(self.submit_all)
        clr = QPushButton("🗑  Clear All");  clr.setStyleSheet(_s3_secondary_btn()); clr.clicked.connect(self.clear_all)
        btns.addWidget(sub); btns.addWidget(clr); btns.addStretch()
        lay.addLayout(btns)

    def _make_section(self, title, add_lbl, add_fn):
        card = QFrame()
        card.setStyleSheet(f"background:{CARD_COLOR}; border:1px solid {BORDER_COLOR}; border-radius:10px;")
        vl = QVBoxLayout(card); vl.setContentsMargins(16,12,16,12); vl.setSpacing(10)
        hdr = QHBoxLayout()
        t = QLabel(title); t.setStyleSheet(f"font-size:14px;font-weight:700;color:{TEXT_PRIMARY};background:transparent;")
        btn = QPushButton(f"➕ {add_lbl}"); btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setStyleSheet(f"QPushButton{{background:{PRIMARY_LIGHT};color:{PRIMARY};border:none;border-radius:6px;padding:5px 14px;font-size:11px;font-weight:700;}} QPushButton:hover{{background:{PRIMARY};color:white;}}")
        btn.clicked.connect(add_fn)
        hdr.addWidget(t); hdr.addStretch(); hdr.addWidget(btn)
        vl.addLayout(hdr)
        body = QVBoxLayout(); body.setSpacing(8)
        vl.addLayout(body)
        card.setProperty("body", body)
        return card

    def _build_view_tab(self, parent):
        lay = QVBoxLayout(parent); lay.setContentsMargins(20,16,20,16); lay.setSpacing(12)

        # ── Filter card ───────────────────────────────────────────────────────
        fc = QFrame()
        fc.setStyleSheet(f"""
            QFrame {{
                background:{CARD_COLOR};
                border:1px solid {BORDER_COLOR};
                border-radius:12px;
            }}
        """)
        fc_lay = QVBoxLayout(fc); fc_lay.setContentsMargins(18,14,18,14); fc_lay.setSpacing(10)

        _lbl_style = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        _cb_style  = f"""
            QComboBox {{
                border:1.5px solid {BORDER_COLOR};
                border-radius:7px;
                padding:4px 10px;
                background:#F8FAFC;
                color:{TEXT_PRIMARY};
                min-height:36px;
            }}
            QComboBox:focus {{ border-color:{PRIMARY}; }}
            QComboBox::drop-down {{ border:none; width:22px; }}
        """

        # Row 1: filter controls
        filter_row = QHBoxLayout(); filter_row.setSpacing(14)
        self.vw_company = QComboBox(); self.vw_company.addItems(["All"] + _s3_units())
        self.vw_month   = QComboBox(); self.vw_month.addItems(["All"] + MONTH_NAMES)
        self.vw_year    = QComboBox(); self.vw_year.addItems(["All"] + _s3_years())
        self.vw_section = QComboBox(); self.vw_section.addItems(["All", "flight", "hotel", "vehicle"])

        for lbl_txt, w in (("COMPANY / UNIT", self.vw_company),
                            ("MONTH",          self.vw_month),
                            ("YEAR",           self.vw_year),
                            ("SECTION",        self.vw_section)):
            col = QVBoxLayout(); col.setSpacing(4)
            lbl = QLabel(lbl_txt); lbl.setStyleSheet(_lbl_style)
            w.setStyleSheet(_cb_style)
            col.addWidget(lbl); col.addWidget(w)
            filter_row.addLayout(col)
        filter_row.addStretch()
        fc_lay.addLayout(filter_row)

        # Row 2: action buttons
        btn_row = QHBoxLayout(); btn_row.setSpacing(10)
        _btn_style = f"""
            QPushButton {{
                border-radius:8px; padding:7px 18px;
                font-size:12px; font-weight:700; min-height:36px;
            }}
        """
        for txt, fn, bg, fg in [
            ("🔍  Apply Filter",  self.refresh_view,    PRIMARY,       "white"),
            ("✕  Clear",          self._clear_view_filters, "white",   PRIMARY),
            ("✏️  Edit",          self.edit_selected,   PRIMARY_LIGHT, PRIMARY),
            ("🗑  Delete",        self.delete_selected, "#FEE2E2",     DANGER),
            ("📤  Export CSV",    self.export_csv,      PRIMARY_LIGHT, PRIMARY),
        ]:
            b = QPushButton(txt)
            b.setStyleSheet(_btn_style + f"QPushButton{{background:{bg};color:{fg};border:1.5px solid {bg if bg!='white' else BORDER_COLOR};}} QPushButton:hover{{opacity:0.85;}}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(fn)
            btn_row.addWidget(b)
        btn_row.addStretch()
        fc_lay.addLayout(btn_row)
        lay.addWidget(fc)

        # ── KPI row ───────────────────────────────────────────────────────────
        self.bt_kpi_row = QHBoxLayout(); self.bt_kpi_row.setSpacing(14)
        self.bt_kpi_flights  = StatCard("Total Flight CO₂e (kg)",  "0.00", PRIMARY)
        self.bt_kpi_hotels   = StatCard("Total Hotel CO₂e (kg)",   "0.00", ACCENT)
        self.bt_kpi_vehicles = StatCard("Total Vehicle CO₂e (kg)", "0.00", SECONDARY)
        self.bt_kpi_total    = StatCard("Grand Total CO₂e (kg)",   "0.00", WARNING)
        for kpi in (self.bt_kpi_flights, self.bt_kpi_hotels, self.bt_kpi_vehicles, self.bt_kpi_total):
            kpi.setFixedHeight(90)
            self.bt_kpi_row.addWidget(kpi)
        self.bt_kpi_row.addStretch()
        lay.addLayout(self.bt_kpi_row)

        # ── Table ─────────────────────────────────────────────────────────────
        self.view_table = QTableWidget()
        self.view_table.setColumnCount(len(self.COLS))
        self.view_table.setHorizontalHeaderLabels([c.replace("_"," ").title() for c in self.COLS])
        self.view_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.view_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.view_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.view_table.setAlternatingRowColors(True)
        self.view_table.setStyleSheet(_s3_table_style())
        self.view_table.doubleClicked.connect(self._on_double_click)
        lay.addWidget(self.view_table, stretch=1)

    def _clear_view_filters(self):
        self.vw_company.setCurrentIndex(0)
        self.vw_month.setCurrentIndex(0)
        self.vw_year.setCurrentIndex(0)
        self.vw_section.setCurrentIndex(0)
        self.refresh_view()

    # ── DB lookups ────────────────────────────────────────────────────────────
    def _fetch_locations(self):
        try:
            conn = get_db_connection()
            if not conn: return []
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT [country] FROM RMXCarbonDB.dbo.[country_emission_factors]")
            rows = [r[0] for r in cur.fetchall()]; cur.close(); conn.close(); return rows
        except Exception: return []

    def _fetch_hotel_factors(self):
        try:
            conn = get_db_connection()
            if not conn: return []
            cur = conn.cursor()
            cur.execute("SELECT [country],[emission_factor] FROM [RMXCarbonDB].[dbo].[country_emission_factors]")
            rows = cur.fetchall(); cur.close(); conn.close(); return rows
        except Exception: return []

    def _fetch_vehicle_master(self):
        try:
            conn = get_db_connection()
            if not conn: return []
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT vehicle, type, fuel, factor FROM RMXCarbonDB.dbo.Business_travel_emission_factors")
            rows = cur.fetchall(); cur.close(); conn.close(); return rows
        except Exception: return []

    # ── Row builders ──────────────────────────────────────────────────────────
    def _rm_btn(self):
        b = QPushButton("✕")
        b.setStyleSheet(f"QPushButton{{background:{DANGER};color:white;border:none;border-radius:6px;padding:4px 10px;font-size:11px;}} QPushButton:hover{{background:{DANGER_HOVER};}}")
        return b

    def _add_flight_row(self):
        locs = self._fetch_locations()

        # ── Styles ────────────────────────────────────────────────────────────
        _input_ss  = (f"QComboBox,QLineEdit{{background:white;border:1.5px solid {BORDER_COLOR};"
                      f"border-radius:6px;padding:5px 8px;font-size:12px;color:{TEXT_PRIMARY};"
                      f"min-height:34px;}}"
                      f"QComboBox:focus,QLineEdit:focus{{border-color:{PRIMARY};}}"
                      f"QComboBox::drop-down{{border:none;width:20px;}}")
        _ro_ss     = (f"QLineEdit{{background:{INPUT_BG};border:1.5px dashed {BORDER_COLOR};"
                      f"border-radius:6px;padding:5px 8px;font-size:12px;"
                      f"color:{TEXT_MUTED};min-height:34px;}}")
        _lbl_ss    = f"color:{TEXT_MUTED};font-size:10px;font-weight:700;letter-spacing:0.5px;"
        _head_ss   = f"color:{PRIMARY};font-size:11px;font-weight:700;background:transparent;"

        def _lbl(t):
            l = QLabel(t); l.setStyleSheet(_lbl_ss); return l
        def _ro(ph=""):
            e = QLineEdit(); e.setReadOnly(True)
            e.setPlaceholderText(ph); e.setStyleSheet(_ro_ss)
            e.setCursor(Qt.CursorShape.ArrowCursor)
            return e

        # ── Row frame ─────────────────────────────────────────────────────────
        rf = QFrame()
        rf.setStyleSheet(
            f"QFrame#flightRow{{background:{CARD_COLOR};border:1.5px solid {BORDER_COLOR};"
            f"border-radius:10px;}}"
            f"QFrame#flightRow:hover{{border-color:{PRIMARY_LIGHT};}}"
        )
        rf.setObjectName("flightRow")
        outer = QVBoxLayout(rf); outer.setContentsMargins(16,12,16,12); outer.setSpacing(10)

        # Title bar
        title_row = QHBoxLayout(); title_row.setContentsMargins(0,0,0,0)
        icon_lbl  = QLabel("✈️  Flight"); icon_lbl.setStyleSheet(_head_ss)
        rm = self._rm_btn(); rm.setCursor(Qt.CursorShape.PointingHandCursor)
        title_row.addWidget(icon_lbl); title_row.addStretch(); title_row.addWidget(rm)
        outer.addLayout(title_row)

        # Separator
        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{BORDER_COLOR};background:{BORDER_COLOR};max-height:1px;")
        outer.addWidget(sep)

        # ── INPUT row ─────────────────────────────────────────────────────────
        inp_grid = QGridLayout(); inp_grid.setHorizontalSpacing(16); inp_grid.setVerticalSpacing(6)

        origin  = QComboBox(); origin.addItems([""] + locs)
        origin.setStyleSheet(_input_ss); origin.setMinimumWidth(140); origin.setMinimumHeight(36)
        origin.setCursor(Qt.CursorShape.PointingHandCursor)

        dest    = QComboBox(); dest.addItems([""] + locs)
        dest.setStyleSheet(_input_ss); dest.setMinimumWidth(140); dest.setMinimumHeight(36)
        dest.setCursor(Qt.CursorShape.PointingHandCursor)

        t_class = QComboBox(); t_class.addItems(["Economy","Business","First"])
        t_class.setStyleSheet(_input_ss); t_class.setMinimumWidth(120); t_class.setMinimumHeight(36)
        t_class.setCursor(Qt.CursorShape.PointingHandCursor)

        trip    = QComboBox(); trip.addItems(["Single way","Return"])
        trip.setStyleSheet(_input_ss); trip.setMinimumWidth(120); trip.setMinimumHeight(36)
        trip.setCursor(Qt.CursorShape.PointingHandCursor)

        inp_grid.addWidget(_lbl("ORIGIN"),       0,0); inp_grid.addWidget(origin,  1,0)
        inp_grid.addWidget(_lbl("DESTINATION"),  0,1); inp_grid.addWidget(dest,    1,1)
        inp_grid.addWidget(_lbl("CLASS"),        0,2); inp_grid.addWidget(t_class, 1,2)
        inp_grid.addWidget(_lbl("TRIP TYPE"),    0,3); inp_grid.addWidget(trip,    1,3)
        for c in range(4): inp_grid.setColumnStretch(c, 1)
        outer.addLayout(inp_grid)

        # ── OUTPUT row (read-only) ────────────────────────────────────────────
        out_box = QFrame()
        out_box.setStyleSheet(
            f"background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:8px;padding:4px;"
        )
        out_grid = QGridLayout(out_box)
        out_grid.setContentsMargins(12,8,12,8); out_grid.setHorizontalSpacing(16); out_grid.setVerticalSpacing(4)

        co2e   = _ro("auto-calculated")
        doc_le = _ro("No document attached")

        out_grid.addWidget(_lbl("CO₂e (kg)  🔒 Auto"),  0,0)
        out_grid.addWidget(co2e,                          1,0)
        out_grid.addWidget(_lbl("DOCUMENT"),              0,1)
        out_grid.addWidget(doc_le,                        1,1)

        up_btn = QPushButton("📎  Upload Document")
        up_btn.setStyleSheet(_s3_secondary_btn())
        up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        up_btn.setMinimumHeight(36)
        out_grid.addWidget(up_btn, 1, 2)
        out_grid.setColumnStretch(0, 1); out_grid.setColumnStretch(1, 2); out_grid.setColumnStretch(2, 0)
        outer.addWidget(out_box)

        entry = {"frame":rf,"origin":origin,"destination":dest,"travel_class":t_class,
                 "trip_type":trip,"co2e":co2e,"doc":doc_le}
        self.flight_rows.append(entry)
        up_btn.clicked.connect(lambda: self._upload(doc_le))
        rm.clicked.connect(lambda: self._remove_row(rf, self.flight_rows))
        self.flights_body.addWidget(rf)

    def _add_hotel_row(self):
        hotel_data = self._fetch_hotel_factors()
        countries  = [r[0] for r in hotel_data]
        fmap       = {r[0]: float(r[1]) for r in hotel_data}

        _input_ss  = (f"QComboBox,QLineEdit{{background:white;border:1.5px solid {BORDER_COLOR};"
                      f"border-radius:6px;padding:5px 8px;font-size:12px;color:{TEXT_PRIMARY};"
                      f"min-height:34px;}}"
                      f"QComboBox:focus,QLineEdit:focus{{border-color:{PRIMARY};}}"
                      f"QComboBox::drop-down{{border:none;width:20px;}}")
        _ro_ss     = (f"QLineEdit{{background:{INPUT_BG};border:1.5px dashed {BORDER_COLOR};"
                      f"border-radius:6px;padding:5px 8px;font-size:12px;"
                      f"color:{TEXT_MUTED};min-height:34px;}}")
        _lbl_ss    = f"color:{TEXT_MUTED};font-size:10px;font-weight:700;letter-spacing:0.5px;"
        _head_ss   = f"color:{SECONDARY};font-size:11px;font-weight:700;background:transparent;"

        def _lbl(t):
            l = QLabel(t); l.setStyleSheet(_lbl_ss); return l
        def _ro(ph=""):
            e = QLineEdit(); e.setReadOnly(True)
            e.setPlaceholderText(ph); e.setStyleSheet(_ro_ss)
            e.setCursor(Qt.CursorShape.ArrowCursor)
            return e

        rf = QFrame()
        rf.setStyleSheet(
            f"QFrame#hotelRow{{background:{CARD_COLOR};border:1.5px solid {BORDER_COLOR};"
            f"border-radius:10px;}}"
            f"QFrame#hotelRow:hover{{border-color:{ACCENT_LIGHT};}}"
        )
        rf.setObjectName("hotelRow")
        outer = QVBoxLayout(rf); outer.setContentsMargins(16,12,16,12); outer.setSpacing(10)

        title_row = QHBoxLayout(); title_row.setContentsMargins(0,0,0,0)
        icon_lbl  = QLabel("🏨  Hotel Stay"); icon_lbl.setStyleSheet(_head_ss)
        rm = self._rm_btn(); rm.setCursor(Qt.CursorShape.PointingHandCursor)
        title_row.addWidget(icon_lbl); title_row.addStretch(); title_row.addWidget(rm)
        outer.addLayout(title_row)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{BORDER_COLOR};background:{BORDER_COLOR};max-height:1px;")
        outer.addWidget(sep)

        # ── INPUT row ─────────────────────────────────────────────────────────
        inp_grid = QGridLayout(); inp_grid.setHorizontalSpacing(16); inp_grid.setVerticalSpacing(6)

        country = QComboBox(); country.addItems([""] + countries)
        country.setStyleSheet(_input_ss); country.setMinimumHeight(36)
        country.setCursor(Qt.CursorShape.PointingHandCursor)

        rooms = QLineEdit(); rooms.setPlaceholderText("e.g. 2")
        rooms.setStyleSheet(_input_ss); rooms.setMinimumHeight(36); rooms.setMinimumWidth(90)

        nights = QLineEdit(); nights.setPlaceholderText("e.g. 3")
        nights.setStyleSheet(_input_ss); nights.setMinimumHeight(36); nights.setMinimumWidth(90)

        inp_grid.addWidget(_lbl("COUNTRY"),      0,0); inp_grid.addWidget(country, 1,0)
        inp_grid.addWidget(_lbl("ROOMS"),         0,1); inp_grid.addWidget(rooms,   1,1)
        inp_grid.addWidget(_lbl("NIGHTS"),        0,2); inp_grid.addWidget(nights,  1,2)
        inp_grid.setColumnStretch(0, 2); inp_grid.setColumnStretch(1, 1); inp_grid.setColumnStretch(2, 1)
        outer.addLayout(inp_grid)

        # ── OUTPUT row (read-only) ────────────────────────────────────────────
        out_box = QFrame()
        out_box.setStyleSheet(
            f"background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:8px;padding:4px;"
        )
        out_grid = QGridLayout(out_box)
        out_grid.setContentsMargins(12,8,12,8); out_grid.setHorizontalSpacing(16); out_grid.setVerticalSpacing(4)

        factor = _ro("auto from country")
        co2e   = _ro("auto-calculated")
        doc_le = _ro("No document attached")

        out_grid.addWidget(_lbl("EMISSION FACTOR  🔒"),  0,0); out_grid.addWidget(factor, 1,0)
        out_grid.addWidget(_lbl("CO₂e (kg)  🔒 Auto"),   0,1); out_grid.addWidget(co2e,   1,1)
        out_grid.addWidget(_lbl("DOCUMENT"),               0,2); out_grid.addWidget(doc_le, 1,2)

        up_btn = QPushButton("📎  Upload Document")
        up_btn.setStyleSheet(_s3_secondary_btn())
        up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        up_btn.setMinimumHeight(36)
        out_grid.addWidget(up_btn, 1, 3)
        out_grid.setColumnStretch(0,1); out_grid.setColumnStretch(1,1)
        out_grid.setColumnStretch(2,2); out_grid.setColumnStretch(3,0)
        outer.addWidget(out_box)

        def recalc(*_):
            f = fmap.get(country.currentText(), 0.0); factor.setText(str(f))
            try:
                r = int(rooms.text())  if rooms.text()  else 0
                n = int(nights.text()) if nights.text() else 0
                co2e.setText(f"{r*n*f:.4f}")
            except Exception: pass

        country.currentTextChanged.connect(recalc)
        rooms.textChanged.connect(recalc)
        nights.textChanged.connect(recalc)

        entry = {"frame":rf,"country":country,"rooms":rooms,"nights":nights,
                 "factor":factor,"co2e":co2e,"doc":doc_le}
        self.hotel_rows.append(entry)
        up_btn.clicked.connect(lambda: self._upload(doc_le))
        rm.clicked.connect(lambda: self._remove_row(rf, self.hotel_rows))
        self.hotels_body.addWidget(rf)

    def _add_vehicle_row(self):
        data = self._fetch_vehicle_master()
        if not data:
            QMessageBox.warning(self, "Missing Data", "No vehicle emission factors found."); return

        vehicles  = sorted({r[0].strip() for r in data})
        types     = sorted({r[1].strip() for r in data})
        fuels     = sorted({r[2].strip() for r in data})
        fmap      = {(r[0].strip().lower(),r[1].strip().lower(),r[2].strip().lower()): float(r[3]) for r in data}

        _input_ss  = (f"QComboBox,QLineEdit{{background:white;border:1.5px solid {BORDER_COLOR};"
                      f"border-radius:6px;padding:5px 8px;font-size:12px;color:{TEXT_PRIMARY};"
                      f"min-height:34px;}}"
                      f"QComboBox:focus,QLineEdit:focus{{border-color:{PRIMARY};}}"
                      f"QComboBox::drop-down{{border:none;width:20px;}}")
        _ro_ss     = (f"QLineEdit{{background:{INPUT_BG};border:1.5px dashed {BORDER_COLOR};"
                      f"border-radius:6px;padding:5px 8px;font-size:12px;"
                      f"color:{TEXT_MUTED};min-height:34px;}}")
        _lbl_ss    = f"color:{TEXT_MUTED};font-size:10px;font-weight:700;letter-spacing:0.5px;"
        _head_ss   = f"color:{WARNING};font-size:11px;font-weight:700;background:transparent;"

        def _lbl(t):
            l = QLabel(t); l.setStyleSheet(_lbl_ss); return l
        def _ro(ph=""):
            e = QLineEdit(); e.setReadOnly(True)
            e.setPlaceholderText(ph); e.setStyleSheet(_ro_ss)
            e.setCursor(Qt.CursorShape.ArrowCursor)
            return e

        rf = QFrame()
        rf.setStyleSheet(
            f"QFrame#vehicleRow{{background:{CARD_COLOR};border:1.5px solid {BORDER_COLOR};"
            f"border-radius:10px;}}"
            f"QFrame#vehicleRow:hover{{border-color:#FEF3C7;}}"
        )
        rf.setObjectName("vehicleRow")
        outer = QVBoxLayout(rf); outer.setContentsMargins(16,12,16,12); outer.setSpacing(10)

        title_row = QHBoxLayout(); title_row.setContentsMargins(0,0,0,0)
        icon_lbl  = QLabel("🚗  Business Vehicle"); icon_lbl.setStyleSheet(_head_ss)
        rm = self._rm_btn(); rm.setCursor(Qt.CursorShape.PointingHandCursor)
        title_row.addWidget(icon_lbl); title_row.addStretch(); title_row.addWidget(rm)
        outer.addLayout(title_row)

        sep = QFrame(); sep.setFrameShape(QFrame.Shape.HLine)
        sep.setStyleSheet(f"color:{BORDER_COLOR};background:{BORDER_COLOR};max-height:1px;")
        outer.addWidget(sep)

        # ── INPUT row ─────────────────────────────────────────────────────────
        inp_grid = QGridLayout(); inp_grid.setHorizontalSpacing(16); inp_grid.setVerticalSpacing(6)

        vehicle = QComboBox(); vehicle.addItems([""] + vehicles)
        vehicle.setStyleSheet(_input_ss); vehicle.setMinimumHeight(36)
        vehicle.setCursor(Qt.CursorShape.PointingHandCursor)

        vtype = QComboBox(); vtype.addItems([""] + types)
        vtype.setStyleSheet(_input_ss); vtype.setMinimumHeight(36)
        vtype.setCursor(Qt.CursorShape.PointingHandCursor)

        fuel = QComboBox(); fuel.addItems([""] + fuels)
        fuel.setStyleSheet(_input_ss); fuel.setMinimumHeight(36)
        fuel.setCursor(Qt.CursorShape.PointingHandCursor)

        distance = QLineEdit(); distance.setPlaceholderText("Distance in km")
        distance.setStyleSheet(_input_ss); distance.setMinimumHeight(36)

        inp_grid.addWidget(_lbl("VEHICLE"),        0,0); inp_grid.addWidget(vehicle,  1,0)
        inp_grid.addWidget(_lbl("VEHICLE TYPE"),   0,1); inp_grid.addWidget(vtype,    1,1)
        inp_grid.addWidget(_lbl("FUEL TYPE"),      0,2); inp_grid.addWidget(fuel,     1,2)
        inp_grid.addWidget(_lbl("DISTANCE (km)"),  0,3); inp_grid.addWidget(distance, 1,3)
        for c in range(4): inp_grid.setColumnStretch(c, 1)
        outer.addLayout(inp_grid)

        # ── OUTPUT row (read-only) ────────────────────────────────────────────
        out_box = QFrame()
        out_box.setStyleSheet(
            f"background:{INPUT_BG};border:1px solid {BORDER_COLOR};"
            f"border-radius:8px;padding:4px;"
        )
        out_grid = QGridLayout(out_box)
        out_grid.setContentsMargins(12,8,12,8); out_grid.setHorizontalSpacing(16); out_grid.setVerticalSpacing(4)

        unit_le = _ro("km"); unit_le.setText("km")
        factor  = _ro("auto from selection")
        co2e    = _ro("auto-calculated")
        doc_le  = _ro("No document attached")

        out_grid.addWidget(_lbl("UNIT  🔒"),             0,0); out_grid.addWidget(unit_le, 1,0)
        out_grid.addWidget(_lbl("EMISSION FACTOR  🔒"),  0,1); out_grid.addWidget(factor,  1,1)
        out_grid.addWidget(_lbl("CO₂e (kg)  🔒 Auto"),  0,2); out_grid.addWidget(co2e,    1,2)
        out_grid.addWidget(_lbl("DOCUMENT"),              0,3); out_grid.addWidget(doc_le,  1,3)

        up_btn = QPushButton("📎  Upload Document")
        up_btn.setStyleSheet(_s3_secondary_btn())
        up_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        up_btn.setMinimumHeight(36)
        out_grid.addWidget(up_btn, 1, 4)
        out_grid.setColumnStretch(0,0); out_grid.setColumnStretch(1,1)
        out_grid.setColumnStretch(2,1); out_grid.setColumnStretch(3,2); out_grid.setColumnStretch(4,0)
        outer.addWidget(out_box)

        def recalc(*_):
            key = (vehicle.currentText().strip().lower(), vtype.currentText().strip().lower(), fuel.currentText().strip().lower())
            fv = fmap.get(key)
            factor.setText(str(fv) if fv is not None else "")
            if fv is not None:
                try:
                    d = float(distance.text()) if distance.text() else 0.0
                    co2e.setText(f"{d*fv:.4f}")
                except Exception: pass

        vehicle.currentTextChanged.connect(recalc)
        vtype.currentTextChanged.connect(recalc)
        fuel.currentTextChanged.connect(recalc)
        distance.textChanged.connect(recalc)

        entry = {"frame":rf,"vehicle":vehicle,"vehicle_type":vtype,"fuel":fuel,"unit":unit_le,
                 "factor":factor,"distance":distance,"co2e":co2e,"doc":doc_le}
        self.vehicle_rows.append(entry)
        up_btn.clicked.connect(lambda: self._upload(doc_le))
        rm.clicked.connect(lambda: self._remove_row(rf, self.vehicle_rows))
        self.vehicles_body.addWidget(rf)

    # ── Helpers ───────────────────────────────────────────────────────────────
    def _upload(self, doc_le):
        fp, _ = QFileDialog.getOpenFileName(self, "Select Document", "", "All files (*)")
        if fp: doc_le.setText(fp)

    def _remove_row(self, frame, row_list):
        for i, r in enumerate(row_list):
            if r["frame"] is frame:
                frame.deleteLater(); row_list.pop(i); return

    def clear_all(self):
        for r in list(self.flight_rows):  r["frame"].deleteLater()
        self.flight_rows.clear()
        for r in list(self.hotel_rows):   r["frame"].deleteLater()
        self.hotel_rows.clear()
        for r in list(self.vehicle_rows): r["frame"].deleteLater()
        self.vehicle_rows.clear()
        self._add_flight_row(); self._add_hotel_row(); self._add_vehicle_row()

    # ── Submit ────────────────────────────────────────────────────────────────
    def submit_all(self):
        email = getattr(self.controller, "email", "")
        if not email:
            QMessageBox.warning(self, "Validation", "Login email missing."); return

        units = _s3_units()
        company_unit = self.company_cb.currentText().strip().upper()
        if units and company_unit not in [u.upper() for u in units]:
            QMessageBox.warning(self, "Validation", f"Invalid company unit selected."); return

        month = self.month_cb.currentText().strip()
        year  = self.year_cb.currentText().strip()
        entry_date = datetime.now()
        rows = []

        for r in self.flight_rows:
            origin=r["origin"].currentText().strip(); dest=r["destination"].currentText().strip()
            tc=r["travel_class"].currentText().strip(); trip=r["trip_type"].currentText().strip()
            co2t=r["co2e"].text().strip(); doc=r["doc"].text().strip()
            if not (origin or dest or co2t): continue
            try: co2 = float(Decimal(co2t)) if co2t else None
            except: QMessageBox.critical(self,"Validation",f"Invalid CO₂e for flight {origin}→{dest}"); return
            if co2 is not None and not doc: QMessageBox.critical(self,"Validation",f"Document required for flight {origin}→{dest}"); return
            rows.append({"email":email,"entry_date":entry_date,"month":month,"year":year,"company_unit":company_unit,"category":"business travel","section":"flight","origin":origin,"destination":dest,"travel_class":tc,"trip_type":trip,"flight_co2e":co2,"document":doc})

        for r in self.hotel_rows:
            country=r["country"].currentText().strip(); rms=r["rooms"].text().strip()
            nts=r["nights"].text().strip(); fac=r["factor"].text().strip()
            co2t=r["co2e"].text().strip(); doc=r["doc"].text().strip()
            if not (country or rms or co2t): continue
            try: rv=int(rms) if rms else None; nv=int(nts) if nts else None; fv=float(Decimal(fac)) if fac else None; cv=float(Decimal(co2t)) if co2t else None
            except: QMessageBox.critical(self,"Validation",f"Invalid hotel data for {country}"); return
            if cv is not None and not doc: QMessageBox.critical(self,"Validation",f"Document required for hotel {country}"); return
            rows.append({"email":email,"entry_date":entry_date,"month":month,"year":year,"company_unit":company_unit,"category":"business travel","section":"hotel","country":country,"rooms":rv,"nights":nv,"hotel_factor":fv,"hotel_co2e":cv,"document":doc})

        for r in self.vehicle_rows:
            veh=r["vehicle"].currentText().strip(); vt=r["vehicle_type"].currentText().strip()
            fl=r["fuel"].currentText().strip(); unt=r["unit"].text().strip()
            fac=r["factor"].text().strip(); dist=r["distance"].text().strip()
            co2t=r["co2e"].text().strip(); doc=r["doc"].text().strip()
            if not (veh or dist or co2t): continue
            try: fv=float(Decimal(fac)) if fac else None; dv=float(Decimal(dist)) if dist else None; cv=float(Decimal(co2t)) if co2t else None
            except: QMessageBox.critical(self,"Validation",f"Invalid vehicle data for {veh}"); return
            if cv is not None and not doc: QMessageBox.critical(self,"Validation",f"Document required for vehicle {veh}"); return
            rows.append({"email":email,"entry_date":entry_date,"month":month,"year":year,"company_unit":company_unit,"category":"business travel","section":"vehicle","vehicle":veh,"vehicle_type":vt,"fuel":fl,"unit":unt,"vehicle_factor":fv,"distance":dv,"vehicle_co2e":cv,"document":doc})

        if not rows: QMessageBox.information(self,"Nothing to Save","No rows entered."); return

        try:
            conn = get_db_connection()
            if not conn: QMessageBox.critical(self,"DB Error","DB connection not available."); return
            cur = conn.cursor()
            sql = ("INSERT INTO dbo.BusinessTravelRecords "
                   "(email,entry_date,month,year,company_unit,category,section,"
                   "origin,destination,travel_class,trip_type,flight_co2e,"
                   "country,rooms,nights,hotel_factor,hotel_co2e,"
                   "vehicle,vehicle_type,fuel,unit,vehicle_factor,distance,vehicle_co2e,"
                   "document,created_at,updated_at) "
                   "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,GETDATE(),GETDATE())")
            for row in rows:
                cur.execute(sql,(row.get("email"),row.get("entry_date"),row.get("month"),row.get("year"),
                    row.get("company_unit"),row.get("category"),row.get("section"),
                    row.get("origin"),row.get("destination"),row.get("travel_class"),row.get("trip_type"),row.get("flight_co2e"),
                    row.get("country"),row.get("rooms"),row.get("nights"),row.get("hotel_factor"),row.get("hotel_co2e"),
                    row.get("vehicle"),row.get("vehicle_type"),row.get("fuel"),row.get("unit"),
                    row.get("vehicle_factor"),row.get("distance"),row.get("vehicle_co2e"),row.get("document")))
            conn.commit(); cur.close(); conn.close()
            QMessageBox.information(self,"Saved",f"Saved {len(rows)} record(s).")
            self.clear_all(); self.refresh_view()
        except Exception as e:
            logging.exception("BT save error"); QMessageBox.critical(self,"Save Error",str(e))

    # ── View tab ──────────────────────────────────────────────────────────────
    def refresh_view(self):
        comp    = self.vw_company.currentText().strip()
        month   = self.vw_month.currentText().strip()
        year    = self.vw_year.currentText().strip()
        section = self.vw_section.currentText().strip()
        sql = ("SELECT id,entry_date,month,year,company_unit,category,section,"
               "origin,destination,travel_class,trip_type,flight_co2e,"
               "country,rooms,nights,hotel_factor,hotel_co2e,"
               "vehicle,vehicle_type,fuel,unit,vehicle_factor,distance,vehicle_co2e,"
               "document,email FROM dbo.BusinessTravelRecords WHERE 1=1")
        params = []
        if comp    and comp    != "All": sql += " AND company_unit=?"; params.append(comp)
        if month   and month   != "All": sql += " AND month=?";        params.append(month)
        if year    and year    != "All": sql += " AND year=?";         params.append(year)
        if section and section != "All": sql += " AND section=?";      params.append(section)
        sql += " ORDER BY entry_date DESC,id DESC"
        try:
            conn = get_db_connection()
            if not conn: QMessageBox.critical(self,"DB Error","DB connection not available."); return
            cur = conn.cursor(); cur.execute(sql,params); rows = cur.fetchall(); cur.close(); conn.close()
        except Exception as e: logging.exception("BT fetch"); QMessageBox.critical(self,"DB Error",str(e)); return
        self.view_table.setRowCount(0)
        total_f = total_h = total_v = 0.0
        for row in rows:
            ri = self.view_table.rowCount(); self.view_table.insertRow(ri)
            for ci, val in enumerate(row):
                if hasattr(val,"strftime"): val = val.strftime("%Y-%m-%d %H:%M")
                item = QTableWidgetItem("" if val is None else str(val))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.view_table.setItem(ri, ci, item)
            # KPI accumulation (indices: flight_co2e=11, hotel_co2e=16, vehicle_co2e=23)
            try: total_f += float(row[11] or 0)
            except: pass
            try: total_h += float(row[16] or 0)
            except: pass
            try: total_v += float(row[23] or 0)
            except: pass
        self.bt_kpi_flights.set_value(f"{total_f:,.2f}")
        self.bt_kpi_hotels.set_value(f"{total_h:,.2f}")
        self.bt_kpi_vehicles.set_value(f"{total_v:,.2f}")
        self.bt_kpi_total.set_value(f"{total_f+total_h+total_v:,.2f}")

    def export_csv(self):
        if self.view_table.rowCount() == 0: QMessageBox.information(self,"Export","No data to export."); return
        fp, _ = QFileDialog.getSaveFileName(self,"Save CSV","","CSV files (*.csv)")
        if not fp: return
        try:
            with open(fp,"w",newline="",encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow([c.replace("_"," ").title() for c in self.COLS])
                for ri in range(self.view_table.rowCount()):
                    w.writerow([self.view_table.item(ri,ci).text() if self.view_table.item(ri,ci) else "" for ci in range(self.view_table.columnCount())])
            QMessageBox.information(self,"Exported",f"Saved to {fp}")
        except Exception as e: QMessageBox.critical(self,"Export Error",str(e))

    def _on_double_click(self, index):
        col_names = list(self.COLS)
        if index.column() == col_names.index("document"):
            item = self.view_table.item(index.row(), index.column())
            if item and item.text():
                try:
                    if os.name == "nt": os.startfile(item.text())
                    elif shutil.which("xdg-open"): subprocess.Popen(["xdg-open", item.text()])
                except Exception as e: QMessageBox.critical(self,"Open Error",str(e))

    def _can_modify(self):
        return getattr(self.controller,"user_role","").strip().lower() in ("admin","manager")

    def edit_selected(self):
        if not self._can_modify(): QMessageBox.warning(self,"Permission","Only Admin/Manager can edit."); return
        ri = self.view_table.currentRow()
        if ri < 0: QMessageBox.information(self,"Select","Please select a row."); return
        row_id = self.view_table.item(ri,0).text()
        dlg = QDialog(self); dlg.setWindowTitle(f"Edit Record #{row_id}"); dlg.setMinimumWidth(380)
        fl = QFormLayout(dlg)
        company_cb = QComboBox(); company_cb.addItems(_s3_units()); company_cb.setCurrentText(self.view_table.item(ri,4).text() or "")
        month_cb   = QComboBox(); month_cb.addItems(MONTH_NAMES);   month_cb.setCurrentText(self.view_table.item(ri,2).text())
        year_cb    = QComboBox(); year_cb.addItems(_s3_years());     year_cb.setCurrentText(self.view_table.item(ri,3).text())
        flight_le  = QLineEdit(self.view_table.item(ri,11).text() if self.view_table.item(ri,11) else "")
        hotel_le   = QLineEdit(self.view_table.item(ri,16).text() if self.view_table.item(ri,16) else "")
        vehicle_le = QLineEdit(self.view_table.item(ri,23).text() if self.view_table.item(ri,23) else "")
        fl.addRow("Company Unit:", company_cb); fl.addRow("Month:", month_cb); fl.addRow("Year:", year_cb)
        fl.addRow("Flight CO₂e:", flight_le); fl.addRow("Hotel CO₂e:", hotel_le); fl.addRow("Vehicle CO₂e:", vehicle_le)
        bb = QHBoxLayout()
        save_b   = QPushButton("Save");   save_b.setStyleSheet(_s3_primary_btn())
        cancel_b = QPushButton("Cancel"); cancel_b.setStyleSheet(_s3_secondary_btn())
        bb.addWidget(save_b); bb.addWidget(cancel_b); fl.addRow(bb)
        cancel_b.clicked.connect(dlg.reject)
        def do_save():
            try:
                nf = float(flight_le.text())  if flight_le.text().strip()  else None
                nh = float(hotel_le.text())   if hotel_le.text().strip()   else None
                nv = float(vehicle_le.text()) if vehicle_le.text().strip() else None
            except ValueError: QMessageBox.critical(dlg,"Validation","CO₂e must be numeric."); return
            try:
                conn = get_db_connection()
                if not conn: QMessageBox.critical(dlg,"DB Error","Connection not available."); return
                cur = conn.cursor()
                cur.execute("UPDATE dbo.BusinessTravelRecords SET company_unit=?,month=?,year=?,flight_co2e=?,hotel_co2e=?,vehicle_co2e=?,updated_at=GETDATE() WHERE id=?",
                            (company_cb.currentText(),month_cb.currentText(),year_cb.currentText(),nf,nh,nv,int(row_id)))
                conn.commit(); cur.close(); conn.close()
                QMessageBox.information(dlg,"Saved","Record updated."); dlg.accept(); self.refresh_view()
            except Exception as e: QMessageBox.critical(dlg,"DB Error",str(e))
        save_b.clicked.connect(do_save); dlg.exec()

    def delete_selected(self):
        if not self._can_modify(): QMessageBox.warning(self,"Permission","Only Admin/Manager can delete."); return
        ri = self.view_table.currentRow()
        if ri < 0: QMessageBox.information(self,"Select","Please select a row."); return
        row_id = self.view_table.item(ri,0).text()
        if QMessageBox.question(self,"Confirm Delete","Delete this record?",
                                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes: return
        try:
            conn = get_db_connection()
            if not conn: QMessageBox.critical(self,"DB Error","Connection not available."); return
            cur = conn.cursor(); cur.execute("DELETE FROM dbo.BusinessTravelRecords WHERE id=?",(int(row_id),))
            conn.commit(); cur.close(); conn.close()
            QMessageBox.information(self,"Deleted","Record deleted."); self.refresh_view()
        except Exception as e: QMessageBox.critical(self,"DB Error",str(e))

    def about_to_show(self): pass


# ══════════════════════════════════════════════════════════════════════════════
#  SCOPE 3 — EMPLOYEE COMMUTE
# ══════════════════════════════════════════════════════════════════════════════
class EmployeeCommutePage(QWidget):
    COLS = ("EMPCODE","EMPNAME","ADDRESS","DISTANCE","VEHICLE","WORKUNIT",
            "FUELTYPE","MONTH","YEAR","PRESENTDAYS","FACTOR","TOTAL_EMISSION","Emission_Name")

    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self.commute_data  = []
        self.filtered_data = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0)

        # ── Gradient header ───────────────────────────────────────────────────
        hdr = GradientHeader("🚗  Employee Commute Emissions",
                             "Scope 3 · Auto-sourced from HR database (COMBINE.dbo)")
        hdr.setFixedHeight(80)
        root.addWidget(hdr)

        # Nav bar
        nav_bar = QFrame()
        nav_bar.setStyleSheet(f"background:{CARD_COLOR}; border-bottom:1px solid {BORDER_COLOR};")
        nav_bar.setFixedHeight(40)
        nb_lay = QHBoxLayout(nav_bar); nb_lay.setContentsMargins(16,0,16,0)
        back = QPushButton("← Back to Scope 3")
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.setStyleSheet(f"QPushButton{{background:transparent;color:{PRIMARY};border:none;font-size:12px;font-weight:700;}} QPushButton:hover{{color:{PRIMARY_DARK};}}")
        back.clicked.connect(lambda: self.controller.show_frame("Scope3Page"))
        nb_lay.addWidget(back); nb_lay.addStretch()
        root.addWidget(nav_bar)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(20,16,20,16); bl.setSpacing(14)
        root.addWidget(body, stretch=1)

        # ── Filter card ───────────────────────────────────────────────────────
        fc = QFrame()
        fc.setStyleSheet(f"background:{CARD_COLOR}; border:1px solid {BORDER_COLOR}; border-radius:12px;")
        fc_outer = QVBoxLayout(fc); fc_outer.setContentsMargins(18,14,18,14); fc_outer.setSpacing(10)

        _lbl_s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        _cb_s  = f"""
            QComboBox {{
                border:1.5px solid {BORDER_COLOR}; border-radius:7px;
                padding:4px 10px; background:#F8FAFC; color:{TEXT_PRIMARY}; min-height:36px;
            }}
            QComboBox:focus {{ border-color:{PRIMARY}; }}
            QComboBox::drop-down {{ border:none; width:22px; }}
        """
        self.f_wu  = QComboBox(); self.f_wu.addItem("All")
        self.f_veh = QComboBox(); self.f_veh.addItem("All")
        self.f_mon = QComboBox(); self.f_mon.addItem("All")
        self.f_yr  = QComboBox(); self.f_yr.addItem("All")

        filter_row = QHBoxLayout(); filter_row.setSpacing(14)
        for lbl_txt, w in (("WORK UNIT", self.f_wu), ("VEHICLE", self.f_veh),
                            ("MONTH",    self.f_mon), ("YEAR",   self.f_yr)):
            col = QVBoxLayout(); col.setSpacing(4)
            lbl = QLabel(lbl_txt); lbl.setStyleSheet(_lbl_s)
            w.setStyleSheet(_cb_s)
            col.addWidget(lbl); col.addWidget(w)
            filter_row.addLayout(col)
        filter_row.addStretch()
        fc_outer.addLayout(filter_row)

        _btn = f"QPushButton{{border-radius:8px;padding:7px 18px;font-size:12px;font-weight:700;min-height:36px;}}"
        btn_row = QHBoxLayout(); btn_row.setSpacing(10)
        for txt, fn, bg, fg in [
            ("🔍  Apply Filter",    self.apply_filters, PRIMARY,       "white"),
            ("✕  Clear",            self.clear_filters, "white",       PRIMARY),
            ("🔄  Refresh from HR", self._on_refresh,   SECONDARY,     "white"),
            ("📤  Export Excel",    self.export_excel,  PRIMARY_LIGHT, PRIMARY),
        ]:
            b = QPushButton(txt)
            b.setStyleSheet(_btn + f"QPushButton{{background:{bg};color:{fg};border:1.5px solid {bg if bg!='white' else BORDER_COLOR};}}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(fn)
            btn_row.addWidget(b)
        btn_row.addStretch()
        fc_outer.addLayout(btn_row)
        bl.addWidget(fc)

        # ── KPI row ───────────────────────────────────────────────────────────
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(14)
        self.ec_kpi_emp   = StatCard("Total Employees",     "0",    PRIMARY)
        self.ec_kpi_emiss = StatCard("Total Emission (kg)", "0.00", ACCENT)
        self.ec_kpi_dist  = StatCard("Total Distance (km)", "0.00", SECONDARY)
        for kpi in (self.ec_kpi_emp, self.ec_kpi_emiss, self.ec_kpi_dist):
            kpi.setFixedHeight(90); kpi_row.addWidget(kpi)
        kpi_row.addStretch()
        bl.addLayout(kpi_row)

        # ── Table ─────────────────────────────────────────────────────────────
        self.table = QTableWidget()
        self.table.setColumnCount(len(self.COLS))
        self.table.setHorizontalHeaderLabels([c.replace("_"," ").title() for c in self.COLS])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet(_s3_table_style())
        bl.addWidget(self.table, stretch=1)

    # ── DB ────────────────────────────────────────────────────────────────────
    def _process_all_commute_data(self):
        conn = get_db_connection()
        if not conn: QMessageBox.critical(self,"DB Error","Database connection not available."); return
        try:
            cur = conn.cursor()
            cur.execute("SELECT DISTINCT MONTH, YEAR FROM COMBINE.dbo.CATTENDANCE")
            periods = cur.fetchall()
            for period in periods:
                month, year = period.MONTH, period.YEAR
                cur.execute("DELETE FROM employees_commute_emission WHERE MONTH=? AND YEAR=?",(month,year))
                cur.execute("""
                    SELECT e.EMPCODE,e.EMPNAME,e.ADDRESS,e.DISTANCE,e.VEHICLE,e.WORKUNIT,e.FUELTYPE,
                           c.PRESENTDAYS,
                           COALESCE(bm.Factor,vm.Factor,fm.Factor) AS Factor
                    FROM COMBINE.dbo.CEMPLOYEEMASTER e
                    INNER JOIN COMBINE.dbo.CATTENDANCE c ON e.EMPCODE=c.EMPCODE
                    OUTER APPLY (SELECT TOP 1 m.Factor FROM RMXCarbonDB.dbo.emission_master_data m
                        WHERE REPLACE(UPPER(LTRIM(RTRIM(m.Emission_Category))),' ','') COLLATE SQL_Latin1_General_CP1_CI_AS='SCOPE3'
                          AND UPPER(LTRIM(RTRIM(m.Emission_Name))) COLLATE SQL_Latin1_General_CP1_CI_AS='EMPLOYEE COMMUTE'
                          AND UPPER(LTRIM(RTRIM(m.Sub_Emission_Name))) COLLATE SQL_Latin1_General_CP1_CI_AS=UPPER(LTRIM(RTRIM(e.VEHICLE))) COLLATE SQL_Latin1_General_CP1_CI_AS
                          AND UPPER(LTRIM(RTRIM(m.Emission_Type))) COLLATE SQL_Latin1_General_CP1_CI_AS=UPPER(LTRIM(RTRIM(e.FUELTYPE))) COLLATE SQL_Latin1_General_CP1_CI_AS) bm
                    OUTER APPLY (SELECT TOP 1 m.Factor FROM RMXCarbonDB.dbo.emission_master_data m
                        WHERE REPLACE(UPPER(LTRIM(RTRIM(m.Emission_Category))),' ','') COLLATE SQL_Latin1_General_CP1_CI_AS='SCOPE3'
                          AND UPPER(LTRIM(RTRIM(m.Emission_Name))) COLLATE SQL_Latin1_General_CP1_CI_AS='EMPLOYEE COMMUTE'
                          AND UPPER(LTRIM(RTRIM(m.Sub_Emission_Name))) COLLATE SQL_Latin1_General_CP1_CI_AS=UPPER(LTRIM(RTRIM(e.VEHICLE))) COLLATE SQL_Latin1_General_CP1_CI_AS) vm
                    OUTER APPLY (SELECT TOP 1 m.Factor FROM RMXCarbonDB.dbo.emission_master_data m
                        WHERE REPLACE(UPPER(LTRIM(RTRIM(m.Emission_Category))),' ','') COLLATE SQL_Latin1_General_CP1_CI_AS='SCOPE3'
                          AND UPPER(LTRIM(RTRIM(m.Emission_Name))) COLLATE SQL_Latin1_General_CP1_CI_AS='EMPLOYEE COMMUTE'
                          AND UPPER(LTRIM(RTRIM(m.Emission_Type))) COLLATE SQL_Latin1_General_CP1_CI_AS=UPPER(LTRIM(RTRIM(e.FUELTYPE))) COLLATE SQL_Latin1_General_CP1_CI_AS) fm
                    WHERE c.MONTH=? AND c.YEAR=?
                """,(month,year))
                for row in cur.fetchall():
                    wu = row[5]
                    if isinstance(wu,str) and wu.strip().upper()=="GNOID": wu="2B-4"
                    total = (Decimal(str(row[7] or 0)) * 2 * Decimal(str(row[3] or 0)) * Decimal(str(row[8] or 0))).quantize(Decimal("0.0001"),rounding=ROUND_HALF_UP)
                    cur.execute("INSERT INTO employees_commute_emission (EMPCODE,EMPNAME,ADDRESS,DISTANCE,VEHICLE,WORKUNIT,FUELTYPE,MONTH,YEAR,PRESENTDAYS,FACTOR,TOTAL_EMISSION,Emission_Name) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                (row[0],row[1],row[2],row[3] or 0.0,row[4],wu,row[6],month,year,row[7] or 0,row[8] or 0.0,total,"Employee Commute"))
            conn.commit()
        except pyodbc.Error as e: QMessageBox.critical(self,"DB Error",f"Failed:\n{e}")
        finally:
            try: conn.close()
            except: pass

    def _load_data(self):
        conn = get_db_connection()
        if not conn: return
        try:
            cur = conn.cursor()
            cur.execute("SELECT EMPCODE,EMPNAME,ADDRESS,DISTANCE,VEHICLE,WORKUNIT,FUELTYPE,MONTH,YEAR,PRESENTDAYS,FACTOR,TOTAL_EMISSION,Emission_Name FROM employees_commute_emission ORDER BY YEAR DESC,MONTH DESC,EMPCODE")
            self.commute_data = [list(r) for r in cur.fetchall()]
            self.filtered_data = self.commute_data[:]
            self._update_filters(); self._display(self.filtered_data)
        except pyodbc.Error as e: QMessageBox.critical(self,"DB Error",f"Failed to load:\n{e}")
        finally:
            try: conn.close()
            except: pass

    def _update_filters(self):
        if not self.commute_data: return
        for cb, idx in ((self.f_wu,5),(self.f_veh,4),(self.f_mon,7),(self.f_yr,8)):
            items = sorted({str(r[idx]) for r in self.commute_data if r[idx] is not None})
            cb.blockSignals(True); cb.clear(); cb.addItem("All"); cb.addItems(items); cb.blockSignals(False)

    def _display(self, data):
        self.table.setRowCount(0)
        total_emiss = 0.0; total_dist = 0.0
        for row in data:
            ri = self.table.rowCount(); self.table.insertRow(ri)
            for ci, val in enumerate(row):
                if isinstance(val, Decimal): val = str(val.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
                elif val is None: val = "0.00"
                item = QTableWidgetItem(str(val).strip()); item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(ri, ci, item)
            try: total_emiss += float(str(row[11] or 0))
            except: pass
            try: total_dist  += float(str(row[3]  or 0))
            except: pass
        self.ec_kpi_emp.set_value(str(len(data)))
        self.ec_kpi_emiss.set_value(f"{total_emiss:,.2f}")
        self.ec_kpi_dist.set_value(f"{total_dist:,.2f}")

    def apply_filters(self):
        wu=self.f_wu.currentText(); ve=self.f_veh.currentText(); mo=self.f_mon.currentText(); yr=self.f_yr.currentText()
        self.filtered_data=[r for r in self.commute_data if (wu=="All" or r[5]==wu) and (ve=="All" or r[4]==ve) and (mo=="All" or r[7]==mo) and (yr=="All" or str(r[8])==yr)]
        self._display(self.filtered_data)

    def clear_filters(self):
        for cb in (self.f_wu,self.f_veh,self.f_mon,self.f_yr): cb.setCurrentIndex(0)
        self.filtered_data=self.commute_data[:]; self._display(self.filtered_data)

    def _on_refresh(self):
        self.setCursor(Qt.CursorShape.WaitCursor)
        try: self._process_all_commute_data(); self._load_data(); QMessageBox.information(self,"Refreshed","Data refreshed successfully!")
        finally: self.unsetCursor()

    def export_excel(self):
        if not self.filtered_data: QMessageBox.warning(self,"No Data","No data to export."); return
        fp,_ = QFileDialog.getSaveFileName(self,"Save Excel","","Excel (*.xlsx)")
        if not fp: return
        try: pd.DataFrame(self.filtered_data,columns=list(self.COLS)).to_excel(fp,index=False); QMessageBox.information(self,"Exported",f"Saved to {fp}")
        except Exception as e: QMessageBox.critical(self,"Export Error",str(e))

    def about_to_show(self): pass


# ══════════════════════════════════════════════════════════════════════════════
#  SCOPE 3 — PURCHASED GOODS & SERVICES
# ══════════════════════════════════════════════════════════════════════════════
class PurchaseGoodsPage(QWidget):
    COLS = ("Company Unit","Month","Year","Item Name","Emission Name",
            "Sub Emission Name","Emission Type","Unit","QTY","Factor","Total")

    def __init__(self, parent=None, controller=None):
        super().__init__(parent)
        self.controller = controller
        self.purchase_data = []
        self.filtered_data = []
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self); root.setContentsMargins(0,0,0,0); root.setSpacing(0)

        # ── Gradient header ───────────────────────────────────────────────────
        hdr = GradientHeader("📦  Purchased Goods & Services",
                             "Scope 3 · Auto-sourced from ERP via dbo.Purchase_Good_and_Services view")
        hdr.setFixedHeight(80)
        root.addWidget(hdr)

        # Nav bar
        nav_bar = QFrame()
        nav_bar.setStyleSheet(f"background:{CARD_COLOR}; border-bottom:1px solid {BORDER_COLOR};")
        nav_bar.setFixedHeight(40)
        nb_lay = QHBoxLayout(nav_bar); nb_lay.setContentsMargins(16,0,16,0)
        back = QPushButton("← Back to Scope 3")
        back.setCursor(Qt.CursorShape.PointingHandCursor)
        back.setStyleSheet(f"QPushButton{{background:transparent;color:{PRIMARY};border:none;font-size:12px;font-weight:700;}} QPushButton:hover{{color:{PRIMARY_DARK};}}")
        back.clicked.connect(lambda: self.controller.show_frame("Scope3Page"))
        nb_lay.addWidget(back); nb_lay.addStretch()
        root.addWidget(nav_bar)

        body = QWidget(); body.setStyleSheet(f"background:{BG_COLOR};")
        bl = QVBoxLayout(body); bl.setContentsMargins(20,16,20,16); bl.setSpacing(14)
        root.addWidget(body, stretch=1)

        # ── Filter card ───────────────────────────────────────────────────────
        fc = QFrame()
        fc.setStyleSheet(f"background:{CARD_COLOR}; border:1px solid {BORDER_COLOR}; border-radius:12px;")
        fc_outer = QVBoxLayout(fc); fc_outer.setContentsMargins(18,14,18,14); fc_outer.setSpacing(10)

        _lbl_s = f"color:{TEXT_MUTED};font-size:9px;font-weight:700;letter-spacing:0.8px;border:none;"
        _cb_s  = f"""
            QComboBox {{
                border:1.5px solid {BORDER_COLOR}; border-radius:7px;
                padding:4px 10px; background:#F8FAFC; color:{TEXT_PRIMARY}; min-height:36px;
            }}
            QComboBox:focus {{ border-color:{PRIMARY}; }}
            QComboBox::drop-down {{ border:none; width:22px; }}
        """
        self.f_co = QComboBox(); self.f_co.addItem("All")
        self.f_mo = QComboBox(); self.f_mo.addItem("All")
        self.f_yr = QComboBox(); self.f_yr.addItem("All")
        self.f_se = QComboBox(); self.f_se.addItem("All")
        self.f_et = QComboBox(); self.f_et.addItem("All")

        filter_row = QHBoxLayout(); filter_row.setSpacing(14)
        for lbl_txt, w in (("COMPANY", self.f_co), ("MONTH", self.f_mo),
                            ("YEAR",   self.f_yr), ("SUB EMISSION", self.f_se),
                            ("TYPE",   self.f_et)):
            col = QVBoxLayout(); col.setSpacing(4)
            lbl = QLabel(lbl_txt); lbl.setStyleSheet(_lbl_s)
            w.setStyleSheet(_cb_s)
            col.addWidget(lbl); col.addWidget(w)
            filter_row.addLayout(col)
        filter_row.addStretch()
        fc_outer.addLayout(filter_row)

        _btn = f"QPushButton{{border-radius:8px;padding:7px 18px;font-size:12px;font-weight:700;min-height:36px;}}"
        btn_row = QHBoxLayout(); btn_row.setSpacing(10)
        for txt, fn, bg, fg in [
            ("🔍  Apply Filter",   self.apply_filters, PRIMARY,       "white"),
            ("✕  Clear",           self.clear_filters, "white",       PRIMARY),
            ("🔄  Refresh Source", self._on_refresh,   SECONDARY,     "white"),
            ("📤  Export Excel",   self.export_excel,  PRIMARY_LIGHT, PRIMARY),
        ]:
            b = QPushButton(txt)
            b.setStyleSheet(_btn + f"QPushButton{{background:{bg};color:{fg};border:1.5px solid {bg if bg!='white' else BORDER_COLOR};}}")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(fn)
            btn_row.addWidget(b)
        btn_row.addStretch()
        fc_outer.addLayout(btn_row)
        bl.addWidget(fc)

        # ── KPI row ───────────────────────────────────────────────────────────
        kpi_row = QHBoxLayout(); kpi_row.setSpacing(14)
        self.pg_kpi_items = StatCard("Total Items",      "0",    PRIMARY)
        self.pg_kpi_qty   = StatCard("Total Quantity",   "0.00", ACCENT)
        self.pg_kpi_emiss = StatCard("Total CO₂e (kg)",  "0.00", SECONDARY)
        for kpi in (self.pg_kpi_items, self.pg_kpi_qty, self.pg_kpi_emiss):
            kpi.setFixedHeight(90); kpi_row.addWidget(kpi)
        kpi_row.addStretch()
        bl.addLayout(kpi_row)

        # ── Table ─────────────────────────────────────────────────────────────
        self.table = QTableWidget()
        self.table.setColumnCount(len(self.COLS))
        self.table.setHorizontalHeaderLabels(list(self.COLS))
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setStyleSheet(_s3_table_style())
        self.table.doubleClicked.connect(self._on_double_click)
        bl.addWidget(self.table, stretch=1)

    # ── DB ────────────────────────────────────────────────────────────────────
    def _process_purchase_data(self):
        conn = get_db_connection()
        if not conn: QMessageBox.critical(self,"DB Error","Database connection not available."); return
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM INFORMATION_SCHEMA.VIEWS WHERE TABLE_NAME='Purchase_Good_and_Services'")
            if cur.fetchone()[0] == 0:
                QMessageBox.critical(self,"Missing View","The view 'dbo.Purchase_Good_and_Services' does not exist."); return
            cur.execute("DELETE FROM purchase_good_and_service")
            cur.execute("""
                SELECT p.company_unit,p.Month,p.Year,p.ItemName,
                       p.[Standard Item Group],p.[Material Category],p.[Standard UOM],
                       p.QTY,e.Sub_Emission_Name,e.Emission_Type,e.Unit,e.Factor
                FROM dbo.Purchase_Good_and_Services p
                LEFT JOIN emission_master_data e
                    ON p.[Standard Item Group] COLLATE SQL_Latin1_General_CP1_CI_AS=e.Sub_Emission_Name COLLATE SQL_Latin1_General_CP1_CI_AS
                   AND p.[Material Category]   COLLATE SQL_Latin1_General_CP1_CI_AS=e.Emission_Type    COLLATE SQL_Latin1_General_CP1_CI_AS
                   AND p.[Standard UOM]        COLLATE SQL_Latin1_General_CP1_CI_AS=e.Unit             COLLATE SQL_Latin1_General_CP1_CI_AS
                ORDER BY p.company_unit,p.Month,p.Year,p.ItemName
            """)
            count = 0
            for row in cur.fetchall():
                try:
                    cu=row[0] or "Unknown"; mo=row[1] or "Unknown"; yr=row[2] or "Unknown"; nm=row[3] or "Unknown"
                    se=row[8] or "Unknown"; et=row[9] or "Unknown"; un=row[10] or (row[6] if row[6] else "Unknown")
                    qty=row[7] or 0; fac=row[11] or 0
                    total=(Decimal(str(qty))*Decimal(str(fac))).quantize(Decimal("0.0001"),rounding=ROUND_HALF_UP)
                    cur.execute("INSERT INTO purchase_good_and_service (company_unit,Month,Year,ItemName,Emission_Name,Sub_Emission_Name,Emission_Type,Unit,QTY,Factor,total) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                                (cu,mo,yr,nm,"Purchase Goods and Services",se,et,un,qty,fac,total))
                    count += 1
                except Exception as e: logging.error(f"PurchaseGoods row error:{e}"); continue
            conn.commit(); logging.info(f"PurchaseGoods: processed {count} rows.")
        except Exception as e: logging.exception("Purchase ETL"); QMessageBox.critical(self,"Error",f"Failed:\n{e}")
        finally:
            try: conn.close()
            except: pass

    def _load_data(self):
        conn = get_db_connection()
        if not conn: return
        try:
            cur = conn.cursor()
            cur.execute("SELECT company_unit,Month,Year,ItemName,Emission_Name,Sub_Emission_Name,Emission_Type,Unit,QTY,Factor,total FROM purchase_good_and_service ORDER BY Year DESC,Month DESC,company_unit,ItemName")
            self.purchase_data = [list(r) for r in cur.fetchall()]
            self.filtered_data = self.purchase_data[:]
            self._update_filters(); self._display(self.filtered_data)
        except Exception as e: QMessageBox.critical(self,"DB Error",f"Failed:\n{e}")
        finally:
            try: conn.close()
            except: pass

    def _update_filters(self):
        if not self.purchase_data: return
        for cb, idx in ((self.f_co,0),(self.f_mo,1),(self.f_yr,2),(self.f_se,5),(self.f_et,6)):
            items = sorted({str(r[idx]) for r in self.purchase_data if r[idx] is not None})
            cb.blockSignals(True); cb.clear(); cb.addItem("All"); cb.addItems(items); cb.blockSignals(False)

    def _display(self, data):
        self.table.setRowCount(0)
        total_qty = 0.0; total_emiss = 0.0
        for row in data:
            ri = self.table.rowCount(); self.table.insertRow(ri)
            for ci, val in enumerate(row):
                if isinstance(val, Decimal): val = str(val.quantize(Decimal("0.01"),rounding=ROUND_HALF_UP))
                elif val is None: val = "0.00"
                item = QTableWidgetItem(str(val).strip()); item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(ri, ci, item)
            try: total_qty   += float(str(row[8]  or 0))
            except: pass
            try: total_emiss += float(str(row[10] or 0))
            except: pass
        self.pg_kpi_items.set_value(str(len(data)))
        self.pg_kpi_qty.set_value(f"{total_qty:,.2f}")
        self.pg_kpi_emiss.set_value(f"{total_emiss:,.2f}")

    def apply_filters(self):
        co=self.f_co.currentText(); mo=self.f_mo.currentText(); yr=self.f_yr.currentText(); se=self.f_se.currentText(); et=self.f_et.currentText()
        self.filtered_data=[r for r in self.purchase_data if (co=="All" or r[0]==co) and (mo=="All" or r[1]==mo) and (yr=="All" or r[2]==yr) and (se=="All" or r[5]==se) and (et=="All" or r[6]==et)]
        self._display(self.filtered_data)

    def clear_filters(self):
        for cb in (self.f_co,self.f_mo,self.f_yr,self.f_se,self.f_et): cb.setCurrentIndex(0)
        self.filtered_data=self.purchase_data[:]; self._display(self.filtered_data)

    def _on_refresh(self):
        self.setCursor(Qt.CursorShape.WaitCursor)
        try: self._process_purchase_data(); self._load_data(); QMessageBox.information(self,"Refreshed","Data refreshed successfully!")
        finally: self.unsetCursor()

    def export_excel(self):
        if not self.filtered_data: QMessageBox.warning(self,"No Data","No data to export."); return
        fp,_ = QFileDialog.getSaveFileName(self,"Save Excel","","Excel (*.xlsx)")
        if not fp: return
        try: pd.DataFrame(self.filtered_data,columns=list(self.COLS)).to_excel(fp,index=False); QMessageBox.information(self,"Exported",f"Saved to {fp}")
        except Exception as e: QMessageBox.critical(self,"Export Error",str(e))

    def _on_double_click(self, index):
        ri = index.row()
        details = "\n".join(f"{self.COLS[ci]}: {self.table.item(ri,ci).text() if self.table.item(ri,ci) else ''}" for ci in range(len(self.COLS)))
        QMessageBox.information(self,"Record Details",details)

    def about_to_show(self):
        self._load_data()


# ─────────────────────────────────────────────────────────────
class MainApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RMX Joss — Carbon Tracking System")
        self.resize(1280, 720)
        self.setMinimumSize(900, 600)
        self.setStyleSheet(APP_STYLESHEET)

        self.current_user = ""
        self.user_role    = ""
        self.company_unit = ""
        self.email        = ""

        self.central_widget = QWidget()
        self.setCentralWidget(self.central_widget)
        self.main_layout = QHBoxLayout(self.central_widget)
        self.main_layout.setContentsMargins(0,0,0,0); self.main_layout.setSpacing(0)

        self.sidebar = Sidebar(self); self.sidebar.hide()
        self.main_layout.addWidget(self.sidebar)

        self.right_container = QWidget()
        self.right_layout = QVBoxLayout(self.right_container)
        self.right_layout.setContentsMargins(0,0,0,0); self.right_layout.setSpacing(0)
        self.main_layout.addWidget(self.right_container, stretch=1)
    
        self.frames = QStackedWidget()
        self.right_layout.addWidget(self.frames, stretch=1)

        self.pages = {}
        for page_class in (
            LoginPage, HomePage, AdminPage,
            EnergyPage, RefrigerantPage, WaterWastewaterPage, WastePage, AnalysisPage,
            ProductionPage,
            Scope3Page, BusinessTravelPage, EmployeeCommutePage, PurchaseGoodsPage,
        ):
            page_name = page_class.__name__
            frame = page_class(parent=self.frames, controller=self)
            self.frames.addWidget(frame)
            self.pages[page_name] = frame

        self.pages["LoginPage"].login_success.connect(self.on_login_success)
        self.show_frame("LoginPage")

        self.db_worker = DBLoadWorker()
        self.db_worker.finished.connect(self.on_db_loaded)
        self.db_worker.start()

    def on_db_loaded(self):
        pass  # DB loaded successfully

    def on_login_success(self, *args):
        # Initialize DB in background on successful login to ensure all tables/columns exist
        try:
            threading.Thread(target=init_db, daemon=True).start()
        except: pass
        self.sidebar.apply_role(self.user_role)
        self.sidebar.show()
        self.show_frame("HomePage")

    def logout(self):
        self.current_user = ""; self.user_role = ""
        self.company_unit = ""; self.email = ""
        self.sidebar.hide()
        self.pages["LoginPage"].reset()
        self.show_frame("LoginPage")

    def show_frame(self, page_name: str):
        if page_name in self.pages:
            target_page = self.pages[page_name]
            self.frames.setCurrentWidget(target_page)
            if hasattr(target_page, "about_to_show"):
                try: target_page.about_to_show()
                except: pass
            self.sidebar.set_active(page_name)
            target_page.update()

if __name__ == "__main__":
    load_config()
    # Suppress Qt DirectWrite font warnings for legacy bitmap fonts
    import os
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.fonts=false")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    # Set a clean default font to avoid DirectWrite issues with legacy bitmap fonts
    default_font = QFont("Segoe UI", 10)
    default_font.setStyleHint(QFont.StyleHint.SansSerif)
    app.setFont(default_font)
    # Database initialization is handled inside DBLoadWorker and on_login_success to avoid race conditions.
    window = MainApp()
    window.showMaximized()
    sys.exit(app.exec())
