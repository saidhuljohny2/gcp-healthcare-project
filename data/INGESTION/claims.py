from pyspark.sql import SparkSession

# Create Spark session
spark = (
    SparkSession.builder
    .appName("Claims Ingestion")
    .getOrCreate()
)

# GCS configuration
BUCKET_NAME = "healthcare-18082026"
INPUT_PATH = f"gs://{BUCKET_NAME}/landing/claims/*.csv"
# BigQuery target
BQ_TABLE = "project-bd10f83d-812d-48fb-93c.bronze_dataset.claims"

# Temporary GCS bucket
TEMP_GCS_BUCKET = f"{BUCKET_NAME}/temp/"

# Read CSV
claims_df = (
    spark.read
    .option("header", "true")
    .option("inferSchema", "true")
    .csv(INPUT_PATH)
)


# Show columns
print("Original columns:")
print(claims_df.columns)


# Check schema
print("Final schema:")
claims_df.printSchema()

# Show sample data
claims_df.show(10, truncate=False)

# Write to BigQuery
(
    claims_df.write
    .format("bigquery")
    .option("table", BQ_TABLE)
    .option("temporaryGcsBucket", TEMP_GCS_BUCKET)
    .mode("overwrite")
    .save()
)

print("Claims data successfully loaded into BigQuery.")

spark.stop()