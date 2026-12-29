FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends libreoffice-writer fonts-liberation && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt gunicorn
COPY . .
ENV NEXUS_CBC_DATA=/data PORT=8080
VOLUME /data
EXPOSE 8080
CMD ["gunicorn", "-w", "3", "--threads", "4", "-b", "0.0.0.0:8080", "--timeout", "300", "nexus_cbc.web:create_app()"]
