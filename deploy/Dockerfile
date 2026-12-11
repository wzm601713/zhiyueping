FROM python:3.12-slim

WORKDIR /app
COPY requirements-relay.txt .
RUN pip install --no-cache-dir -r requirements-relay.txt
COPY relay_server.py relay_protocol.py web_assets.py ./
COPY web ./web
USER 65534:65534
ENV PYTHONUNBUFFERED=1
CMD ["python", "relay_server.py", "--listen", "0.0.0.0"]
