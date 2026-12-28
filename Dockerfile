FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt
COPY monitor/ monitor/
COPY db/schema.sql db/
COPY tests/ tests/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "monitor", "serve", "--live", "--host", "0.0.0.0"]
