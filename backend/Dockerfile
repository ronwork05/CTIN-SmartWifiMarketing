FROM python:3.12-slim

ENV TZ=Etc/UTC \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

RUN groupadd --system swm && useradd --system --gid swm --create-home swm

COPY pyproject.toml alembic.ini ./
COPY alembic/ ./alembic/
COPY src/ ./src/

RUN pip install --no-cache-dir .

USER swm

EXPOSE 8000

CMD ["uvicorn", "swm.main:app", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "10"]
