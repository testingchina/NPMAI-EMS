FROM python:3.12-slim

WORKDIR /srv
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy everything from the build context (NPMAI_Server folder) into /srv
COPY . .

# Default command = the ingestion service; compose overrides it for the others.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
