"""Build the NYC taxi dashboard from public TLC trip records with PySpark."""

import argparse
import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlsplit

from pyspark import StorageLevel
from pyspark.sql import SparkSession, functions as F

ROOT = Path(__file__).resolve().parent
TLC = "https://d37ci6vzurychx.cloudfront.net"
TRIPS = f"{TLC}/trip-data/yellow_tripdata_2024-01.parquet"
ZONES = f"{TLC}/misc/taxi_zone_lookup.csv"
NY_BOROUGHS = ("Bronx", "Brooklyn", "Manhattan", "Queens", "Staten Island")
START, END = "2024-01-01", "2024-02-01"
MIN_HOUR_TRIPS = 30
MIN_BASELINE_TRIPS = 100
QUANTILE_ACCURACY = 10_000


def download(url, destination):
    if destination.is_file():
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(url, timeout=90) as response, tempfile.NamedTemporaryFile(
        dir=destination.parent, delete=False
    ) as pending:
        temporary = Path(pending.name)
        try:
            shutil.copyfileobj(response, pending)
            pending.close()
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)


def eligible_trips(raw, zones):
    return (
        raw.select(
            F.col("PULocationID").alias("origin"),
            F.col("DOLocationID").alias("destination"),
            F.col("tpep_pickup_datetime").cast("timestamp_ntz").alias("pickup"),
            F.col("tpep_dropoff_datetime").cast("timestamp_ntz").alias("dropoff"),
            F.col("trip_distance").alias("miles"),
        )
        .filter((F.col("pickup") >= START) & (F.col("pickup") < END))
        .withColumn("minutes", F.timestamp_diff("SECOND", "pickup", "dropoff") / 60)
        .filter(F.col("minutes").between(1, 180) & F.col("miles").between(0.1, 100))
        .join(F.broadcast(zones.select(F.col("id").alias("origin"))), "origin", "left_semi")
        .join(
            F.broadcast(zones.select(F.col("id").alias("destination"))),
            "destination",
            "left_semi",
        )
        .withColumn("hour", F.hour("pickup"))
        .withColumn("weekend", F.dayofweek("pickup").isin(1, 7))
        .select("origin", "destination", "hour", "weekend", "minutes")
    )


def aggregate(trips):
    route = ("origin", "destination")
    baseline = (
        trips.filter(~F.col("weekend") & F.col("hour").between(10, 15))
        .groupBy(*route)
        .agg(
            F.count("*").alias("baseline_count"),
            F.percentile_approx("minutes", 0.5, QUANTILE_ACCURACY).alias("baseline_p50"),
        )
        .filter(F.col("baseline_count") >= MIN_BASELINE_TRIPS)
    )
    hourly = (
        trips.groupBy(*route, "weekend", "hour")
        .agg(
            F.count("*").alias("count"),
            F.percentile_approx("minutes", [0.5, 0.9], QUANTILE_ACCURACY).alias("percentiles"),
        )
        .filter(F.col("count") >= MIN_HOUR_TRIPS)
    )
    return (
        hourly.join(baseline, list(route))
        .select(
            *route,
            "weekend",
            "hour",
            "count",
            F.round(F.col("percentiles")[0], 2).alias("p50"),
            F.round(F.col("percentiles")[1], 2).alias("p90"),
            "baseline_count",
            F.round("baseline_p50", 2).alias("baseline_p50"),
        )
        .orderBy(*route, "weekend", "hour")
    )


