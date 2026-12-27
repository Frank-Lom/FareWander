FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY requirements.lock .
RUN pip install -r requirements.lock && groupadd -g 10001 farewander && useradd -u 10001 -g farewander -m farewander
COPY --chown=farewander:farewander farewander ./farewander
COPY --chown=farewander:farewander migrations ./migrations
COPY --chown=farewander:farewander alembic.ini .
USER farewander
EXPOSE 8180
CMD ["uvicorn", "farewander.main:app", "--host", "0.0.0.0", "--port", "8180", "--no-access-log", "--no-proxy-headers"]
