from google.cloud import storage, bigquery
import pandas as pd
import mysql.connector
import datetime
import json
import io


# =====================================================================
# INITIALIZE GCS & BIGQUERY CLIENTS
# =====================================================================

storage_client = storage.Client()
bq_client = bigquery.Client()


# =====================================================================
# GOOGLE CLOUD STORAGE (GCS) CONFIGURATION
# =====================================================================

GCS_BUCKET = "healthcare-18082026"
HOSPITAL_NAME = "hospital-a"

LANDING_PATH = f"gs://{GCS_BUCKET}/landing/{HOSPITAL_NAME}/"
ARCHIVE_PATH = f"gs://{GCS_BUCKET}/landing/{HOSPITAL_NAME}/archive/"

CONFIG_FILE_PATH = "configs/load_config.csv"


# =====================================================================
# BIGQUERY CONFIGURATION
# =====================================================================

BQ_PROJECT = "project-bd10f83d-812d-48fb-93c"

BQ_AUDIT_TABLE = f"{BQ_PROJECT}.temp_dataset.audit_log"
BQ_LOG_TABLE = f"{BQ_PROJECT}.temp_dataset.pipeline_logs"


# =====================================================================
# MYSQL CONFIGURATION
# =====================================================================

MYSQL_CONFIG = {
    "host": "136.111.137.105",
    "port": 3306,
    "user": "myuser",
    "password": "Jdsports@123",
    "database": "hospital_a_db",
}


# =====================================================================
# LOGGING MECHANISM
# =====================================================================

log_entries = []


def log_event(event_type, message, table=None):
    """
    Log an event and store it in the log list.
    """

    log_entry = {
        "timestamp": datetime.datetime.now().isoformat(),
        "event_type": event_type,
        "message": message,
        "table": table
    }

    log_entries.append(log_entry)

    print(
        f"[{log_entry['timestamp']}] "
        f"{event_type} - {message}"
    )


# =====================================================================
# MYSQL CONNECTION
# =====================================================================

def get_mysql_connection():
    """
    Open a fresh MySQL connection using mysql-connector-python.
    Logs successful and failed connection attempts.
    """

    try:

        log_event(
            "INFO",
            f"Attempting MySQL connection to "
            f"{MYSQL_CONFIG['host']}:{MYSQL_CONFIG['port']} "
            f"using database '{MYSQL_CONFIG['database']}'"
        )

        conn = mysql.connector.connect(
            host=MYSQL_CONFIG["host"],
            port=MYSQL_CONFIG["port"],
            user=MYSQL_CONFIG["user"],
            password=MYSQL_CONFIG["password"],
            database=MYSQL_CONFIG["database"],
            connection_timeout=30
        )

        if conn.is_connected():

            log_event(
                "SUCCESS",
                f"✅ Successfully connected to MySQL database "
                f"'{MYSQL_CONFIG['database']}' at "
                f"{MYSQL_CONFIG['host']}:{MYSQL_CONFIG['port']}"
            )

            return conn

        else:

            log_event(
                "ERROR",
                f"❌ MySQL connection was not established "
                f"for database '{MYSQL_CONFIG['database']}'"
            )

            return None

    except mysql.connector.Error as e:

        log_event(
            "ERROR",
            f"❌ Failed to connect to MySQL database "
            f"'{MYSQL_CONFIG['database']}' at "
            f"{MYSQL_CONFIG['host']}:{MYSQL_CONFIG['port']}. "
            f"Error: {str(e)}"
        )

        raise


# =====================================================================
# SAVE LOGS TO GCS
# =====================================================================

def save_logs_to_gcs():
    """
    Save logs to a JSON file and upload to GCS.
    """

    if not log_entries:
        return

    log_filename = (
        f"pipeline_log_"
        f"{datetime.datetime.now().strftime('%Y%m%d%H%M%S')}.json"
    )

    log_filepath = (
        f"temp/pipeline_logs/{log_filename}"
    )

    json_data = json.dumps(
        log_entries,
        indent=4,
        default=str
    )

    bucket = storage_client.bucket(
        GCS_BUCKET
    )

    blob = bucket.blob(
        log_filepath
    )

    blob.upload_from_string(
        json_data,
        content_type="application/json"
    )

    print(
        f"✅ Logs successfully saved to "
        f"gs://{GCS_BUCKET}/{log_filepath}"
    )


# =====================================================================
# SAVE LOGS TO BIGQUERY
# =====================================================================

