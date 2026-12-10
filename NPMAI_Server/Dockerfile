FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt itsdangerous

COPY . .

CMD ["gunicorn", "--bind", "0.0.0.0:5050", "--workers", "2", "app:app"]
