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

# Optional GeoDjango libraries. Keep the existing PATH intact and let Django
# discover GDAL/GEOS when explicit library paths aren't configured.
osgeo4w_bin = os.environ.get("OSGEO4W_BIN")
if osgeo4w_bin:
    os.environ["PATH"] = os.pathsep.join(
        path for path in (osgeo4w_bin, os.environ.get("PATH", "")) if path
    )

GDAL_LIBRARY_PATH = os.environ.get("GDAL_LIBRARY_PATH")
GEOS_LIBRARY_PATH = os.environ.get("GEOS_LIBRARY_PATH")

# Rasterio's Windows wheel bundles GDAL and GEOS under rasterio.libs. Reuse
# those libraries when no explicit system-library paths were configured.
if os.name == "nt" and not GDAL_LIBRARY_PATH and not GEOS_LIBRARY_PATH:
    rasterio_spec = find_spec("rasterio")
    if rasterio_spec and rasterio_spec.origin:
        rasterio_libs = Path(rasterio_spec.origin).resolve().parent.parent / "rasterio.libs"
        if rasterio_libs.is_dir():
            gdal_libraries = sorted(rasterio_libs.glob("gdal*.dll"))
            geos_libraries = sorted(rasterio_libs.glob("geos_c*.dll"))
            if gdal_libraries and geos_libraries:
                GDAL_LIBRARY_PATH = str(gdal_libraries[0])
                GEOS_LIBRARY_PATH = str(geos_libraries[0])
                os.environ["PATH"] = os.pathsep.join(
                    path for path in (str(rasterio_libs), os.environ.get("PATH", "")) if path
                )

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
