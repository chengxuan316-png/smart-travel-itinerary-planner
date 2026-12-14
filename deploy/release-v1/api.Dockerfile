FROM python:3.11-slim
WORKDIR /srv/backend
COPY backend/requirements.txt .
COPY deploy/release-v1/api.txt /tmp/constraints.txt
RUN pip install -c /tmp/constraints.txt --no-cache-dir -r requirements.txt
COPY --chown=10001:10001 backend/app app
COPY --chown=10001:10001 data /srv/data
USER 10001
CMD ["python","-m","uvicorn","app.main:app","--host","0.0.0.0","--no-access-log"]