def save_logs_to_bigquery():
    """
    Save logs to BigQuery.
    """

    if not log_entries:
        return

    log_df = pd.DataFrame(
        log_entries
    )

    job_config = bigquery.LoadJobConfig(
        write_disposition=bigquery.WriteDisposition.WRITE_APPEND,
        autodetect=True,
    )

    load_job = bq_client.load_table_from_dataframe(
        log_df,
        BQ_LOG_TABLE,
        job_config=job_config
    )

    load_job.result()

    print(
        "✅ Logs stored in BigQuery for future analysis"
    )


# =====================================================================
# MOVE EXISTING FILES TO ARCHIVE
# =====================================================================

def move_existing_files_to_archive(table):

    blobs = list(
        storage_client
        .bucket(GCS_BUCKET)
        .list_blobs(
            prefix=f"landing/{HOSPITAL_NAME}/{table}/"
        )
    )

    existing_files = [
        blob.name
        for blob in blobs
        if blob.name.endswith(".json")
    ]

    if not existing_files:

        log_event(
            "INFO",
            f"No existing files for table {table}"
        )

        return

    for file in existing_files:

        source_blob = (
            storage_client
            .bucket(GCS_BUCKET)
            .blob(file)
        )

        # -------------------------------------------------------------
        # Extract Date from File Name
        # -------------------------------------------------------------

        date_part = (
            file
            .split("_")[-1]
            .split(".")[0]
        )

        year = date_part[-4:]
        month = date_part[2:4]
        day = date_part[:2]

        # -------------------------------------------------------------
        # Move to Archive
        # -------------------------------------------------------------

        archive_path = (
            f"landing/{HOSPITAL_NAME}/"
            f"archive/{table}/"
            f"{year}/{month}/{day}/"
            f"{file.split('/')[-1]}"
        )

        destination_blob = (
            storage_client
            .bucket(GCS_BUCKET)
            .blob(archive_path)
        )

        storage_client.bucket(
            GCS_BUCKET
        ).copy_blob(
            source_blob,
            storage_client.bucket(GCS_BUCKET),
            destination_blob.name
        )

        source_blob.delete()

        log_event(
            "INFO",
            f"Moved {file} to {archive_path}",
            table=table
        )


# =====================================================================
# GET LATEST WATERMARK FROM BIGQUERY AUDIT TABLE
# =====================================================================

def get_latest_watermark(table_name):

    query = f"""
        SELECT MAX(load_timestamp) AS latest_timestamp
        FROM `{BQ_AUDIT_TABLE}`
        WHERE tablename = '{table_name}'
          AND data_source = "hospital_a_db"
    """

    query_job = bq_client.query(
        query
    )

    result = query_job.result()

    for row in result:

        if row.latest_timestamp:

            return row.latest_timestamp

        else:

            return "1900-01-01 00:00:00"

    return "1900-01-01 00:00:00"


# =====================================================================
# EXTRACT DATA FROM MYSQL AND SAVE TO GCS
# =====================================================================

