![NYC Taxi Analytics — Hadoop · HDFS · Docker](.github/project-cover.svg)

# Анализ задержек городских такси с Hadoop

На исходных данных NYC TLC за январь 2024 года скрипт считает P50 и P90 времени поездки по направлению, часу посадки и типу дня. Контрольная версия содержит 2 964 624 исходные записи и 21 835 итоговых групп. Конвейер с Hadoop использует ту же методику расчёта.

## Архитектура

```text
NYC TLC: Parquet с поездками и CSV со справочником зон
                        |
                     hdfs dfs -put
                        |
          Hadoop HDFS: NameNode и DataNode
                        |
     Spark DataFrame читает оба файла по URI hdfs://
          фильтрация, сверка зон, P50 и P90
                        |
            JSON со сводкой внутри HTML
                        |
         Сравнение с локальной контрольной версией
```

В основном режиме Hadoop YARN выделяет ресурсы приложения Spark через ResourceManager и NodeManager. Все службы запускаются в одном Linux-контейнере Docker. Это псевдораспределённая конфигурация для демонстрации протоколов HDFS и YARN на одном компьютере. Стек контейнера включает Hadoop 3.5.0, PySpark 4.1.4, Python 3.11 и Java 17. Интерфейс дашборда работает на HTML, CSS и JavaScript.

## Запуск в Docker Desktop

Откройте Docker Desktop в режиме Linux containers. Клонируйте репозиторий (`git clone https://github.com/SavvyEM/nyc-taxi-hadoop.git`), перейдите в каталог `nyc-taxi-hadoop` и выполните команды ниже. Для первого построения образа нужен интернет. По возможности выделите Docker около 6 ГБ памяти. При отсутствии входных файлов скрипт возьмёт их с NYC TLC. Чтобы использовать локальные копии, положите их в папку `data` под именами `yellow_tripdata_2024-01.parquet` и `taxi_zone_lookup.csv`.

```powershell
New-Item -ItemType Directory -Force data, results | Out-Null
docker compose run --build --rm taxi-hadoop
```

Для прогона с HDFS и локальным Spark используйте тот же образ с параметром `hdfs-local`. Этот режим проверяет распределённое хранилище без запуска ResourceManager и NodeManager.

```powershell
docker compose run --rm taxi-hadoop hdfs-local
```

Каждый запуск пишет файлы в новый подкаталог `results`. После успешного выполнения там появятся `dashboard-hadoop.html`, `run.log` и `comparison.txt`. В журнале можно найти список файлов HDFS, отчёт DataNode и идентификатор Spark. При запуске через YARN смотрите строку `Spark master: yarn` и идентификатор `application_...`.

Скрипт сравнивает исходные SHA-256, количество записей, справочник зон, ключи и размеры всех групп, а также значения P50 и P90. При любых отличиях перцентилей он указывает максимальные расхождения и возвращает ошибку. Перцентили Spark приближённые, поэтому различия в разбиении данных между запусками нужно оценивать по отчёту. Файл `dashboard-local.html` в репозитории служит контрольным результатом предыдущей локальной версии.

## Источники

- [NYC TLC Trip Record Data](https://www.nyc.gov/site/tlc/about/tlc-trip-record-data.page)
- [Apache Hadoop 3.5.0](https://hadoop.apache.org/docs/current3/)
- [Spark 4.1.4 on YARN](https://spark.apache.org/docs/4.1.4/running-on-yarn.html)
