FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY exporter.py .
COPY config.example.yaml ./config.yaml

EXPOSE 9001

ENV CONFIG_PATH=/app/config.yaml
ENV PORT=9001

CMD ["python", "-u", "exporter.py"]