def extract_and_save_to_landing(
    table,
    load_type,
    watermark_col
):

    conn = None
    cursor = None

    try:

        # -------------------------------------------------------------
        # GET LATEST WATERMARK
        # -------------------------------------------------------------

        last_watermark = (
            get_latest_watermark(table)
            if load_type.lower() == "incremental"
            else None
        )

        log_event(
            "INFO",
            f"Latest watermark for {table}: "
            f"{last_watermark}",
            table=table
        )

        # -------------------------------------------------------------
        # CONNECT TO MYSQL
        # -------------------------------------------------------------

        conn = get_mysql_connection()

        if conn is None:

            raise Exception(
                "MySQL connection could not be established"
            )

        # -------------------------------------------------------------
        # CREATE MYSQL CURSOR
        # -------------------------------------------------------------

        cursor = conn.cursor(
            dictionary=True
        )

        # -------------------------------------------------------------
        # FULL LOAD
        # -------------------------------------------------------------

        if load_type.lower() == "full":

            query = f"""
                SELECT *
                FROM `{table}`
            """

            log_event(
                "INFO",
                f"Executing FULL LOAD query for {table}",
                table=table
            )

            cursor.execute(
                query
            )

        # -------------------------------------------------------------
        # INCREMENTAL LOAD
        # -------------------------------------------------------------

        else:

            query = f"""
                SELECT *
                FROM `{table}`
                WHERE `{watermark_col}` > %s
            """

            log_event(
                "INFO",
                f"Executing INCREMENTAL LOAD query for {table} "
                f"using watermark {last_watermark}",
                table=table
            )

            cursor.execute(
                query,
                (last_watermark,)
            )

        # -------------------------------------------------------------
        # FETCH DATA
        # -------------------------------------------------------------

        rows = cursor.fetchall()

        # -------------------------------------------------------------
        # CONVERT TO DATAFRAME
        # -------------------------------------------------------------

        df = pd.DataFrame(
            rows
        )

        log_event(
            "SUCCESS",
            f"✅ Successfully extracted data from {table}. "
            f"Record count: {len(df)}",
            table=table
        )

        # -------------------------------------------------------------
        # CLOSE CURSOR
        # -------------------------------------------------------------

        cursor.close()
        cursor = None

        # -------------------------------------------------------------
        # CREATE JSON FILE
        # -------------------------------------------------------------

        today = datetime.datetime.today().strftime(
            "%d%m%Y"
        )

        JSON_FILE_PATH = (
            f"landing/{HOSPITAL_NAME}/"
            f"{table}/{table}_{today}.json"
        )

        # -------------------------------------------------------------
        # CONVERT DATAFRAME TO JSON
        # -------------------------------------------------------------

        json_data = df.to_json(
            orient="records",
            lines=True,
            date_format="iso"
        )

        # -------------------------------------------------------------
        # UPLOAD JSON TO GCS
        # -------------------------------------------------------------

        bucket = storage_client.bucket(
            GCS_BUCKET
        )

        blob = bucket.blob(
            JSON_FILE_PATH
        )

        blob.upload_from_string(
            json_data,
            content_type="application/json"
        )

        log_event(
            "SUCCESS",
            f"✅ JSON file successfully written to "
            f"gs://{GCS_BUCKET}/{JSON_FILE_PATH}",
            table=table
        )

        # -------------------------------------------------------------
        # INSERT AUDIT ENTRY
        # -------------------------------------------------------------

        audit_df = pd.DataFrame([
            {
                "data_source": "hospital_a_db",
                "tablename": table,
                "load_type": load_type,
                "record_count": len(df),
                "load_timestamp": datetime.datetime.now(),
                "status": "SUCCESS",
            }
        ])

        job_config = bigquery.LoadJobConfig(
            write_disposition=(
                bigquery.WriteDisposition.WRITE_APPEND
            ),
            autodetect=True,
        )

        load_job = (
            bq_client
            .load_table_from_dataframe(
                audit_df,
                BQ_AUDIT_TABLE,
                job_config=job_config
            )
        )

        load_job.result()

        log_event(
            "SUCCESS",
            f"✅ Audit log updated for {table}",
            table=table
        )

    except Exception as e:

        log_event(
            "ERROR",
            f"❌ Error processing table {table}: "
            f"{str(e)}",
            table=table
        )

    finally:

        # -------------------------------------------------------------
        # CLOSE CURSOR
        # -------------------------------------------------------------

        if cursor is not None:

            try:

                cursor.close()

            except Exception as e:

                log_event(
                    "ERROR",
                    f"Error closing MySQL cursor for "
                    f"{table}: {str(e)}",
                    table=table
                )

        # -------------------------------------------------------------
        # CLOSE MYSQL CONNECTION
        # -------------------------------------------------------------

        if conn is not None:

            try:

                if conn.is_connected():

                    conn.close()

                    log_event(
                        "INFO",
                        f"MySQL connection closed for table {table}",
                        table=table
                    )

            except Exception as e:

                log_event(
                    "ERROR",
                    f"Error while closing MySQL connection "
                    f"for table {table}: {str(e)}",
                    table=table
                )


# =====================================================================
# READ CONFIG FILE FROM GCS
# =====================================================================

def read_config_file():

    bucket = storage_client.bucket(
        GCS_BUCKET
    )

    blob = bucket.blob(
        CONFIG_FILE_PATH
    )

    csv_text = blob.download_as_text()

    df = pd.read_csv(
        io.StringIO(csv_text),
        dtype=str
    )

    log_event(
        "INFO",
        "✅ Successfully read the config file"
    )

    return df


# =====================================================================
# READ CONFIG FILE
# =====================================================================

config_df = read_config_file()


# =====================================================================
# PROCESS ACTIVE TABLES
# =====================================================================

for _, row in config_df.iterrows():

    if (
        row["is_active"] == "1"
        and row["datasource"] == "hospital_a_db"
    ):

        db, src, table, load_type, watermark, _, targetpath = row

        # -------------------------------------------------------------
        # MOVE EXISTING FILES TO ARCHIVE
        # -------------------------------------------------------------

        move_existing_files_to_archive(
            table
        )

        # -------------------------------------------------------------
        # EXTRACT DATA FROM MYSQL
        # -------------------------------------------------------------

        extract_and_save_to_landing(
            table,
            load_type,
            watermark
        )


# =====================================================================
# SAVE LOGS
# =====================================================================

save_logs_to_gcs()

save_logs_to_bigquery()