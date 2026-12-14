# Built from the repository root (see deploy/compose.yaml) so the calendar rules
# are the same file the planner uses.
FROM python:3.11-slim
WORKDIR /service
COPY deploy/release-v1/knowledge.txt /tmp/constraints.txt
RUN pip install -c /tmp/constraints.txt --no-cache-dir fastapi==0.115.0 uvicorn==0.30.6 onnxruntime==1.23.2 tokenizers==0.22.1 'psycopg[binary]==3.2.12' redis==6.4.0 rank-bm25==0.2.2
COPY knowledge/approved.sha256 knowledge/server.py knowledge/coverage.py backend/app/venue_rules.py ./
USER 10001
CMD ["uvicorn","server:app","--host","0.0.0.0","--port","8010","--no-access-log"]
