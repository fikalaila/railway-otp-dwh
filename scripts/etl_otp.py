import os
import sqlite3
import pandas as pd
from datetime import datetime, timedelta
import random

# Konfigurasi Path (Kompatibel untuk Google Colab & GitHub Actions)
if '__file__' in globals():
    BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
else:
    BASE_DIR = os.getcwd()

RAW_DIR = os.path.join(BASE_DIR, 'data', 'raw')
DB_PATH = os.path.join(BASE_DIR, 'warehouse', 'railway_otp.db')

os.makedirs(RAW_DIR, exist_ok=True)
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

def generate_mock_sensor_logs(file_path):
    """Simulasi log mentah dari sensor Axle Counter/RFID di stasiun (Non-OLTP)."""
    stations = [
        ('BD', 'Bandung', 'Daop 2', 'Besar'),
        ('KAC', 'Kiaracondong', 'Daop 2', 'Kelas 1'),
        ('CMI', 'Cimahi', 'Daop 2', 'Kelas 1'),
        ('PDL', 'Padalarang', 'Daop 2', 'Kelas 1'),
        ('PWK', 'Purwakarta', 'Daop 2', 'Kelas 1'),
        ('CKP', 'Cikampek', 'Daop 1', 'Besar'),
        ('BKS', 'Bekasi', 'Daop 1', 'Besar'),
        ('JNG', 'Jatinegara', 'Daop 1', 'Besar'),
        ('GMR', 'Gambir', 'Daop 1', 'Besar'),
        ('CN', 'Cirebon', 'Daop 3', 'Besar')
    ]
    
    trains = [
        ('KA-43', 'Argo Parahyangan', 'Eksekutif'),
        ('KA-44', 'Argo Parahyangan', 'Eksekutif'),
        ('KA-111', 'Ciremai', 'Campuran'),
        ('KA-112', 'Ciremai', 'Campuran'),
        ('KA-251', 'Serayu', 'Ekonomi'),
        ('KA-252', 'Serayu', 'Ekonomi'),
        ('KA-105', 'Gajayana', 'Eksekutif'),
        ('KA-81', 'Taksaka', 'Eksekutif'),
        ('KA-131', 'Harina', 'Campuran'),
        ('KA-215', 'Cikuray', 'Ekonomi')
    ]
    
    records = []
    base_date = datetime.now().strftime('%Y-%m-%d')
    
    for i in range(60):
        st = random.choice(stations)
        tr = random.choice(trains)
        sched_arr_hour = random.randint(5, 22)
        sched_arr = datetime.strptime(f"{base_date} {sched_arr_hour:02d}:00:00", "%Y-%m-%d %H:%M:%S")
        
        # Simulasi delay sensor antara -1 menit (lebih awal) hingga +18 menit
        delay_arr = random.choice([-1, 0, 1, 2, 3, 4, 8, 12, 18])
        actual_arr = sched_arr + timedelta(minutes=delay_arr)
        
        # Waktu berhenti di stasiun dijadwalkan 5 menit
        sched_dep = sched_arr + timedelta(minutes=5)
        actual_dep = actual_arr + timedelta(minutes=random.randint(4, 7))
        
        records.append({
            'sensor_event_id': f"SNS-{random.randint(10000,99999)}",
            'station_code': st[0],
            'station_name': st[1],
            'daop_region': st[2],
            'station_class': st[3],
            'train_number': tr[0],
            'train_name': tr[1],
            'service_class': tr[2],
            'scheduled_arrival': sched_arr.strftime("%Y-%m-%d %H:%M:%S"),
            'actual_arrival_sensor': actual_arr.strftime("%Y-%m-%d %H:%M:%S"),
            'scheduled_departure': sched_dep.strftime("%Y-%m-%d %H:%M:%S"),
            'actual_departure_sensor': actual_dep.strftime("%Y-%m-%d %H:%M:%S")
        })
        
    df_raw = pd.DataFrame(records)
    df_raw.to_csv(file_path, index=False)
    print(f"[EXTRACT] Log sensor berhasil diekstrak ke: {file_path}")

