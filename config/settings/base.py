"""
Django base settings for ECIP project.
"""

import os
from pathlib import Path
from importlib.util import find_spec
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / '.env')

# GeoDjango Windows DLL setup (GDAL & GEOS)
if os.name == 'nt':
    osgeo4w_bin = os.environ.get('OSGEO4W_BIN')
    if osgeo4w_bin:
        os.environ['PATH'] = os.pathsep.join(
            path for path in (osgeo4w_bin, os.environ.get('PATH', '')) if path
        )

    gdal_lib = os.environ.get('GDAL_LIBRARY_PATH')
    geos_lib = os.environ.get('GEOS_LIBRARY_PATH')

    if not (gdal_lib and os.path.exists(gdal_lib)):
        gdal_candidates = list(Path(osgeo4w_bin).glob('gdal*.dll')) if osgeo4w_bin else []
        gdal_candidates += [
            # PostgreSQL PostGIS bundle
            r"C:\Program Files\PostgreSQL\18\bin\libgdal-35.dll",
            r"C:\Program Files\PostgreSQL\17\bin\libgdal-34.dll",
            r"C:\Program Files\PostgreSQL\16\bin\libgdal-33.dll",
            # OSGeo4W
            r"C:\OSGeo4W\bin\gdal313.dll",
            r"C:\OSGeo4W64\bin\gdal313.dll",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\gdal313.dll"),
        ]
        for candidate in gdal_candidates:
            if os.path.exists(candidate):
                gdal_lib = str(candidate)
                break

    if not (geos_lib and os.path.exists(geos_lib)):
        geos_candidates = list(Path(osgeo4w_bin).glob('geos_c*.dll')) if osgeo4w_bin else []
        geos_candidates += [
            # PostgreSQL PostGIS bundle
            r"C:\Program Files\PostgreSQL\18\bin\libgeos_c.dll",
            r"C:\Program Files\PostgreSQL\17\bin\libgeos_c.dll",
            r"C:\Program Files\PostgreSQL\16\bin\libgeos_c.dll",
            # OSGeo4W
            r"C:\OSGeo4W\bin\geos_c.dll",
            r"C:\OSGeo4W64\bin\geos_c.dll",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OSGeo4W\bin\geos_c.dll"),
        ]
        for candidate in geos_candidates:
            if os.path.exists(candidate):
                geos_lib = str(candidate)
                break

    # Rasterio's Windows wheel bundles GDAL and GEOS under rasterio.libs.
    # Use those libraries when system paths do not provide both dependencies.
    if not (gdal_lib and os.path.exists(gdal_lib)) or not (geos_lib and os.path.exists(geos_lib)):
        rasterio_spec = find_spec('rasterio')
        if rasterio_spec and rasterio_spec.origin:
            rasterio_libs = Path(rasterio_spec.origin).resolve().parent.parent / 'rasterio.libs'
            if rasterio_libs.is_dir():
                gdal_libraries = sorted(rasterio_libs.glob('*gdal*.dll'))
                geos_libraries = sorted(rasterio_libs.glob('geos_c*.dll'))
                if not (gdal_lib and os.path.exists(gdal_lib)) and gdal_libraries:
                    gdal_lib = str(gdal_libraries[0])
                if not (geos_lib and os.path.exists(geos_lib)) and geos_libraries:
                    geos_lib = str(geos_libraries[0])
                if (gdal_libraries or geos_libraries) and str(rasterio_libs) not in os.environ.get('PATH', ''):
                    os.environ['PATH'] = str(rasterio_libs) + os.pathsep + os.environ.get('PATH', '')

    if gdal_lib and os.path.exists(gdal_lib):
        GDAL_LIBRARY_PATH = gdal_lib
        bin_dir = str(Path(gdal_lib).parent)
        if bin_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(bin_dir)
            except OSError:
                pass

    if geos_lib and os.path.exists(geos_lib):
        GEOS_LIBRARY_PATH = geos_lib
        bin_dir = str(Path(geos_lib).parent)
        if bin_dir not in os.environ.get("PATH", ""):
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ.get("PATH", "")
        if hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(bin_dir)
            except OSError:
                pass

# Application definition

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'rest_framework',
    'corsheaders',
    'apps.climate_api',
    'django.contrib.gis',
]


MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'corsheaders.middleware.CorsMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

# Internationalization
LANGUAGE_CODE = 'en-us'
TIME_ZONE = 'UTC'
USE_I18N = True
USE_TZ = True

# Static files
STATIC_URL = 'static/'

# Default primary key field type
DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

CORS_ALLOW_ALL_ORIGINS = True  #
CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",")
    if origin.strip()
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.climate_api.api.auth.authentication.SessionAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.AllowAny",
    ],
}
