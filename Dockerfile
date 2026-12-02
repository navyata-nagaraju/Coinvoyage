FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV COINVOYAGE_DB=/data/coinvoyage.db
VOLUME /data
EXPOSE 5000
CMD ["python", "-m", "coinvoyage", "serve", "--host", "0.0.0.0"]
