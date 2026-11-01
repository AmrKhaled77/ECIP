## 1. Install
    pip install -r requirements-.txt
GeoDjango also needs the GDAL / GEOS / PROJ system libraries and PostGIS on the database server.
On Windows install them with OSGeo4W or conda and, if Django can't find them, set in settings.py:

## 2. Migrate
    python manage.py makemigrations markaz
    python manage.py migrate

# 3. Load Marakez
    python manage.py inspect_gdb path/to/data.gdb
    
    Test with a dry run:
    python manage.py import_markaz path/to/data.gdb --layer Egy_adm_2 --name-ar-field ADM2_AR --name-en-field ADM2_EN --governorate-field ADM1_AR --dry-run

    Then run with actual changes to database
    python manage.py import_markaz path/to/data.gdb --layer Egy_adm_2 --name-ar-field ADM2_AR --name-en-field ADM2_EN --governorate-field ADM1_AR
    

# 4. Compute Marakez-level climate values (only for relative humidity (hurs) across 2025 under scenario SSP1-2.6)
    Test with a dry run:
    python manage.py compute_markaz_climate "uploads\EGYPT_SUBSET_hurs_day_ACCESS-CM2_ssp126_r1i1p1f1_gn_2025_v2.0-b97ebbcf95e24f278f5850fced689bc0.nc" --target future --var-map hurs=rh --scenario SSP1-2.6 --scenario-family SSP --model-name ACCESS-CM2 --ensemble-member r1i1p1f1 --resample mean --dry-run

    Then run with actual changes to the database
    python manage.py compute_markaz_climate "uploads\EGYPT_SUBSET_hurs_day_ACCESS-CM2_ssp126_r1i1p1f1_gn_2025_v2.0-b97ebbcf95e24f278f5850fced689bc0.nc" --target future --var-map hurs=rh --scenario SSP1-2.6 --scenario-family SSP --model-name ACCESS-CM2 --ensemble-member r1i1p1f1 --resample mean

## 5. Endpoints (all GET, under /api/v1/)
    Test these endpoints to make sure you did everything correctly:
    markaz/?governorate=cairo
    markaz/geojson/?governorate=cairo&simplify=0.001
    markaz/lookup/?lat=29.96&lon=31.25[&year=&month=]          markaz containing a point + all its values
    markaz-climate-map/?variable=pre[&year=&month=&governorate=&source=]
    markaz-future-climate-map/?variable=tmp&scenario=SSP2-4.5[&year=&month=&model_name=]
    markaz-climate/?markaz=<code>&variable=pre[&year_from=&year_to=&month=]
