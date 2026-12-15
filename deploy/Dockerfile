FROM python:3.12-slim

WORKDIR /app
COPY requirements-relay.txt .
RUN pip install --no-cache-dir -r requirements-relay.txt
COPY multi_relay.py relay_accounts.py relay_server.py relay_protocol.py web_assets.py ./
COPY deploy/bootstrap.py ./bootstrap.py
COPY web ./web
COPY admin ./admin
RUN mkdir -p /data && chown 65534:65534 /data
USER 65534:65534
ENV PYTHONUNBUFFERED=1 PHONEPAD_DB=/data/phonepad.sqlite3
CMD ["python", "multi_relay.py", "--listen", "0.0.0.0"]

COPY deploy/client.zip ./client.zip