def run_etl():
    today_str = datetime.now().strftime('%Y%m%d')
    raw_file = os.path.join(RAW_DIR, f"sensor_log_{today_str}.csv")
    
    # 1. EXTRACT: Ambil file log sensor (generate jika belum ada untuk simulasi CI/CD)
    if not os.path.exists(raw_file):
        generate_mock_sensor_logs(raw_file)
    df = pd.read_csv(raw_file)
    
    # 2. TRANSFORM: Pembersihan & Kalkulasi Metrik OTP
    df.drop_duplicates(subset=['station_code', 'train_number', 'scheduled_arrival'], inplace=True)
    
    time_cols = ['scheduled_arrival', 'actual_arrival_sensor', 'scheduled_departure', 'actual_departure_sensor']
    for col in time_cols:
        df[col] = pd.to_datetime(df[col])
        
    # Hitung deviasi dalam menit
    df['arrival_delay_min'] = (df['actual_arrival_sensor'] - df['scheduled_arrival']).dt.total_seconds() / 60.0
    df['departure_delay_min'] = (df['actual_departure_sensor'] - df['scheduled_departure']).dt.total_seconds() / 60.0
    
    # Aturan Bisnis OTP: Tepat waktu jika keterlambatan kedatangan <= 5 menit
    df['is_on_time'] = df['arrival_delay_min'].apply(lambda x: 1 if x <= 5 else 0)
    
    # Pembuatan Surrogate Keys untuk Dimensi
    df['date_key'] = df['scheduled_arrival'].dt.strftime('%Y%m%d').astype(int)
    df['hour_24'] = df['scheduled_arrival'].dt.hour
    
    # Siapkan Tabel Dimensi
    dim_station = df[['station_code', 'station_name', 'daop_region', 'station_class']].drop_duplicates().reset_index(drop=True)
    dim_station['station_key'] = dim_station.index + 1
    
    dim_train = df[['train_number', 'train_name', 'service_class']].drop_duplicates().reset_index(drop=True)
    dim_train['train_key'] = dim_train.index + 1
    
    dim_date = pd.DataFrame({
        'date_key': df['date_key'].unique(),
        'full_date': df['scheduled_arrival'].dt.strftime('%Y-%m-%d').unique(),
        'day_of_week': df['scheduled_arrival'].dt.day_name().unique(),
        'is_weekend': df['scheduled_arrival'].dt.dayofweek.isin([5, 6]).astype(int).unique()
    })
    
    # Gabungkan Key ke Tabel Fakta
    fact_df = df.merge(dim_station, on=['station_code', 'station_name', 'daop_region', 'station_class'])
    fact_df = fact_df.merge(dim_train, on=['train_number', 'train_name', 'service_class'])
    
    fact_train_otp = fact_df[[
        'date_key', 'hour_24', 'station_key', 'train_key',
        'scheduled_arrival', 'actual_arrival_sensor',
        'arrival_delay_min', 'departure_delay_min', 'is_on_time'
    ]].copy()
    
    print("[TRANSFORM] Transformasi skema bintang dan kalkulasi OTP selesai.")
    
    # 3. LOAD: Muat ke Data Warehouse (SQLite)
    conn = sqlite3.connect(DB_PATH)
    dim_station.to_sql('dim_station', conn, if_exists='replace', index=False)
    dim_train.to_sql('dim_train', conn, if_exists='replace', index=False)
    dim_date.to_sql('dim_date', conn, if_exists='replace', index=False)
    fact_train_otp.to_sql('fact_train_otp', conn, if_exists='append', index=False)
    
    # Verifikasi hasil load dengan kueri analitik sederhana
    query = """
    SELECT s.station_name, COUNT(*) as total_ka, 
           ROUND(AVG(f.is_on_time) * 100, 2) as otp_percentage,
           ROUND(AVG(f.arrival_delay_min), 2) as avg_delay_min
    FROM fact_train_otp f
    JOIN dim_station s ON f.station_key = s.station_key
    GROUP BY s.station_name
    """
    summary = pd.read_sql_query(query, conn)
    conn.close()
    
    print("[LOAD] Data berhasil dimuat ke Data Warehouse. Ringkasan OTP:")
    print(summary.to_string(index=False))

if __name__ == "__main__":
    run_etl()
