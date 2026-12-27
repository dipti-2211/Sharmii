FROM python:3.11-slim
WORKDIR /app
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements-db.txt
COPY repair repair
COPY tests tests
COPY data data
COPY db db
CMD ["python", "-m", "repair", "demo"]
