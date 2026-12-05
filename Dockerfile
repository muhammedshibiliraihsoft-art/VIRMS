FROM python:3.12-slim@sha256:aa943ce411423c7582288f18707ff66eddcbaeb510502d747a72aeb34f30d159
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DJANGO_SETTINGS_MODULE=core.settings
WORKDIR /app
COPY requirements.txt requirements-production-linux.lock ./
RUN pip install --no-cache-dir -r requirements.txt -c requirements-production-linux.lock
COPY . .
RUN DJANGO_ENV=local DJANGO_STATIC_MANIFEST=True DJANGO_SECRET_KEY=build-only-value DJANGO_ALLOWED_HOSTS=localhost DB_NAME=build DB_USER=build DB_PASSWORD=build DB_HOST=localhost python manage.py collectstatic --noinput
RUN useradd --system --create-home virms && chown -R virms:virms /app
USER virms
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\",\"8000\")}/health/live/', timeout=3)" || exit 1
CMD ["sh", "-c", "python manage.py migrate --noinput && exec gunicorn core.wsgi:application --bind 0.0.0.0:${PORT:-8000} --worker-class gthread --workers ${WEB_CONCURRENCY:-2} --threads ${GUNICORN_THREADS:-4} --timeout 60 --graceful-timeout 30 --max-requests 1000 --max-requests-jitter 100"]