def sha256(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def hdfs_sha256(spark, uri):
    jvm = spark.sparkContext._jvm
    configuration = spark.sparkContext._jsc.hadoopConfiguration()
    path = jvm.org.apache.hadoop.fs.Path(uri)
    stream = path.getFileSystem(configuration).open(path)
    try:
        return jvm.org.apache.commons.codec.digest.DigestUtils.sha256Hex(stream)
    finally:
        stream.close()


def hdfs_directory(value):
    parsed = urlsplit(value)
    if parsed.scheme != "hdfs" or not parsed.path.startswith("/") or parsed.query or parsed.fragment:
        raise argparse.ArgumentTypeError("Use hdfs://host:port/absolute/path or hdfs:///absolute/path.")
    if not parsed.netloc and not value.startswith("hdfs:///"):
        raise argparse.ArgumentTypeError("Use three slashes with the configured default HDFS.")
    return value if value.endswith("/") else value + "/"


def export_dashboard(output, payload):
    template = (ROOT / "app/index.html").read_text(encoding="utf-8")
    script = (ROOT / "app/dashboard.js").read_text(encoding="utf-8")
    style = (ROOT / "app/dashboard.css").read_text(encoding="utf-8")
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    document = template.replace("/* CSS */", style).replace("/* APP */", script)
    document = document.replace("/* DATA */", encoded)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=output.parent, delete=False
    ) as pending:
        temporary = Path(pending.name)
        try:
            pending.write(document)
            pending.close()
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=ROOT / "data")
    parser.add_argument("--hdfs-dir", type=hdfs_directory, help="Directory with both source files in HDFS.")
    parser.add_argument("--output", type=Path, default=ROOT / "dashboard.html")
    parser.add_argument("--master", default="local[4]")
    args = parser.parse_args()
    trip_path = args.data_dir / TRIPS.rsplit("/", 1)[-1]
    zone_path = args.data_dir / ZONES.rsplit("/", 1)[-1]
    if args.hdfs_dir:
        trip_uri = args.hdfs_dir + trip_path.name
        zone_uri = args.hdfs_dir + zone_path.name
    else:
        download(TRIPS, trip_path)
        download(ZONES, zone_path)
        trip_uri = trip_path.resolve().as_uri()
        zone_uri = zone_path.resolve().as_uri()

    spark = (
        SparkSession.builder.master(args.master)
        .appName("NYC Taxi Travel Time")
        .config("spark.sql.shuffle.partitions", "32")
        .config("spark.sql.session.timeZone", "America/New_York")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("WARN")
    try:
        print(f"Spark master: {spark.sparkContext.master}")
        print(f"Spark application ID: {spark.sparkContext.applicationId}")
        print(f"Trip source: {trip_uri}")
        print(f"Zone source: {zone_uri}")
        raw = spark.read.parquet(trip_uri)
        zones = (
            spark.read.option("header", True)
            .csv(zone_uri)
            .select(
                F.col("LocationID").cast("int").alias("id"),
                F.col("Borough").alias("borough"),
                F.col("Zone").alias("name"),
            )
            .filter(F.col("borough").isin(*NY_BOROUGHS))
        )
        trips = eligible_trips(raw, zones).persist(StorageLevel.MEMORY_AND_DISK)
        total, eligible = raw.count(), trips.count()
        metrics = [row.asDict() for row in aggregate(trips).collect()]
        if not metrics:
            raise ValueError("No groups meet the minimum sample sizes.")
        zone_ids = {row[key] for row in metrics for key in ("origin", "destination")}
        payload = {
            "stats": {
                "raw": total,
                "eligible": eligible,
                "displayed": sum(row["count"] for row in metrics),
                "routes": len({(row["origin"], row["destination"]) for row in metrics}),
                "groups": len(metrics),
                "minHour": MIN_HOUR_TRIPS,
                "minBaseline": MIN_BASELINE_TRIPS,
                "tripSha256": hdfs_sha256(spark, trip_uri) if args.hdfs_dir else sha256(trip_path),
                "zoneSha256": hdfs_sha256(spark, zone_uri) if args.hdfs_dir else sha256(zone_path),
            },
            "zones": [row.asDict() for row in zones.orderBy("id").collect() if row.id in zone_ids],
            "metrics": metrics,
        }
        export_dashboard(args.output, payload)
        print(json.dumps(payload["stats"], indent=2))
        print(args.output.resolve())
    finally:
        spark.stop()


if __name__ == "__main__":
    main()
