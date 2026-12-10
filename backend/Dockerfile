FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml ./
COPY mm ./mm
RUN pip install --no-cache-dir .
COPY sources ./sources
# Команда задається в docker-compose (collector / bot / api)
CMD ["python", "-m", "mm.bot.main"]
